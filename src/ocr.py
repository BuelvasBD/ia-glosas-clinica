"""Paso 1 del flujo: OCR de las historias escaneadas (60 de 300 en la muestra).

Principal: Tesseract con idioma español (spa), local, sin tokens.
Respaldo: lectura multimodal con el modelo pequeño si Tesseract no está
instalado o devuelve muy poco texto (se contabilizan esos tokens aparte).
"""
import base64
import io

import config

MIN_CARACTERES = 60   # menos que esto = Tesseract no leyó nada útil


def ocr_tesseract(imagen_bytes):
    import pytesseract
    from PIL import Image, ImageOps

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


def ocr_multimodal(imagen_bytes, modelo=None):
    """Transcribe la imagen con el modelo (respaldo). Devuelve (texto, uso)."""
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
                {"type": "text", "text": "Transcribe literalmente todo el texto de esta historia clínica escaneada. "
                                         "Solo el texto, sin comentarios."},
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
        return "\n".join(partes), "multimodal", uso
    except Exception as e:
        print(f"  [ocr] respaldo multimodal falló ({e}); se conserva lo que leyó Tesseract")
        return texto, "tesseract-spa-parcial", uso
