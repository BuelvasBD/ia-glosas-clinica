"""Cliente de la API de la Clínica (labs.proyectoasur.org/api/clinica).

Endpoints (openapi.json):
  POST /equipos                    registrar equipo UNA sola vez -> token (no recuperable)
  GET  /historias?pagina&tam&tipo&escaneada
  GET  /historias/{id}             detalle
  GET  /historias/{id}/imagen      imagen para OCR (las 60 escaneadas)
  GET  /tarifas                    tarifas del contrato (no están en la historia)
  POST /priorizacion               exactamente 300 predicciones juntas
Autenticación: Authorization: Bearer <token>
"""
import base64
import json
import time

import requests

import config

CLAVES_LISTA = ("items", "historias", "datos", "data", "resultados", "results", "registros")


class ErrorAPI(RuntimeError):
    pass


def leer_token():
    if not config.ARCHIVO_TOKEN.exists():
        raise ErrorAPI("No hay token. Ejecuta primero: python src/main.py registrar")
    return config.ARCHIVO_TOKEN.read_text(encoding="utf-8").strip()


class ClienteClinica:
    def __init__(self, token=None, base=None, sesion=None):
        self.base = (base or config.API_BASE).rstrip("/")
        self.token = token
        self.s = sesion or requests.Session()

    # -- utilidades ------------------------------------------------------
    def _h(self, auth=True):
        h = {"Accept": "application/json"}
        if auth:
            h["Authorization"] = f"Bearer {self.token or leer_token()}"
        return h

    def _get(self, ruta, params=None, crudo=False):
        for intento in range(4):
            r = self.s.get(f"{self.base}{ruta}", headers=self._h(), params=params, timeout=60)
            if r.status_code in (429, 502, 503, 504):
                time.sleep(2 ** intento)
                continue
            break
        if r.status_code >= 400:
            raise ErrorAPI(f"GET {ruta} -> {r.status_code}: {r.text[:500]}")
        return r if crudo else r.json()

    # -- endpoints -------------------------------------------------------
    def salud(self):
        return self.s.get(f"{self.base}/salud", timeout=30).json()

    def registrar_equipo(self, nombre, integrantes):
        r = self.s.post(
            f"{self.base}/equipos",
            json={"nombre": nombre, "integrantes": integrantes},
            headers=self._h(auth=False),
            timeout=60,
        )
        if r.status_code >= 400:
            raise ErrorAPI(f"POST /equipos -> {r.status_code}: {r.text[:500]}")
        return r.json()

    def listar_historias(self, pagina=1, tam=100, **filtros):
        params = {"pagina": pagina, "tam": tam}
        params.update({k: v for k, v in filtros.items() if v is not None})
        return self._get("/historias", params)

    def todas_las_historias(self, tam=100):
        """Recorre todas las páginas y devuelve la lista completa."""
        todas, pagina = [], 1
        while True:
            resp = self.listar_historias(pagina=pagina, tam=tam)
            lote = extraer_lista(resp)
            if not lote:
                break
            todas.extend(lote)
            total = resp.get("total") if isinstance(resp, dict) else None
            if (total and len(todas) >= total) or len(lote) < tam:
                break
            pagina += 1
        return todas

    def detalle(self, historia_id):
        return self._get(f"/historias/{historia_id}")

    def imagenes(self, historia_id):
        """Devuelve una lista de bytes de imagen (una por página)."""
        r = self._get(f"/historias/{historia_id}/imagen", crudo=True)
        tipo = r.headers.get("content-type", "")
        if tipo.startswith("image/") or tipo == "application/octet-stream":
            return [r.content]
        return imagenes_desde_json(r.json(), self)

    def tarifas(self):
        return self._get("/tarifas")

    def enviar_priorizacion(self, predicciones):
        if len(predicciones) != config.TOTAL_HISTORIAS:
            raise ErrorAPI(f"Hay {len(predicciones)} predicciones; la API exige {config.TOTAL_HISTORIAS} juntas.")
        r = self.s.post(f"{self.base}/priorizacion", json=predicciones, headers=self._h(), timeout=120)
        if r.status_code >= 400:
            raise ErrorAPI(f"POST /priorizacion -> {r.status_code}: {r.text[:800]}")
        return r.json()


# -- normalización (la doc no publica el esquema de respuesta) --------------
def extraer_lista(resp):
    if isinstance(resp, list):
        return resp
    if isinstance(resp, dict):
        for k in CLAVES_LISTA:
            if isinstance(resp.get(k), list):
                return resp[k]
        for v in resp.values():
            if isinstance(v, list) and v and isinstance(v[0], dict):
                return v
    return []


def _decodificar_b64(valor):
    if "," in valor[:100] and valor.startswith("data:"):
        valor = valor.split(",", 1)[1]
    return base64.b64decode(valor)


def imagenes_desde_json(datos, cliente=None):
    """Acepta {imagen: b64}, {paginas: [b64...]}, {url: ...} o data URLs."""
    salida = []

    def visitar(v):
        if isinstance(v, str):
            if v.startswith("data:image") or (len(v) > 500 and " " not in v[:200]):
                try:
                    salida.append(_decodificar_b64(v))
                except Exception:
                    pass
            elif v.startswith("http") and cliente is not None:
                r = cliente.s.get(v, headers=cliente._h(), timeout=60)
                if r.ok:
                    salida.append(r.content)
        elif isinstance(v, list):
            for x in v:
                visitar(x)
        elif isinstance(v, dict):
            for x in v.values():
                visitar(x)

    visitar(datos)
    return salida


def guardar_json(ruta, datos):
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")


def leer_json(ruta, defecto=None):
    if not ruta.exists():
        return defecto
    return json.loads(ruta.read_text(encoding="utf-8"))
