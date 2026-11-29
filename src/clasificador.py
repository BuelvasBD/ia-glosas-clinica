"""Pasos 2 y 3 del flujo (Cap. 1): modelo pequeño para el 100 %, modelo grande solo para las dudosas.

  score pequeño < UMBRAL_BAJO (0,15)          -> «bajo»    (sin modelo grande)
  score pequeño >= UMBRAL_ALTO (0,85)         -> «revisar» (sin modelo grande)
  en medio (dudosa)                           -> modelo grande confirma o descarta
  si el modelo grande falla                   -> «revisar» (nunca se aprueba sin lectura)

El backend es intercambiable: API comercial (prototipo, historias ficticias) o
servidor local compatible con OpenAI (vLLM con Qwen2.5 en la ruta privada).
"""
import json
import re

import config

CAUSAS = {
    "cie10": "cie10_no_coincide",
    "cie10_no_coincide": "cie10_no_coincide",
    "soporte": "falta_soporte",
    "falta_soporte": "falta_soporte",
    "tarifa": "tarifa_contrato",
    "tarifa_contrato": "tarifa_contrato",
}

SISTEMA = """Eres auditor de cuentas médicas de una clínica colombiana. Tu trabajo es PRE-AUDITAR una historia clínica \
antes de facturarla a la EPS y estimar el riesgo de glosa. No facturas ni decides: un auditor humano firma.

Causas de glosa que debes buscar en el texto:
1. cie10: el código CIE-10 FACTURADO (campo cie10_facturado de los datos administrativos) no corresponde al diagnóstico descrito (otra enfermedad, otro sistema, \
lateralidad o especificidad incorrecta, código de síntoma cuando hay diagnóstico confirmado, o código ausente).
2. soporte: se factura o menciona un servicio sin su soporte documental: procedimiento sin nota operatoria o \
descripción quirúrgica, laboratorio o imagen sin resultado/lectura, medicamento sin orden médica, estancia sin \
evolución diaria, hospitalización sin epicrisis, falta de consentimiento informado, autorización de la EPS o firma \
del profesional cuando se requiere.
3. tarifa: solo si el propio texto muestra un valor facturado claramente incoherente (las tarifas del contrato se \
validan aparte con una regla).

Sé estricto con la evidencia: si la historia es coherente y completa, el riesgo es bajo."""

INSTR_PEQUENO = """Responde SOLO con JSON en una línea, sin texto extra:
{"s": <riesgo de glosa 0.00-1.00>, "c": "cie10" | "soporte" | "tarifa" | "ninguna"}"""

INSTR_GRANDE = """Verifica con evidencia textual. Responde SOLO con JSON:
{"riesgo": "revisar" | "bajo", "s": <0.00-1.00, >= 0.5 si revisar>, "c": "cie10" | "soporte" | "tarifa" | "ninguna", \
"evidencia": "<cita textual breve que justifica la decisión>"}"""


# --- backends -------------------------------------------------------------
class BackendAnthropic:
    nombre = "anthropic"

    def __init__(self):
        import anthropic
        self.c = anthropic.Anthropic(max_retries=6)

    def llamar(self, modelo, sistema, usuario, max_tokens):
        r = self.c.messages.create(
            model=modelo, max_tokens=max_tokens, temperature=0, system=sistema,
            messages=[{"role": "user", "content": usuario}],
        )
        texto = "".join(b.text for b in r.content if getattr(b, "type", "") == "text")
        return texto, r.usage.input_tokens, r.usage.output_tokens


class BackendOpenAI:
    """Cualquier API compatible con OpenAI: Gemini (capa gratuita), Groq, Ollama o vLLM local (Cap. 4)."""
    nombre = "openai"

    def __init__(self, url=None, api_key=None):
        import threading

        import requests
        self.url = (url or config.LLM_URL).rstrip("/")
        self.s = requests.Session()
        clave = api_key if api_key is not None else config.LLM_API_KEY
        if clave:
            self.s.headers["Authorization"] = f"Bearer {clave}"
        self._candado = threading.Lock()

    def _post(self, cuerpo):
        import time
        espera = 5
        for intento in range(8):
            if config.PAUSA_ENTRE_LLAMADAS:
                with self._candado:  # ritmo fijo para no pasar el límite por minuto de la capa gratuita
                    time.sleep(config.PAUSA_ENTRE_LLAMADAS)
            r = self.s.post(f"{self.url}/chat/completions", timeout=600, json=cuerpo)
            if r.status_code in (429, 500, 502, 503, 504) and intento < 7:
                ra = r.headers.get("retry-after")
                detalle = r.text[:160].replace("\n", " ")
                print(f"  [{cuerpo.get('model')}] {r.status_code}: el proveedor pide esperar "
                      f"(intento {intento + 1}/7). {detalle}", flush=True)
                if r.status_code == 429 and ("per day" in r.text.lower() or "perday" in r.text.lower()):
                    raise RuntimeError(f"cuota DIARIA agotada para {cuerpo.get('model')}: cambia de modelo")
                time.sleep(float(ra) if ra and ra.replace(".", "").isdigit() else espera)
                espera = min(espera * 2, 60)
                continue
            if r.status_code >= 400:
                raise RuntimeError(f"{r.status_code}: {r.text[:300]}")
            return r.json()

    def llamar(self, modelo, sistema, usuario, max_tokens):
        d = self._post({
            "model": modelo, "max_tokens": max_tokens, "temperature": 0,
            "messages": [{"role": "system", "content": sistema}, {"role": "user", "content": usuario}],
        })
        texto = d["choices"][0]["message"].get("content") or ""
        uso = d.get("usage") or {}
        return texto, uso.get("prompt_tokens", 0), uso.get("completion_tokens", 0)

    def modelos(self):
        r = self.s.get(f"{self.url}/models", timeout=60)
        r.raise_for_status()
        return sorted(m.get("id", "") for m in r.json().get("data", []))


BackendVLLM = BackendOpenAI  # nombre anterior


def crear_backend(nombre=None):
    nombre = nombre or config.LLM_BACKEND
    return BackendOpenAI() if nombre in ("openai", "vllm") else BackendAnthropic()


# --- utilidades -----------------------------------------------------------
def parsear_json(texto):
    m = re.search(r"\{.*\}", texto, re.S)
    if not m:
        raise ValueError(f"respuesta sin JSON: {texto[:120]!r}")
    d = json.loads(m.group(0))
    s = float(d.get("s", d.get("score", d.get("riesgo_score", 0.5))))
    d["s"] = min(1.0, max(0.0, s))
    return d


def causa_api(c):
    return CAUSAS.get(str(c or "").strip().lower())


def mensaje_usuario(historia, instr):
    meta = {k: v for k, v in historia.get("meta", {}).items() if not isinstance(v, (list, dict)) or len(str(v)) < 400}
    cie = meta.get("cie10_facturado")
    linea_cie = (f"CIE-10 FACTURADO: {cie} -> verifica que corresponda al diagnóstico descrito en la historia.\n"
                 if cie else "")
    return (f"Datos administrativos: {json.dumps(meta, ensure_ascii=False)}\n{linea_cie}\n"
            f"HISTORIA CLÍNICA:\n{historia['texto']}\n\n{instr}")


def nuevo_registro(historia):
    return {
        "id": historia["id"], "tipo": historia.get("tipo"), "escaneada": historia.get("escaneada", False),
        "palabras": len(historia.get("texto", "").split()),
        "etapa": None, "score_pequeno": None, "causa_pequeno": None,
        "score_grande": None, "causa_grande": None, "evidencia": None,
        "score_final": None, "causa": None, "modelos": [],
        "tokens": {"pequeno": [0, 0], "grande": [0, 0], "ocr": list(historia.get("tokens_ocr", [0, 0]))},
        "umbrales": [config.UMBRAL_BAJO, config.UMBRAL_ALTO, config.MODELO_GRANDE],
        "errores": [],
    }


# --- flujo por historia ---------------------------------------------------
def clasificar(historia, backend, umbral_bajo=None, umbral_alto=None, previo=None):
    """previo: registro anterior de la misma historia; si su paso 2 es válido para el mismo texto,
    se reutiliza (no se vuelve a llamar al modelo pequeño) y solo se recalcula el ruteo y el paso 3."""
    ub = config.UMBRAL_BAJO if umbral_bajo is None else umbral_bajo
    ua = config.UMBRAL_ALTO if umbral_alto is None else umbral_alto
    reg = nuevo_registro(historia)

    reusable = (previo and previo.get("score_pequeno") is not None and previo["palabras"] == reg["palabras"]
                and reg["palabras"] > 0 and not any(e.startswith("pequeno") for e in previo.get("errores", [])))
    if reusable:
        reg["score_pequeno"], reg["causa_pequeno"] = previo["score_pequeno"], previo["causa_pequeno"]
        reg["tokens"]["pequeno"] = list(previo["tokens"]["pequeno"])
        reg["modelos"].append(config.MODELO_PEQUENO)
    # Paso 2: modelo pequeño (100 %)
    else:
      try:
        txt, ti, to = backend.llamar(config.MODELO_PEQUENO, SISTEMA, mensaje_usuario(historia, INSTR_PEQUENO),
                                     config.MAX_TOKENS_PEQUENO)
        reg["tokens"]["pequeno"] = [ti, to]
        reg["modelos"].append(config.MODELO_PEQUENO)
        d = parsear_json(txt)
        reg["score_pequeno"], reg["causa_pequeno"] = d["s"], causa_api(d.get("c"))
      except Exception as e:  # sin score del pequeño: se trata como dudosa
        reg["errores"].append(f"pequeno: {e}")
        reg["score_pequeno"] = 0.5

    s = reg["score_pequeno"]
    if s < ub:
        reg["etapa"], reg["score_final"], reg["causa"] = "pequeno_bajo", s, None
        return reg
    if s >= ua:
        reg["etapa"], reg["score_final"], reg["causa"] = "pequeno_alto", s, reg["causa_pequeno"]
        return reg

    # Paso 3: modelo grande solo para dudosas
    reg["etapa"] = "grande"
    try:
        txt, ti, to = backend.llamar(config.MODELO_GRANDE, SISTEMA, mensaje_usuario(historia, INSTR_GRANDE),
                                     config.MAX_TOKENS_GRANDE)
        reg["tokens"]["grande"] = [ti, to]
        reg["modelos"].append(config.MODELO_GRANDE)
        d = parsear_json(txt)
        sg = d["s"]
        riesgo = str(d.get("riesgo", "")).lower()
        if riesgo == "revisar" and sg < 0.5:
            sg = 0.5
        if riesgo == "bajo" and sg >= 0.5:
            sg = 0.49
        reg["score_grande"], reg["causa_grande"] = sg, causa_api(d.get("c"))
        reg["evidencia"] = str(d.get("evidencia", ""))[:500]
        reg["score_final"] = sg
        reg["causa"] = reg["causa_grande"] or reg["causa_pequeno"]
    except Exception as e:  # falla del grande -> «revisar», nunca «bajo»
        reg["errores"].append(f"grande: {e}")
        reg["etapa"] = "grande_fallo"
        reg["score_final"] = 1.0
        reg["causa"] = reg["causa_pequeno"]
    return reg


# --- decisión final y formato de envío -------------------------------------
def decidir(reg, corte=None):
    corte = config.CORTE_FINAL if corte is None else corte
    tarifa = reg.get("tarifa") or {}
    revisar = reg["score_final"] >= corte or bool(tarifa.get("aplica"))
    causa = reg.get("causa")
    if tarifa.get("aplica") and (not causa or reg["score_final"] < corte):
        causa = "tarifa_contrato"
    return ("revisar" if revisar else "bajo"), (causa if revisar else None)


def a_prediccion(reg, corte=None):
    riesgo, causa = decidir(reg, corte)
    t = reg["tokens"]
    sop = (reg.get("soporte") or {}).get("tokens", [0, 0])
    conf = reg["score_final"] if riesgo == "revisar" else 1 - reg["score_final"]
    return {
        "id": reg["id"],
        "riesgo": riesgo,
        "causa": causa,
        "confianza": round(min(1.0, max(0.0, conf)), 3),
        "modelo": "+".join(dict.fromkeys(reg["modelos"])) or "regla",
        "tokens_entrada": int(t["pequeno"][0] + t["grande"][0] + t["ocr"][0] + sop[0]),
        "tokens_salida": int(t["pequeno"][1] + t["grande"][1] + t["ocr"][1] + sop[1]),
    }


def resumen_uso(registros):
    etapas = {"pequeno": [0, 0, 0], "grande": [0, 0, 0], "ocr_multimodal": [0, 0, 0]}
    for r in registros:
        for clave, destino in (("pequeno", "pequeno"), ("grande", "grande"), ("ocr", "ocr_multimodal")):
            ti, to = r["tokens"][clave]
            if ti or to:
                etapas[destino][0] += 1
                etapas[destino][1] += ti
                etapas[destino][2] += to
    sop = [r["soporte"]["tokens"] for r in registros if (r.get("soporte") or {}).get("tokens")]
    etapas["verificacion_soporte"] = [len(sop), sum(x[0] for x in sop), sum(x[1] for x in sop)]
    out = {k: {"llamadas": v[0], "tokens_entrada": v[1], "tokens_salida": v[2]} for k, v in etapas.items()}
    out["total"] = {"tokens_entrada": sum(v[1] for v in etapas.values()),
                    "tokens_salida": sum(v[2] for v in etapas.values())}
    reparto = {}
    for r in registros:
        reparto[r["etapa"]] = reparto.get(r["etapa"], 0) + 1
    out["reparto_etapas"] = reparto
    out["modelos"] = {"pequeno": config.MODELO_PEQUENO, "grande": config.MODELO_GRANDE, "backend": config.LLM_BACKEND}
    return out


def prioridad(reg):
    """Orden de la cola del auditor: primero la regla de tarifa (determinística), luego el riesgo de la IA."""
    t = reg.get("tarifa") or {}
    return (1 if t.get("aplica") else 0,
            reg.get("score_final") or 0,
            reg.get("score_grande") if reg.get("score_grande") is not None else -1,
            reg.get("score_pequeno") or 0)


def predicciones_top(regs, n):
    """Marca «revisar» solo las n historias de mayor prioridad (cola ordenada por riesgo, Cap. 1)."""
    orden = sorted(regs, key=prioridad, reverse=True)
    arriba = {r["id"] for r in orden[:n]}
    preds = []
    for r in regs:
        p = a_prediccion(r, corte=-1 if r["id"] in arriba else 2)  # fuerza revisar/bajo
        if r["id"] not in arriba:
            p["riesgo"], p["causa"] = "bajo", None
        elif not p["causa"]:
            p["causa"] = r.get("causa_grande") or r.get("causa_pequeno")
        preds.append(p)
    return preds


def predicciones_por_causa(regs, causas):
    """«revisar» = regla de tarifa (siempre) + historias cuya causa probable está en `causas`
    (p. ej. {"cie10_no_coincide", "soporte_verificado"}). El resto, «bajo»."""
    preds = []
    for r in regs:
        p = a_prediccion(r, corte=2)
        tarifa = (r.get("tarifa") or {}).get("aplica")
        cie = "cie10_no_coincide" in causas and r.get("causa") == "cie10_no_coincide"
        sop = "soporte_verificado" in causas and (r.get("soporte") or {}).get("falta") is True
        if tarifa or cie or sop:
            p["riesgo"] = "revisar"
            p["causa"] = "tarifa_contrato" if tarifa else ("cie10_no_coincide" if cie else "falta_soporte")
            p["confianza"] = 0.9
        else:
            p["riesgo"], p["causa"] = "bajo", None
        preds.append(p)
    return preds


INSTR_SOPORTE = """PROCEDIMIENTO FACTURADO: {codigo} - {nombre} (atención: {tipo}).
Pregunta única: ¿falta en esta historia el soporte documental que respalda ESE cobro? Soporte esperado según el caso:
registro de la atención con firma del profesional; si es examen, su resultado o informe; si es procedimiento, su
descripción; si es parto, nota del parto; si es hospitalización, evoluciones y epicrisis/egreso.
Marca falta=true SOLO si la ausencia es clara (la historia lo menciona como pendiente, no realizado, sin informe,
sin firma, o simplemente no aparece ningún soporte del procedimiento facturado). Si hay soporte razonable, false.
Responde SOLO JSON: {{"falta": true | false, "que_falta": "<breve>", "evidencia": "<cita breve>"}}"""


def verificar_soporte(historia, backend, nombres_proc, modelo, max_tokens):
    meta = historia.get("meta", {})
    codigo = str(meta.get("procedimiento", ""))
    instr = INSTR_SOPORTE.format(codigo=codigo, nombre=nombres_proc.get(codigo, "desconocido"),
                                 tipo=historia.get("tipo"))
    txt, ti, to = backend.llamar(modelo, SISTEMA, mensaje_usuario(historia, instr), max_tokens)
    m = re.search(r"\{.*\}", txt, re.S)
    d = json.loads(m.group(0)) if m else {}
    falta = d.get("falta")
    if isinstance(falta, str):
        falta = falta.strip().lower() in ("true", "si", "sí", "1")
    return {"falta": bool(falta), "que_falta": str(d.get("que_falta", ""))[:200],
            "evidencia": str(d.get("evidencia", ""))[:300], "modelo": modelo, "tokens": [ti, to]}
