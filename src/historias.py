"""Normaliza una historia de la API a {id, tipo, escaneada, texto, meta}.

La documentación de la API no publica el esquema de respuesta de /historias,
así que se buscan los nombres de campo más probables. `python src/main.py explorar`
muestra la estructura real para confirmarlo.
"""
CLAVES_ID = ("id", "historia_id", "id_historia")
CLAVES_TEXTO = ("texto", "contenido", "historia", "cuerpo", "text", "texto_historia")
CLAVES_IGNORAR = ("nota", "url_imagen")  # avisos de la API, no son contenido clínico
CLAVES_TIPO = ("tipo", "tipo_atencion", "servicio_tipo")
CLAVES_ESCANEADA = ("escaneada", "es_escaneada", "scanned", "requiere_ocr")


def _primera(d, claves, defecto=None):
    for k in claves:
        if k in d and d[k] not in (None, ""):
            return d[k]
    return defecto


def texto_de(d):
    """Texto clínico: campo conocido o, si no, el string más largo del JSON."""
    t = _primera(d, CLAVES_TEXTO)
    if isinstance(t, str):
        return t
    if isinstance(t, list):
        return "\n".join(str(x) for x in t)
    if isinstance(t, dict):
        return "\n".join(f"{k}: {v}" for k, v in t.items())
    largos = [v for k, v in d.items() if isinstance(v, str) and k not in CLAVES_IGNORAR]
    largos.sort(key=len, reverse=True)
    return largos[0] if largos and len(largos[0]) > 200 else ""


def normalizar(d):
    hid = _primera(d, CLAVES_ID)
    texto = texto_de(d)
    escaneada = _primera(d, CLAVES_ESCANEADA, False)
    meta = {k: v for k, v in d.items()
            if not (isinstance(v, str) and v == texto) and k not in CLAVES_TEXTO and k not in CLAVES_IGNORAR}
    return {
        "id": int(hid),
        "tipo": _primera(d, CLAVES_TIPO, "desconocido"),
        "escaneada": bool(escaneada),
        "texto": texto,
        "meta": meta,
    }


def contar_palabras(texto):
    return len(texto.split())
