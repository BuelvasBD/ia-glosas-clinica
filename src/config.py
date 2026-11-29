"""Configuración del prototipo. Todo se puede sobrescribir con variables de entorno (.env)."""
import os
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def _cargar_env():
    """Carga .env sin dependencias externas (KEY=VALUE por línea)."""
    archivo = RAIZ / ".env"
    if not archivo.exists():
        return
    for linea in archivo.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        k, v = linea.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_cargar_env()

# --- API de la clínica ---------------------------------------------------
API_BASE = os.getenv("CLINICA_API", "https://labs.proyectoasur.org/api/clinica").rstrip("/")
ARCHIVO_TOKEN = RAIZ / ".token"            # ignorado por git: el token NO se puede recuperar
ARCHIVO_EQUIPO = RAIZ / "resultados" / "equipo.json"
TOTAL_HISTORIAS = 300
MAX_ENVIOS_DIA = 20

# --- Equipo -------------------------------------------------------------
EQUIPO_NOMBRE = os.getenv("EQUIPO_NOMBRE", "Ayala-Buelvas IA Glosas")
EQUIPO_INTEGRANTES = [
    "Orlando José Ayala Cassiani IV",
    "Daniel José Buelvas Donado",
]

# --- Modelos (backend intercambiable: API comercial o servidor local vLLM) ---
LLM_BACKEND = os.getenv("LLM_BACKEND", "anthropic")          # anthropic | vllm
MODELO_PEQUENO = os.getenv("MODELO_PEQUENO", "claude-haiku-5-5")
MODELO_GRANDE = os.getenv("MODELO_GRANDE", "claude-sonnet-5-5")
VLLM_URL = os.getenv("VLLM_URL", "http://localhost:8000/v1")  # ruta privada (Cap. 3/4)

# --- Umbrales del Cap. 1 --------------------------------------------------
UMBRAL_BAJO = float(os.getenv("UMBRAL_BAJO", "0.15"))     # score < 0,15 -> «bajo» directo
UMBRAL_ALTO = float(os.getenv("UMBRAL_ALTO", "0.85"))     # score >= 0,85 -> «revisar» directo
CORTE_FINAL = float(os.getenv("CORTE_FINAL", "0.5"))      # score final >= corte -> «revisar»

# Salida máxima por llamada (Cap. 2: 40 tokens pequeño; 300/600 grande)
MAX_TOKENS_PEQUENO = int(os.getenv("MAX_TOKENS_PEQUENO", "60"))
MAX_TOKENS_GRANDE = int(os.getenv("MAX_TOKENS_GRANDE", "600"))

HILOS = int(os.getenv("HILOS", "6"))

# --- Regla de tarifa (sin IA). None = autodetectar campos ------------------
# Si `python src/main.py explorar` muestra otros nombres, ajústalos aquí o en .env
TARIFA_CAMPO_VALOR_HISTORIA = os.getenv("TARIFA_CAMPO_VALOR_HISTORIA") or None
TARIFA_CAMPO_VALOR_TABLA = os.getenv("TARIFA_CAMPO_VALOR_TABLA") or None
TARIFA_TOLERANCIA = float(os.getenv("TARIFA_TOLERANCIA", "0.01"))  # 1 % de diferencia

# --- Carpetas -------------------------------------------------------------
DIR_DATOS = RAIZ / "datos"            # historias descargadas (ignorado por git)
DIR_IMAGENES = DIR_DATOS / "imagenes"
DIR_RESULTADOS = RAIZ / "resultados"
ARCHIVO_HISTORIAS = DIR_DATOS / "historias.json"
ARCHIVO_TARIFAS = DIR_DATOS / "tarifas.json"
ARCHIVO_PREDICCIONES = DIR_RESULTADOS / "predicciones.json"
ARCHIVO_USO = DIR_RESULTADOS / "uso_tokens.json"
ARCHIVO_ENVIOS = DIR_RESULTADOS / "envios.json"
