"""Regla determinística de tarifa (sin IA) — observación O4 del informe.

La tarifa no está en la historia: se consulta en GET /tarifas y se compara con
el valor facturado. Como la API no publica el esquema, se autodetecta:
  * llave de cruce = campos de texto que aparecen en la historia y en la tabla
    (p. ej. eps, codigo, servicio, cups);
  * valor = campo numérico con "valor"/"tarifa"/"precio"/"facturado".
Se puede fijar a mano con TARIFA_CAMPO_VALOR_* en .env.
"""
import re

import config
from api_clinica import extraer_lista

PALABRAS_VALOR = ("valor", "tarifa", "precio", "facturado", "cobrado", "monto", "total")
RE_VALOR_TEXTO = re.compile(
    r"(?:valor|total)\s+(?:facturado|cobrado|a\s+facturar)[^\d$]{0,20}\$?\s*([\d\.\,]+)", re.I)


def _num(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        s = re.sub(r"[^\d,\.]", "", v)
        if not s:
            return None
        # formato colombiano 1.234.567,89
        miles_con_punto = "," not in s and re.fullmatch(r"\d{1,3}(\.\d{3})+", s)
        miles_con_coma = "." not in s and re.fullmatch(r"\d{1,3}(,\d{3}){2,}", s)
        if miles_con_coma:
            s = s.replace(",", "")
        elif miles_con_punto or s.count(".") > 1 or ("," in s and s.rfind(",") > s.rfind(".")):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
        try:
            return float(s)
        except ValueError:
            return None
    return None


def _campo_valor(d, preferido=None):
    """Campo con el valor en dinero. Prioridad: valor_* > tarifa/precio > facturado/total. Nunca códigos (cie10)."""
    if preferido and preferido in d:
        return preferido
    for palabra in PALABRAS_VALOR:
        for k, v in d.items():
            kl = k.lower()
            if palabra in kl and "cie" not in kl and "codigo" not in kl and _num(v) is not None \
                    and not isinstance(v, str) or (palabra in kl and isinstance(v, str) and "cie" not in kl
                                                   and re.fullmatch(r"[\$\s\d\.,]+", v or "")):
                return k
    return None


def _anidadas(nodo, ruta, salida):
    """Recorre {"eps": {EPS: {codigo: {"valor_cop": v}}}} y produce filas planas."""
    if isinstance(nodo, dict):
        campo = _campo_valor({k: v for k, v in nodo.items() if not isinstance(v, (dict, list))})
        if campo and len(ruta) >= 1:
            fila = dict(zip(("eps", "procedimiento", "nivel3"), ruta))
            fila["valor_cop"] = nodo[campo]
            salida.append(fila)
            return
        for k, v in nodo.items():
            if isinstance(v, dict):
                _anidadas(v, ruta + [k], salida)


def tabla(resp):
    """Lista plana de filas de tarifa (dicts)."""
    filas = extraer_lista(resp)
    if filas:
        return filas
    if isinstance(resp, dict) and isinstance(resp.get("eps"), dict):  # formato real de la API
        planas = []
        _anidadas(resp["eps"], [], planas)
        if planas:
            return planas
    if isinstance(resp, dict):  # {"EPS1": {"CUPS1": 100}} o {"codigo": valor}
        planas = []
        for k, v in resp.items():
            if isinstance(v, dict):
                for k2, v2 in v.items():
                    if _num(v2) is not None:
                        planas.append({"grupo": k, "codigo": k2, "valor": v2})
            elif _num(v) is not None:
                planas.append({"codigo": k, "valor": v})
        return planas
    return []


def _aplanar(meta, prefijo=""):
    plano = {}
    for k, v in meta.items():
        if isinstance(v, dict):
            plano.update(_aplanar(v, f"{prefijo}{k}."))
        else:
            plano[f"{prefijo}{k}"] = v
            plano.setdefault(k, v)
    return plano


class ReglaTarifa:
    def __init__(self, tarifas_resp):
        self.filas = tabla(tarifas_resp)
        self.campo_tabla = None
        if self.filas:
            self.campo_tabla = _campo_valor(self.filas[0], config.TARIFA_CAMPO_VALOR_TABLA)
        self.llaves_tabla = [k for k, v in (self.filas[0].items() if self.filas else [])
                             if k != self.campo_tabla and isinstance(v, (str, int)) and not isinstance(v, bool)]

    def evaluar(self, historia):
        """Devuelve dict {aplica, desviacion, facturado, tarifa, llave} o None si no se puede evaluar."""
        if not self.filas or not self.campo_tabla:
            return None
        meta = _aplanar(historia.get("meta", {}))
        campo_h = _campo_valor(meta, config.TARIFA_CAMPO_VALOR_HISTORIA)
        facturado = _num(meta.get(campo_h)) if campo_h else None
        if facturado is None:
            m = RE_VALOR_TEXTO.search(historia.get("texto", ""))
            facturado = _num(m.group(1)) if m else None
        if facturado is None:
            return None

        comunes = [k for k in self.llaves_tabla if k in meta]
        if not comunes:  # cruce por valores: algún valor de la fila aparece en la historia
            valores_h = {str(v).strip().lower() for v in meta.values() if isinstance(v, (str, int))}
            candidatas = [f for f in self.filas
                          if any(str(f[k]).strip().lower() in valores_h for k in self.llaves_tabla)]
        else:
            candidatas = [f for f in self.filas
                          if all(str(f.get(k)).strip().lower() == str(meta.get(k)).strip().lower() for k in comunes)]
        if len(candidatas) != 1:
            # 0 o varias filas: elegir la más específica (más llaves coincidentes)
            if not candidatas:
                return None
            candidatas.sort(key=lambda f: -sum(str(f.get(k)).lower() == str(meta.get(k, "")).lower()
                                                for k in self.llaves_tabla))
        fila = candidatas[0]
        tarifa = _num(fila.get(self.campo_tabla))
        if not tarifa:
            return None
        desv = (facturado - tarifa) / tarifa
        return {
            "aplica": abs(desv) > config.TARIFA_TOLERANCIA,
            "desviacion": round(desv, 4),
            "facturado": facturado,
            "tarifa": tarifa,
            "llave": {k: fila.get(k) for k in self.llaves_tabla},
        }

    def descripcion(self):
        return {"filas": len(self.filas), "campo_valor_tabla": self.campo_tabla, "llaves": self.llaves_tabla}
