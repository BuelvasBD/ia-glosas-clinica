"""Prototipo del Cap. 6 — IA privada contra las glosas (Clínica Caribe Salud Integral).

Uso:
  python src/main.py registrar            # UNA sola vez por pareja; guarda el token en .token
  python src/main.py explorar             # muestra la estructura real de la API (sin gastar tokens de IA)
  python src/main.py descargar            # baja las 300 historias + tarifas; OCR a las escaneadas
  python src/main.py clasificar           # modelo pequeño (100 %) + grande (dudosas) + regla de tarifa
  python src/main.py enviar [--corte 0.5] # un único POST /priorizacion con las 300 predicciones
  python src/main.py mejor                # mejor envío (para el informe)
  python src/main.py todo                 # descargar + clasificar + enviar
"""
import argparse
import datetime as dt
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

import config
from api_clinica import ClienteClinica, ErrorAPI, extraer_lista, guardar_json, leer_json
from historias import normalizar


# ---------------------------------------------------------------- registrar
def cmd_registrar(a):
    if config.ARCHIVO_TOKEN.exists():
        sys.exit("Ya existe .token: el equipo ya está registrado. La API permite UN registro por pareja "
                 "(crear equipos extra anula el criterio 5). No se registra otro.")
    integrantes = a.integrantes or config.EQUIPO_INTEGRANTES
    nombre = a.nombre or config.EQUIPO_NOMBRE
    print(f"Equipo: {nombre}\nIntegrantes: {', '.join(integrantes)}")
    if not a.si and input("¿Registrar? Solo se puede hacer una vez [escribe SI]: ").strip() != "SI":
        sys.exit("Cancelado.")
    resp = ClienteClinica().registrar_equipo(nombre, integrantes)
    token = resp.get("token") or resp.get("access_token") or resp.get("api_key")
    if not token:
        guardar_json(config.DIR_RESULTADOS / "registro_respuesta_SIN_TOKEN.json", resp)
        sys.exit(f"No encontré el token en la respuesta: {list(resp)}. Revísala y guárdalo a mano en .token")
    config.ARCHIVO_TOKEN.write_text(token, encoding="utf-8")
    publico = {k: v for k, v in resp.items() if "token" not in k.lower() and "key" not in k.lower()}
    publico.update({"nombre": nombre, "integrantes": integrantes,
                    "registrado_en": dt.datetime.now().isoformat(timespec="seconds")})
    guardar_json(config.ARCHIVO_EQUIPO, publico)
    print("Registrado. Token guardado en .token (NO se sube a git; haz una copia segura: no se puede recuperar).")


# ---------------------------------------------------------------- explorar
def _recortar(v, n=160):
    if isinstance(v, str):
        return v if len(v) <= n else f"{v[:n]}… ({len(v)} caracteres)"
    if isinstance(v, list):
        return [_recortar(x, n) for x in v[:3]] + ([f"… ({len(v)} elementos)"] if len(v) > 3 else [])
    if isinstance(v, dict):
        return {k: _recortar(x, n) for k, x in v.items()}
    return v


def cmd_explorar(a):
    c = ClienteClinica()
    info = {"salud": c.salud()}
    pag = c.listar_historias(pagina=1, tam=3)
    info["listado_claves"] = list(pag) if isinstance(pag, dict) else "lista"
    info["listado_ejemplo"] = _recortar(pag)
    lote = extraer_lista(pag)
    if lote:
        hid = normalizar(lote[0])["id"]
        info["detalle_ejemplo"] = _recortar(c.detalle(hid))
    esc = extraer_lista(c.listar_historias(pagina=1, tam=1, escaneada=True))
    if esc:
        hid = normalizar(esc[0])["id"]
        info["detalle_escaneada"] = _recortar(c.detalle(hid))
        r = c._get(f"/historias/{hid}/imagen", crudo=True)
        info["imagen_content_type"] = r.headers.get("content-type")
        info["imagen_bytes"] = len(r.content)
    tar = c.tarifas()
    info["tarifas_ejemplo"] = _recortar(tar)
    from tarifas import ReglaTarifa
    info["regla_tarifa_detectada"] = ReglaTarifa(tar).descripcion()
    guardar_json(config.DIR_RESULTADOS / "estructura_api.json", info)
    print(json.dumps(info, ensure_ascii=False, indent=2))
    print("\nGuardado en resultados/estructura_api.json")


# ---------------------------------------------------------------- descargar
def cmd_descargar(a):
    from ocr import ocr

    c = ClienteClinica()
    lista = c.todas_las_historias()
    print(f"Listado: {len(lista)} historias")
    previas = {h["id"]: h for h in leer_json(config.ARCHIVO_HISTORIAS, [])}
    salida = []

    def bajar(item):
        try:
            return _bajar(item)
        except Exception as e:  # una historia con error no detiene la descarga
            h = normalizar(item)
            h.update(origen_texto="error", error=str(e)[:300])
            print(f"  [{h['id']}] ERROR: {e}")
            return h

    def _bajar(item):
        hid = normalizar(item)["id"]
        if hid in previas and len(previas[hid]["texto"].split()) >= 30 and previas[hid].get("origen_texto") != "error" \
                and not a.rehacer:
            return previas[hid]
        crudo = dict(item)
        try:
            crudo.update(c.detalle(hid))
        except ErrorAPI as e:
            print(f"  [{hid}] sin detalle: {e}")
        h = normalizar(crudo)
        h["origen_texto"] = "api"
        if h["escaneada"] or len(h["texto"].split()) < 30:
            imgs = c.imagenes(hid)
            config.DIR_IMAGENES.mkdir(parents=True, exist_ok=True)
            for i, b in enumerate(imgs):
                (config.DIR_IMAGENES / f"{hid}_{i}.img").write_bytes(b)
            texto, metodo, uso = ocr(imgs)
            h["texto"] = (h["texto"] + "\n" + texto).strip() if h["texto"] else texto
            h["origen_texto"] = metodo
            h["escaneada"] = True
            h["tokens_ocr"] = [uso["entrada"], uso["salida"]]
        return h

    with ThreadPoolExecutor(max_workers=8) as ex:
        futuros = [ex.submit(bajar, it) for it in lista]
        for i, f in enumerate(as_completed(futuros), 1):
            salida.append(f.result())
            if i % 25 == 0:
                print(f"  {i}/{len(lista)}")
    salida.sort(key=lambda h: h["id"])
    guardar_json(config.ARCHIVO_HISTORIAS, salida)
    guardar_json(config.ARCHIVO_TARIFAS, c.tarifas())
    esc = sum(h["escaneada"] for h in salida)
    vacias = [h["id"] for h in salida if len(h["texto"].split()) < 30]
    errores = [h["id"] for h in salida if h.get("origen_texto") == "error"]
    sin_ocr = [h["id"] for h in salida if h["escaneada"] and len(h["texto"].split()) < 30]
    if sin_ocr:
        print(f"ATENCIÓN: {len(sin_ocr)} escaneadas SIN texto tras el OCR: {sin_ocr[:10]}. ¿Tesseract instalado? "
              f"Vuelve a ejecutar `descargar` (reintenta solo esas).")
    if errores:
        print(f"ATENCIÓN: {len(errores)} historias con error {errores[:20]}: vuelve a ejecutar `descargar` (reintenta solo esas).")
    print(f"Guardadas {len(salida)} historias ({esc} escaneadas con OCR) y tarifas.")
    if vacias:
        print(f"ATENCIÓN: {len(vacias)} historias casi sin texto: {vacias[:20]} -> revisa `explorar`.")
    if len(salida) != config.TOTAL_HISTORIAS:
        print(f"ATENCIÓN: se esperaban {config.TOTAL_HISTORIAS} historias.")


# ---------------------------------------------------------------- clasificar
def cmd_clasificar(a):
    from clasificador import clasificar, crear_backend, resumen_uso
    from tarifas import ReglaTarifa

    historias = leer_json(config.ARCHIVO_HISTORIAS)
    if not historias:
        sys.exit("Primero: python src/main.py descargar")
    regla = ReglaTarifa(leer_json(config.ARCHIVO_TARIFAS, {}))
    anteriores = {r["id"]: r for r in leer_json(config.ARCHIVO_PREDICCIONES, [])}
    if a.rehacer:
        previos = {}
    elif a.reusar_pequeno:
        # se reanuda: solo se saltan las ya clasificadas con los umbrales y el modelo grande actuales
        palabras = {h["id"]: len(h["texto"].split()) for h in historias}

        def vigente(i, r):
            if r["errores"] or r["palabras"] != palabras.get(i) or r["palabras"] == 0:
                return False
            if r.get("umbrales"):
                return r["umbrales"][:2] == [config.UMBRAL_BAJO, config.UMBRAL_ALTO]
            # registros de versiones anteriores: válidos si su ruteo coincide con los umbrales actuales
            if r["etapa"] == "pequeno_bajo":
                return r["score_pequeno"] < config.UMBRAL_BAJO
            if r["etapa"] == "grande":
                return r["score_grande"] is not None and r["score_pequeno"] < config.UMBRAL_ALTO
            return False

        previos = {i: r for i, r in anteriores.items() if vigente(i, r)}
    else:
        previos = anteriores
    pendientes = [h for h in historias if h["id"] not in previos or previos[h["id"]]["errores"]]
    if a.limite:
        pendientes = pendientes[: a.limite]
    print(f"Clasificando {len(pendientes)} historias (ya hechas: {len(historias) - len(pendientes)}) "
          f"con {config.MODELO_PEQUENO} / {config.MODELO_GRANDE} [{config.LLM_BACKEND}]")
    backend = crear_backend()
    registros = dict(anteriores) if a.reusar_pequeno else dict(previos)

    def guardar():
        regs = sorted(registros.values(), key=lambda r: r["id"])
        guardar_json(config.ARCHIVO_PREDICCIONES, regs)
        guardar_json(config.ARCHIVO_USO, resumen_uso(regs))

    with ThreadPoolExecutor(max_workers=config.HILOS) as ex:
        futuros = {ex.submit(clasificar, h, backend, None, None,
                             anteriores.get(h["id"]) if a.reusar_pequeno else None): h for h in pendientes}
        for i, f in enumerate(as_completed(futuros), 1):
            registros[f.result()["id"]] = f.result()
            if i % 10 == 0:
                guardar()
                print(f"  {i}/{len(pendientes)}")

    sin_tarifa = 0
    por_id = {h["id"]: h for h in historias}
    for r in registros.values():
        r["tarifa"] = regla.evaluar(por_id[r["id"]]) if r["id"] in por_id else None
        sin_tarifa += r["tarifa"] is None
    guardar()
    uso = resumen_uso(list(registros.values()))
    print(json.dumps(uso, ensure_ascii=False, indent=2))
    if sin_tarifa:
        print(f"Regla de tarifa no evaluable en {sin_tarifa} historias (revisa campos con `explorar`).")


# ---------------------------------------------------------------- enviar
def _envios():
    return leer_json(config.ARCHIVO_ENVIOS, [])


def cmd_enviar(a):
    from clasificador import a_prediccion

    regs = leer_json(config.ARCHIVO_PREDICCIONES)
    if not regs:
        sys.exit("Primero: python src/main.py clasificar")
    if len(regs) != config.TOTAL_HISTORIAS:
        sys.exit(f"Hay {len(regs)} predicciones; la API exige {config.TOTAL_HISTORIAS} juntas.")
    corte = config.CORTE_FINAL if a.corte is None else a.corte
    if a.causas:
        from clasificador import predicciones_por_causa
        preds = predicciones_por_causa(regs, set(a.causas.split(",")))
        corte = f"causas {a.causas} + tarifa"
    elif a.top:
        from clasificador import predicciones_top
        preds = predicciones_top(regs, a.top)
        corte = f"top {a.top}"
    else:
        preds = [a_prediccion(r, corte) for r in regs]
    n_rev = sum(p["riesgo"] == "revisar" for p in preds)
    hoy = dt.date.today().isoformat()
    usados = sum(1 for e in _envios() if e["fecha"].startswith(hoy))
    print(f"Corte {corte}: {n_rev} «revisar» / {len(preds) - n_rev} «bajo». Envíos hoy: {usados}/{config.MAX_ENVIOS_DIA}")
    if usados >= config.MAX_ENVIOS_DIA:
        sys.exit("Límite de 20 envíos diarios alcanzado.")
    if a.simular:
        guardar_json(config.DIR_RESULTADOS / "envio_simulado.json", preds)
        print("Simulación: guardado resultados/envio_simulado.json (no se envió).")
        return
    if not a.si and input("¿Enviar a la API? [escribe SI]: ").strip() != "SI":
        sys.exit("Cancelado.")
    resp = ClienteClinica().enviar_priorizacion(preds)
    envios = _envios()
    envios.append({
        "fecha": dt.datetime.now().isoformat(timespec="seconds"), "corte": corte,
        "umbral_bajo": config.UMBRAL_BAJO, "umbral_alto": config.UMBRAL_ALTO,
        "revisar": n_rev, "tokens_entrada": sum(p["tokens_entrada"] for p in preds),
        "tokens_salida": sum(p["tokens_salida"] for p in preds), "respuesta": resp,
    })
    guardar_json(config.ARCHIVO_ENVIOS, envios)
    guardar_json(config.DIR_RESULTADOS / f"envio_{len(envios):02d}.json", preds)
    print(json.dumps(resp, ensure_ascii=False, indent=2))


def _f1(e):
    r = e.get("respuesta", {})
    for k in ("f1", "F1", "f1_revisar"):
        if k in r:
            return float(r[k])
    m = r.get("metrica") or r.get("metricas") or r.get("metrics") or {}
    for k in ("f1", "F1", "f1_revisar"):
        if k in m:
            return float(m[k])
    return -1


def cmd_mejor(a):
    envios = _envios()
    if not envios:
        sys.exit("Aún no hay envíos.")
    mejor = max(envios, key=_f1)
    print(f"Envíos realizados: {len(envios)}")
    print(json.dumps(mejor, ensure_ascii=False, indent=2))
    guardar_json(config.DIR_RESULTADOS / "mejor_envio.json", mejor)


def cmd_modelos(a):
    from clasificador import BackendOpenAI
    if config.LLM_BACKEND not in ("openai", "vllm"):
        sys.exit("Este comando es para LLM_BACKEND=openai (Gemini, Groq, Ollama, vLLM).")
    for m in BackendOpenAI().modelos():
        print(m)


def cmd_probar(a):
    """Una llamada mínima a cada modelo para confirmar clave, nombre de modelo y formato JSON."""
    from clasificador import INSTR_PEQUENO, SISTEMA, crear_backend, parsear_json
    b = crear_backend()
    for modelo, mt in ((config.MODELO_PEQUENO, config.MAX_TOKENS_PEQUENO), (config.MODELO_GRANDE, config.MAX_TOKENS_GRANDE)):
        txt, ti, to = b.llamar(modelo, SISTEMA, "HISTORIA CLÍNICA:\nPaciente con neumonía. CIE-10 registrado: "
                                                "K35.8 (apendicitis).\n\n" + INSTR_PEQUENO, mt)
        print(f"{modelo}: {txt.strip()[:200]!r} | tokens {ti}/{to} | JSON -> {parsear_json(txt)}")


def cmd_diagnostico(a):
    """Distribución de scores, regla de tarifa y cuántas quedarían en «revisar» según el corte o el top N."""
    from collections import Counter
    from clasificador import prioridad
    regs = leer_json(config.ARCHIVO_PREDICCIONES)
    tar = [r for r in regs if (r.get("tarifa") or {}).get("aplica")]
    print(f"Regla de tarifa marca: {len(tar)} historias")
    print("score_final (redondeado):", dict(sorted(Counter(round(r["score_final"], 1) for r in regs).items())))
    print("score_grande:", dict(sorted(Counter(round(r["score_grande"], 1) for r in regs
                                                if r.get("score_grande") is not None).items())))
    print("score_pequeno:", dict(sorted(Counter(round(r["score_pequeno"], 1) for r in regs).items())))
    print("etapas:", dict(Counter(r["etapa"] for r in regs)))
    print("causas (todas):", dict(Counter(r.get("causa") for r in regs)))
    cie = sum(1 for r in regs if r.get("causa") == "cie10_no_coincide")
    sop = [r["soporte"]["falta"] for r in regs if (r.get("soporte") or {}).get("modelo")]
    print(f"Envío por causas -> tarifa {len(tar)} + cie10 {cie}; soporte verificado: {len(sop)} revisadas, "
          f"{sum(sop)} con faltante")
    orden = sorted(regs, key=prioridad, reverse=True)
    for n in (25, 30, 35, 40, 45, 50, 60):
        print(f"top {n}: prioridad mínima {prioridad(orden[n - 1])}")


def cmd_soporte(a):
    """Paso focalizado: ¿falta el soporte del procedimiento facturado? Solo para historias que el flujo marcó
    con causa «falta_soporte» (y no por tarifa ni CIE-10). Reanudable."""
    from clasificador import crear_backend, resumen_uso, verificar_soporte
    regs = leer_json(config.ARCHIVO_PREDICCIONES)
    hist = {h["id"]: h for h in leer_json(config.ARCHIVO_HISTORIAS)}
    tar = leer_json(config.ARCHIVO_TARIFAS, {})
    nombres = {}
    for _eps, procs in (tar.get("eps") or {}).items():
        for cod, info in procs.items():
            if isinstance(info, dict):
                nombres[str(cod)] = info.get("procedimiento", "")
    modelo = os.getenv("MODELO_SOPORTE") or config.MODELO_GRANDE
    objetivo = [r for r in regs if r.get("causa") == "falta_soporte" and r.get("score_final", 0) >= config.CORTE_FINAL
                and not (r.get("tarifa") or {}).get("aplica") and not (r.get("soporte") or {}).get("modelo")]
    if a.todas:
        objetivo = [r for r in regs if not (r.get("soporte") or {}).get("modelo")
                    and not (r.get("tarifa") or {}).get("aplica") and r.get("causa") != "cie10_no_coincide"]
    print(f"Verificando soporte en {len(objetivo)} historias con {modelo}")
    b = crear_backend()
    por_id = {r["id"]: r for r in regs}

    def uno(r):
        try:
            return r["id"], verificar_soporte(hist[r["id"]], b, nombres, modelo, config.MAX_TOKENS_GRANDE)
        except Exception as e:
            return r["id"], {"error": str(e)[:200]}

    with ThreadPoolExecutor(max_workers=config.HILOS) as ex:
        for i, (hid, res) in enumerate(ex.map(uno, objetivo), 1):
            if "error" not in res:
                por_id[hid]["soporte"] = res
            else:
                print(f"  [{hid}] {res['error']}")
            if i % 10 == 0:
                guardar_json(config.ARCHIVO_PREDICCIONES, regs)
                print(f"  {i}/{len(objetivo)}", flush=True)
    guardar_json(config.ARCHIVO_PREDICCIONES, regs)
    guardar_json(config.ARCHIVO_USO, resumen_uso(regs))
    n = sum(1 for r in regs if (r.get("soporte") or {}).get("falta") is True)
    print(f"Con soporte faltante confirmado: {n}")


def cmd_todo(a):
    cmd_descargar(a)
    cmd_clasificar(a)
    cmd_enviar(a)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("registrar")
    r.add_argument("--nombre")
    r.add_argument("--integrantes", nargs="+")
    r.add_argument("--si", action="store_true", help="no pedir confirmación")
    sub.add_parser("explorar")
    d = sub.add_parser("descargar")
    d.add_argument("--rehacer", action="store_true")
    c = sub.add_parser("clasificar")
    c.add_argument("--rehacer", action="store_true", help="ignora resultados previos (vuelve a gastar tokens)")
    c.add_argument("--limite", type=int, help="clasificar solo N historias (prueba)")
    c.add_argument("--reusar-pequeno", action="store_true",
                   help="reutiliza el score del modelo pequeño ya calculado (mismo texto) y rehace ruteo + paso 3")
    e = sub.add_parser("enviar")
    e.add_argument("--corte", type=float, help="score final mínimo para «revisar» (defecto 0.5)")
    e.add_argument("--simular", action="store_true")
    e.add_argument("--si", action="store_true")
    e.add_argument("--top", type=int, help="marca «revisar» solo las N historias de mayor riesgo")
    e.add_argument("--causas", help="p. ej. cie10_no_coincide,soporte_verificado (la regla de tarifa siempre entra)")
    sub.add_parser("mejor")
    sub.add_parser("modelos", help="lista los modelos del proveedor (backend openai)")
    sub.add_parser("probar", help="una llamada de prueba a cada modelo")
    sub.add_parser("diagnostico", help="distribución de scores y regla de tarifa")
    so = sub.add_parser("soporte", help="verificación focalizada de soporte documental (reanudable)")
    so.add_argument("--todas", action="store_true", help="verificar todas (salvo tarifa y CIE-10)")
    t = sub.add_parser("todo")
    t.add_argument("--rehacer", action="store_true")
    t.add_argument("--limite", type=int)
    t.add_argument("--corte", type=float)
    t.add_argument("--simular", action="store_true")
    t.add_argument("--si", action="store_true")
    t.add_argument("--top", type=int)
    a = p.parse_args(argv)
    {"registrar": cmd_registrar, "explorar": cmd_explorar, "descargar": cmd_descargar,
     "clasificar": cmd_clasificar, "enviar": cmd_enviar, "mejor": cmd_mejor, "todo": cmd_todo,
     "modelos": cmd_modelos, "probar": cmd_probar, "diagnostico": cmd_diagnostico, "soporte": cmd_soporte}[a.cmd](a)


if __name__ == "__main__":
    main()

