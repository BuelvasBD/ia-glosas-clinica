"""Mide el «impuesto de tokenización» del español (Cap. 2.1) con el tokenizador real del modelo.

Dos métodos:
  anthropic   endpoint oficial de conteo (messages.count_tokens, gratuito) sobre las 300 historias.
  regresion   sin llamadas extra: usa los tokens de entrada reales que devolvió el modelo pequeño
              en `clasificar` y ajusta  tokens = instrucciones + b x palabras  (b = tokens/palabra).
              Sirve con cualquier proveedor (Gemini, Groq, vLLM...).

  python src/medir_tokens.py                      # anthropic si LLM_BACKEND=anthropic, si no regresion
  python src/medir_tokens.py --metodo regresion
"""
import argparse
import json

import config
from api_clinica import guardar_json, leer_json


def _resumen(por_tipo, extra):
    total = {"historias": 0, "palabras": 0, "tokens": 0}
    for t in por_tipo.values():
        t["tokens_por_palabra"] = round(t["tokens"] / t["palabras"], 3) if t["palabras"] else None
        t["palabras_promedio"] = round(t["palabras"] / t["historias"]) if t["historias"] else 0
        for k in ("historias", "palabras", "tokens"):
            total[k] += t[k]
    total["tokens_por_palabra"] = round(total["tokens"] / total["palabras"], 3)
    return {**extra, "por_tipo": por_tipo, "total": total}


def medir_anthropic(modelo):
    import anthropic

    c = anthropic.Anthropic()
    base = c.messages.count_tokens(model=modelo, messages=[{"role": "user", "content": "."}]).input_tokens
    historias = leer_json(config.ARCHIVO_HISTORIAS)
    if not historias:
        raise SystemExit("Primero: python src/main.py descargar")
    por_tipo = {}
    for h in historias:
        if not h["texto"].strip():
            continue
        n = c.messages.count_tokens(model=modelo, messages=[{"role": "user", "content": h["texto"]}]).input_tokens
        t = por_tipo.setdefault(h["tipo"], {"historias": 0, "palabras": 0, "tokens": 0})
        t["historias"] += 1
        t["palabras"] += len(h["texto"].split())
        t["tokens"] += max(0, n - base)
    return _resumen(por_tipo, {"modelo": modelo, "metodo": "messages.count_tokens (Anthropic)",
                               "sobrecarga_mensaje": base})


def medir_regresion():
    regs = [r for r in leer_json(config.ARCHIVO_PREDICCIONES, []) if r["tokens"]["pequeno"][0] and r["palabras"]]
    if len(regs) < 10:
        raise SystemExit("Primero: python src/main.py clasificar")
    xs = [r["palabras"] for r in regs]
    ys = [r["tokens"]["pequeno"][0] for r in regs]
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sum((x - mx) ** 2 for x in xs)
    a = my - b * mx
    ss_res = sum((y - (a + b * x)) ** 2 for x, y in zip(xs, ys))
    ss_tot = sum((y - my) ** 2 for y in ys)
    por_tipo = {}
    for r in regs:
        t = por_tipo.setdefault(r["tipo"], {"historias": 0, "palabras": 0, "tokens": 0})
        t["historias"] += 1
        t["palabras"] += r["palabras"]
        t["tokens"] += max(0, round(r["tokens"]["pequeno"][0] - a))
    return _resumen(por_tipo, {
        "modelo": config.MODELO_PEQUENO, "backend": config.LLM_BACKEND,
        "metodo": "regresión lineal tokens_entrada = a + b·palabras sobre las llamadas reales del modelo pequeño",
        "tokens_por_palabra_pendiente_b": round(b, 3), "instrucciones_a": round(a), "r2": round(1 - ss_res / ss_tot, 4),
    })


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--modelo", default=config.MODELO_PEQUENO)
    p.add_argument("--metodo", choices=["anthropic", "regresion"],
                   default="anthropic" if config.LLM_BACKEND == "anthropic" else "regresion")
    a = p.parse_args()
    res = medir_anthropic(a.modelo) if a.metodo == "anthropic" else medir_regresion()
    guardar_json(config.DIR_RESULTADOS / "medicion_tokens.json", res)
    print(json.dumps(res, ensure_ascii=False, indent=2))
