# IA privada contra las glosas de una clínica — Prototipo (Cap. 6)

Proyecto de Aula · Corte 3 · **Arquitectura en la Nube** · Universidad de la Costa (CUC) · 2026-2
Grupo 24456 · Docente (rol de cliente): Ing. Rodolfo Cañas Cervantes

**Integrantes**
- Orlando José Ayala Cassiani IV
- Daniel José Buelvas Donado

Cliente ficticio: *Clínica Caribe Salud Integral* (Barranquilla, 180 camas). Las 300 historias de la API son ficticias.

---

## Qué hace

Implementa el flujo del Capítulo 1 del informe contra la API de la clínica
(`https://labs.proyectoasur.org/api/clinica`, documentación en `/docs`):

```
Historia ──► [1] OCR (solo escaneadas, Tesseract spa) ──► [2] Modelo pequeño (100 %)
                                                          │ score < 0,15  → «bajo»
                                                          │ score ≥ 0,85  → «revisar»
                                                          └ dudosa       → [3] Modelo grande confirma/descarta
                                        Regla de tarifa (sin IA, GET /tarifas) ──► marca «tarifa_contrato»
                                                                   ▼
                                       [4] Auditor humano firma (la IA no factura ni decide)
```

| Paso del enunciado | Implementación |
|---|---|
| 1. Registrar al equipo una sola vez (`POST /equipos`) y guardar el token | `python src/main.py registrar` guarda el token en `.token` (ignorado por git) y se niega a registrar un segundo equipo |
| 2. Descargar las historias; las 60 escaneadas con OCR | `descargar` baja las 300 historias y `src/ocr.py` aplica Tesseract (`spa`) a las que llegan como imagen, con respaldo multimodal |
| 3. Clasificar en bajo/revisar con causa probable | `src/clasificador.py`: modelo pequeño (Claude Haiku 5.5) para todas; modelo grande (Claude Sonnet 5.5) solo para las dudosas. Si el grande falla, la historia queda en «revisar» |
| 4. Enviar las 300 predicciones juntas con tokens de entrada y salida | `enviar` hace un único `POST /priorizacion` y guarda la respuesta (código de verificación, `envio_id`, métricas) en `resultados/envios.json` |

El backend de modelos es **intercambiable**: en el prototipo se usa la API comercial porque las historias son
ficticias; en producción (Cap. 4) el mismo código apunta a vLLM con Qwen2.5-7B/32B dentro de la clínica
(`LLM_BACKEND=openai`, `LLM_URL=http://<vm-gpu>:8000/v1`). Con `LLM_BACKEND=openai` sirve cualquier proveedor
compatible con OpenAI: Gemini (capa gratuita), Groq, Ollama o vLLM.

## Estructura

```
src/
  main.py           CLI: registrar · explorar · descargar · clasificar · enviar · mejor · modelos · probar · todo
  api_clinica.py    cliente HTTP (Bearer token, paginación, imágenes, tarifas, priorización)
  historias.py      normaliza la respuesta de la API a {id, tipo, escaneada, texto, meta}
  ocr.py            Tesseract spa + respaldo multimodal
  clasificador.py   modelo pequeño → grande (dudosas), umbrales, formato de envío, conteo de tokens
  tarifas.py        regla determinística de tarifa (observación O4: la IA no ve tarifas)
  medir_tokens.py   tokens/palabra del español con el tokenizador real (Cap. 2.1)
  config.py         umbrales, modelos y rutas (todo sobrescribible por .env)
analisis/
  calculos.py       Anexo A: todos los números de los Cap. 0, 2, 3, 4 y 5 → tabla_calculos.csv
tests/
  test_flujo.py     pruebas sin red
resultados/         predicciones.json, uso_tokens.json, envios.json, mejor_envio.json
```

## Cómo ejecutarlo

Requisitos: Python 3.10+, [Tesseract](https://github.com/tesseract-ocr/tesseract) con el idioma español
(`sudo apt install tesseract-ocr tesseract-ocr-spa` · Windows: instalador de UB Mannheim marcando *Spanish*)
y una clave de la API de Anthropic.

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                   # poner ANTHROPIC_API_KEY

python -m pytest -q                                    # pruebas sin red

python src/main.py registrar     # ⚠️ UNA sola vez por pareja (ver abajo)
python src/main.py explorar      # confirma la estructura real de la API (no gasta tokens de IA)
python src/main.py descargar     # 300 historias + tarifas + OCR
python src/main.py clasificar    # guarda resultados/predicciones.json y uso_tokens.json
python src/medir_tokens.py       # tokens/palabra medidos → resultados/medicion_tokens.json
python src/main.py enviar --simular   # revisa el JSON sin enviar
python src/main.py enviar        # envío real (máx. 20 al día)
python src/main.py mejor         # datos del mejor envío para el informe
```

### Sin saldo: Gemini gratis

1. Crea una clave gratis en https://aistudio.google.com/apikey.
2. En `.env` usa la **Opción 2** de `.env.example` (`LLM_BACKEND=openai`, `LLM_URL`, `LLM_API_KEY`).
3. `python src/main.py modelos` lista los modelos disponibles; pon uno *flash-lite* o *flash* como pequeño y uno
   *flash* o *pro* como grande (sin el prefijo `models/`).
4. `python src/main.py probar` hace una llamada de prueba a cada modelo antes de gastar cuota.
5. Sigue el flujo normal. `PAUSA_ENTRE_LLAMADAS` mantiene el ritmo dentro del límite gratuito; si aparecen
   errores 429 el programa espera y reintenta solo. `medir_tokens.py` usa entonces el método de regresión sobre
   los tokens reales devueltos por el modelo.

La capa gratuita puede usar los datos enviados para mejorar los productos de Google: se acepta **solo** porque las
300 historias son ficticias (observación O5); con historias reales no se haría.

### ⚠️ Reglas de la API

- **Un solo registro por pareja.** El token **no se puede recuperar**: haz copia de `.token`.
  Si uno de los dos ya registró el equipo, **no** se vuelve a registrar: se copia ese token en `.token`.
  Crear equipos extra para saltarse el límite anula el criterio 5.
- **Máximo 20 envíos al día**, siempre con las **300 predicciones juntas** (menos de 300 → 422).
- La API devuelve precisión, recall y F1 de «revisar» y un **código de verificación** (tipo `CLX-…`) que va en el informe.

### Ajustar sin volver a gastar tokens

`clasificar` guarda el score de cada historia, así que se pueden probar varios cortes reenviando sin volver a llamar
a los modelos:

```bash
python src/main.py enviar --corte 0.4
python src/main.py enviar --corte 0.6
```

Bajar el corte sube el recall de «revisar»; subirlo sube la precisión. Para cambiar los umbrales del Cap. 1
(`UMBRAL_BAJO`, `UMBRAL_ALTO`) o el prompt sí hay que reclasificar: `python src/main.py clasificar --rehacer`.

### Si la API usa otros nombres de campo

La documentación pública no trae el esquema de respuesta de `/historias` ni de `/tarifas`. El código autodetecta
los nombres más comunes; `explorar` guarda la estructura real en `resultados/estructura_api.json`. Si la regla de
tarifa no se puede evaluar, se fijan los campos en `.env` (`TARIFA_CAMPO_VALOR_HISTORIA`, `TARIFA_CAMPO_VALOR_TABLA`).

## Privacidad

Las historias descargadas (`datos/`) y el token (`.token`) no se suben al repositorio. `resultados/predicciones.json`
guarda identificador, score, causa y una evidencia corta, no el texto de la historia (Res. 1995 de 1999).
