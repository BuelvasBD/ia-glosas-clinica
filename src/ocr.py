"""Paso 1 del flujo: OCR de las historias escaneadas (60 de 300 en la muestra).

Principal: Tesseract con idioma español (spa), local, sin tokens.
Respaldo: lectura multimodal con el modelo pequeño si Tesseract no está
instalado o devuelve muy poco texto (se contabilizan esos tokens aparte).
"""
import base64
import io
import os

import config

MIN_CARACTERES = 60   # menos que esto = Tesseract no leyó nada útil


def ocr_tesseract(imagen_bytes):
    import pytesseract
    from PIL import Image, ImageOps

    if os.getenv("TESSERACT_CMD"):  # p. ej. C:\\Program Files\\Tesseract-OCR\\tesseract.exe
        pytesseract.pytesseract.tesseract_cmd = os.getenv("TESSERACT_CMD")

    img = Image.open(io.BytesIO(imagen_bytes))
    img = ImageOps.grayscale(img)
    # Escaneos pequeños: ampliar mejora la lectura de Tesseract
    if img.width < 1500:
        f = 1500 / img.width
        img = img.resize((int(img.width * f), int(img.height * f)))
    return pytesseract.image_to_string(img, lang="spa", config="--psm 6")


def _tipo_mime(imagen_bytes):
    if imagen_bytes[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if imagen_bytes[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if imagen_bytes[:4] == b"RIFF":
        return "image/webp"
    return "image/png"


INSTRUCCION_OCR = ("Transcribe literalmente todo el texto de esta historia clínica escaneada. "
                   "Solo el texto, sin comentarios.")


def ocr_multimodal_openai(imagen_bytes, modelo=None):
    """Respaldo multimodal por API compatible con OpenAI (p. ej. Gemini). Devuelve (texto, uso)."""
    from clasificador import BackendOpenAI

    b = BackendOpenAI()
    url = f"data:{_tipo_mime(imagen_bytes)};base64,{base64.b64encode(imagen_bytes).decode()}"
    d = b._post({
        "model": os.getenv("MODELO_OCR") or config.MODELO_PEQUENO, "max_tokens": 8000, "temperature": 0,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": INSTRUCCION_OCR},
            {"type": "image_url", "image_url": {"url": url}},
        ]}],
    })
    texto = d["choices"][0]["message"].get("content") or ""
    uso = d.get("usage") or {}
    return texto, {"entrada": uso.get("prompt_tokens", 0), "salida": uso.get("completion_tokens", 0)}


def ocr_multimodal(imagen_bytes, modelo=None):
    """Transcribe la imagen con el modelo (respaldo). Devuelve (texto, uso)."""
    if config.LLM_BACKEND in ("openai", "vllm"):
        return ocr_multimodal_openai(imagen_bytes, modelo)
    import anthropic

    cliente = anthropic.Anthropic()
    r = cliente.messages.create(
        model=modelo or config.MODELO_PEQUENO,
        max_tokens=4000,
        messages=[{
            "role": "user",
            "content": [
                {"type": "image", "source": {
                    "type": "base64", "media_type": _tipo_mime(imagen_bytes),
                    "data": base64.b64encode(imagen_bytes).decode()}},
                {"type": "text", "text": INSTRUCCION_OCR},
            ],
        }],
    )
    texto = "".join(b.text for b in r.content if getattr(b, "type", "") == "text")
    return texto, {"entrada": r.usage.input_tokens, "salida": r.usage.output_tokens}


def ocr(imagenes, permitir_respaldo=True):
    """OCR de todas las páginas. Devuelve (texto, metodo, uso_tokens)."""
    uso = {"entrada": 0, "salida": 0}
    texto = ""
    try:
        texto = "\n".join(ocr_tesseract(b) for b in imagenes)
        if len(texto.strip()) >= MIN_CARACTERES or not permitir_respaldo:
            return texto, "tesseract-spa", uso
    except Exception as e:  # Tesseract no instalado o imagen ilegible
        if not permitir_respaldo:
            raise
        print(f"  [ocr] Tesseract falló ({e}); uso respaldo multimodal")
    try:
        partes = []
        for b in imagenes:
            t, u = ocr_multimodal(b)
            partes.append(t)
            uso["entrada"] += u["entrada"]
            uso["salida"] += u["salida"]
        texto_mm = "\n".join(partes)
        if len(texto_mm.strip()) < MIN_CARACTERES:
            raise RuntimeError("el respaldo multimodal devolvió muy poco texto")
        return texto_mm, "multimodal", uso
    except Exception as e:
        print(f"  [ocr] ATENCIÓN: respaldo multimodal falló ({e}); se conserva lo que leyó Tesseract")
        return texto, "tesseract-spa-parcial", uso
