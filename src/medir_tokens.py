"""Mide el «impuesto de tokenización» del español (Cap. 2.1) con el tokenizador real del modelo.

Usa el endpoint oficial de conteo de tokens de Anthropic (messages.count_tokens, gratuito)
sobre las 300 historias descargadas y reporta tokens por palabra, por tipo de historia.

  python src/medir_tokens.py [--modelo claude-haiku-5-5]
"""
import argparse
import json

import config
from api_clinica import guardar_json, leer_json


def medir(modelo):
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
    total = {"historias": 0, "palabras": 0, "tokens": 0}
    for t in por_tipo.values():
        t["tokens_por_palabra"] = round(t["tokens"] / t["palabras"], 3)
        t["palabras_promedio"] = round(t["palabras"] / t["historias"])
        for k in ("historias", "palabras", "tokens"):
            total[k] += t[k]
    total["tokens_por_palabra"] = round(total["tokens"] / total["palabras"], 3)
    return {"modelo": modelo, "metodo": "messages.count_tokens (Anthropic)", "sobrecarga_mensaje": base,
            "por_tipo": por_tipo, "total": total}


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--modelo", default=config.MODELO_PEQUENO)
    res = medir(p.parse_args().modelo)
    guardar_json(config.DIR_RESULTADOS / "medicion_tokens.json", res)
    print(json.dumps(res, ensure_ascii=False, indent=2))
