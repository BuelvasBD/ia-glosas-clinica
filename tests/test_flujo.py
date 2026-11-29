"""Pruebas sin red: reparto por umbrales, modelo grande solo en dudosas, fallas, tokens y regla de tarifa."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import config  # noqa: E402
from api_clinica import ErrorAPI, ClienteClinica, extraer_lista, imagenes_desde_json  # noqa: E402
from clasificador import a_prediccion, clasificar, parsear_json, resumen_uso  # noqa: E402
from historias import normalizar  # noqa: E402
from tarifas import ReglaTarifa  # noqa: E402


@pytest.fixture(autouse=True)
def modelos_distintos(monkeypatch):
    """Las pruebas no dependen del .env del usuario (que puede usar el mismo modelo en ambos pasos)."""
    monkeypatch.setattr(config, "MODELO_PEQUENO", "modelo-pequeno-prueba")
    monkeypatch.setattr(config, "MODELO_GRANDE", "modelo-grande-prueba")
    monkeypatch.setattr(config, "UMBRAL_BAJO", 0.15)
    monkeypatch.setattr(config, "UMBRAL_ALTO", 0.85)
    monkeypatch.setattr(config, "CORTE_FINAL", 0.5)


class BackendFalso:
    """Devuelve scores preprogramados por id; registra qué modelo vio cada historia."""

    def __init__(self, scores_pequeno, grande=None, falla_grande=False, falla_pequeno=False):
        self.sp, self.gr = scores_pequeno, grande or {}
        self.falla_grande, self.falla_pequeno = falla_grande, falla_pequeno
        self.vistos = {config.MODELO_PEQUENO: [], config.MODELO_GRANDE: []}
        self.llamadas_pequeno = 0

    def llamar(self, modelo, sistema, usuario, max_tokens):
        hid = int(usuario.split("ID=")[1].split("\n")[0])
        self.vistos[modelo].append(hid)
        if modelo == config.MODELO_PEQUENO:
            self.llamadas_pequeno += 1
            if self.falla_pequeno:
                raise RuntimeError("timeout")
            return json.dumps({"s": self.sp[hid], "c": "cie10"}), 1000, 20
        if self.falla_grande:
            raise RuntimeError("503")
        riesgo, s = self.gr.get(hid, ("bajo", 0.2))
        return json.dumps({"riesgo": riesgo, "s": s, "c": "soporte", "evidencia": "x"}), 3000, 150


def historia(hid, extra=None):
    h = {"id": hid, "tipo": "corta", "escaneada": False, "texto": f"ID={hid}\nPaciente con ...", "meta": {}}
    h.update(extra or {})
    return h


def test_reparto_por_umbrales():
    b = BackendFalso({1: 0.05, 2: 0.95, 3: 0.5})
    r1, r2, r3 = (clasificar(historia(i), b) for i in (1, 2, 3))
    assert r1["etapa"] == "pequeno_bajo" and a_prediccion(r1)["riesgo"] == "bajo"
    assert r2["etapa"] == "pequeno_alto" and a_prediccion(r2)["riesgo"] == "revisar"
    assert r3["etapa"] == "grande"


def test_limites_exactos_de_umbral():
    b = BackendFalso({1: config.UMBRAL_BAJO, 2: config.UMBRAL_ALTO})
    assert clasificar(historia(1), b)["etapa"] == "grande"        # 0,15 ya es dudosa
    assert clasificar(historia(2), b)["etapa"] == "pequeno_alto"  # 0,85 va directo a revisar


def test_grande_solo_ve_dudosas():
    scores = {i: s for i, s in enumerate([0.01, 0.1, 0.3, 0.6, 0.9, 0.99, 0.5])}
    b = BackendFalso(scores)
    for i in scores:
        clasificar(historia(i), b)
    assert sorted(b.vistos[config.MODELO_PEQUENO]) == sorted(scores)
    assert sorted(b.vistos[config.MODELO_GRANDE]) == [2, 3, 6]


def test_grande_confirma_o_descarta():
    b = BackendFalso({1: 0.5, 2: 0.5}, grande={1: ("revisar", 0.3), 2: ("bajo", 0.7)})
    p1 = a_prediccion(clasificar(historia(1), b))
    p2 = a_prediccion(clasificar(historia(2), b))
    assert p1["riesgo"] == "revisar" and p1["causa"] == "falta_soporte"   # s se corrige a >= 0,5
    assert p2["riesgo"] == "bajo" and p2["causa"] is None                 # s se corrige a < 0,5


def test_falla_del_grande_nunca_aprueba():
    b = BackendFalso({1: 0.5}, falla_grande=True)
    r = clasificar(historia(1), b)
    assert r["etapa"] == "grande_fallo"
    assert a_prediccion(r)["riesgo"] == "revisar"
    assert a_prediccion(r, corte=0.99)["riesgo"] == "revisar"


def test_falla_del_pequeno_pasa_al_grande():
    b = BackendFalso({1: 0.01}, falla_pequeno=True)
    r = clasificar(historia(1), b)
    assert r["etapa"] == "grande" and 1 in b.vistos[config.MODELO_GRANDE]


def test_contabilidad_de_tokens():
    b = BackendFalso({1: 0.05, 2: 0.5})
    r1 = clasificar(historia(1), b)
    r2 = clasificar(historia(2, {"tokens_ocr": [500, 400]}), b)
    p1, p2 = a_prediccion(r1), a_prediccion(r2)
    assert (p1["tokens_entrada"], p1["tokens_salida"]) == (1000, 20)
    assert (p2["tokens_entrada"], p2["tokens_salida"]) == (1000 + 3000 + 500, 20 + 150 + 400)
    uso = resumen_uso([r1, r2])
    assert uso["pequeno"] == {"llamadas": 2, "tokens_entrada": 2000, "tokens_salida": 40}
    assert uso["grande"] == {"llamadas": 1, "tokens_entrada": 3000, "tokens_salida": 150}
    assert uso["total"]["tokens_entrada"] == 5500


def test_formato_de_prediccion_api():
    p = a_prediccion(clasificar(historia(7), BackendFalso({7: 0.97})))
    assert set(p) == {"id", "riesgo", "causa", "confianza", "modelo", "tokens_entrada", "tokens_salida"}
    assert p["riesgo"] in ("bajo", "revisar")
    assert p["causa"] in (None, "cie10_no_coincide", "falta_soporte", "tarifa_contrato")
    assert 0 <= p["confianza"] <= 1


def test_envio_exige_300():
    with pytest.raises(ErrorAPI):
        ClienteClinica(token="x").enviar_priorizacion([{"id": 1, "riesgo": "bajo"}])


def test_regla_tarifa_detecta_sobrecobro():
    regla = ReglaTarifa([{"eps": "EPS1", "codigo": "890201", "valor": 50000},
                         {"eps": "EPS2", "codigo": "890201", "valor": 45000}])
    h_ok = historia(1, {"meta": {"eps": "EPS1", "codigo": "890201", "valor_facturado": 50000}})
    h_mal = historia(2, {"meta": {"eps": "EPS2", "codigo": "890201", "valor_facturado": 50000}})
    assert regla.evaluar(h_ok)["aplica"] is False
    assert regla.evaluar(h_mal)["aplica"] is True
    reg = clasificar(h_mal, BackendFalso({2: 0.05}))
    reg["tarifa"] = regla.evaluar(h_mal)
    p = a_prediccion(reg)
    assert p["riesgo"] == "revisar" and p["causa"] == "tarifa_contrato"


def test_regla_tarifa_valor_en_texto_formato_colombiano():
    regla = ReglaTarifa({"items": [{"codigo": "C1", "tarifa": 100000}]})
    h = historia(1, {"meta": {"codigo": "C1"}, "texto": "ID=1\nValor facturado: $ 120.000"})
    assert regla.evaluar(h)["desviacion"] == pytest.approx(0.2)


def test_normalizacion_y_listas():
    h = normalizar({"id": "5", "tipo": "hospitalizacion", "escaneada": True, "texto": "abc", "eps": "X"})
    assert h["id"] == 5 and h["escaneada"] and h["texto"] == "abc" and h["meta"]["eps"] == "X"
    assert extraer_lista({"total": 2, "items": [{"id": 1}, {"id": 2}]}) == [{"id": 1}, {"id": 2}]
    assert extraer_lista([{"id": 1}]) == [{"id": 1}]


def test_imagen_en_base64():
    import base64
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 600
    assert imagenes_desde_json({"imagen": "data:image/png;base64," + base64.b64encode(png).decode()}) == [png]


def test_parsear_json_tolerante():
    assert parsear_json('Respuesta: {"s": 1.7, "c": "cie10"}')["s"] == 1.0
    with pytest.raises(ValueError):
        parsear_json("sin json")


def test_tarifas_formato_real_api():
    resp = {"moneda": "COP", "vigencia": "2026-10", "eps": {
        "EPS Mar Caribe": {"890201": {"procedimiento": "Consulta de urgencias", "valor_cop": 185000}},
        "EPS Guajira Salud": {"890201": {"procedimiento": "Consulta de urgencias", "valor_cop": 173900}}}}
    regla = ReglaTarifa(resp)
    assert regla.descripcion()["filas"] == 2
    base = {"tipo": "corta", "cie10_facturado": "J18.9", "procedimiento": "890201", "escaneada": False}
    ok = normalizar({"id": 1, "eps": "EPS Mar Caribe", "valor_cop": 185000, "texto": "x", **base})
    mal = normalizar({"id": 2, "eps": "EPS Guajira Salud", "valor_cop": 185000, "texto": "x", **base})
    assert regla.evaluar(ok)["aplica"] is False
    r = regla.evaluar(mal)
    assert r["aplica"] is True and r["tarifa"] == 173900


def test_escaneada_no_toma_la_nota_como_texto():
    h = normalizar({"id": 1, "escaneada": True, "texto": None, "url_imagen": "/x",
                    "nota": "Historia escaneada: descarga la imagen y aplica OCR antes de clasificar.",
                    "cie10_facturado": "J18.9"})
    assert h["texto"] == "" and "nota" not in h["meta"] and h["meta"]["cie10_facturado"] == "J18.9"


def test_valor_no_confunde_cie10_facturado():
    from tarifas import _campo_valor
    assert _campo_valor({"cie10_facturado": "J18.9", "procedimiento": "890201", "valor_cop": 185000}) == "valor_cop"
    assert _campo_valor({"cie10_facturado": "J18.9"}) is None


def test_reusar_pequeno_no_vuelve_a_llamarlo(monkeypatch):
    b = BackendFalso({1: 0.95})
    previo = clasificar(historia(1), b)
    assert previo["etapa"] == "pequeno_alto" and b.llamadas_pequeno == 1
    monkeypatch.setattr(config, "UMBRAL_ALTO", 1.01)   # todo lo marcado pasa al paso 3
    r = clasificar(historia(1), b, previo=previo)
    assert b.llamadas_pequeno == 1 and r["etapa"] == "grande" and r["tokens"]["pequeno"] == previo["tokens"]["pequeno"]


def test_ocr_cae_al_respaldo_si_no_hay_tesseract(monkeypatch):
    import ocr
    monkeypatch.setattr(ocr, "ocr_tesseract", lambda b: (_ for _ in ()).throw(RuntimeError("tesseract no instalado")))
    monkeypatch.setattr(ocr, "ocr_multimodal", lambda b, modelo=None: ("Paciente con neumonía " * 10, {"entrada": 900, "salida": 60}))
    texto, metodo, uso = ocr.ocr([b"img"])
    assert metodo == "multimodal" and uso == {"entrada": 900, "salida": 60} and "neumonía" in texto


def test_top_n_marca_solo_las_mas_riesgosas():
    from clasificador import predicciones_top
    b = BackendFalso({i: s for i, s in enumerate([0.95, 0.9, 0.05, 0.5, 0.99], start=1)},
                     grande={4: ("revisar", 0.6)})
    regs = [clasificar(historia(i), b) for i in range(1, 6)]
    regs[2]["tarifa"] = {"aplica": True}            # la regla de tarifa va primero aunque la IA diga bajo
    preds = {p["id"]: p for p in predicciones_top(regs, 2)}
    assert [i for i, p in preds.items() if p["riesgo"] == "revisar"] == [3, 5]
    assert preds[3]["causa"] == "tarifa_contrato" and len(preds) == 5


def test_envio_por_causas_y_soporte():
    from clasificador import predicciones_por_causa
    b = BackendFalso({1: 0.95, 2: 0.95, 3: 0.95, 4: 0.05})
    regs = [clasificar(historia(i), b) for i in range(1, 5)]
    regs[0]["causa"] = "cie10_no_coincide"
    regs[1]["causa"] = "falta_soporte"; regs[1]["soporte"] = {"falta": True, "tokens": [100, 10], "modelo": "m"}
    regs[2]["causa"] = "falta_soporte"; regs[2]["soporte"] = {"falta": False, "tokens": [100, 10], "modelo": "m"}
    regs[3]["tarifa"] = {"aplica": True}
    p = {x["id"]: x for x in predicciones_por_causa(regs, {"cie10_no_coincide", "soporte_verificado"})}
    assert [p[i]["riesgo"] for i in (1, 2, 3, 4)] == ["revisar", "revisar", "bajo", "revisar"]
    assert [p[i]["causa"] for i in (1, 2, 4)] == ["cie10_no_coincide", "falta_soporte", "tarifa_contrato"]
    assert p[2]["tokens_entrada"] == regs[1]["tokens"]["pequeno"][0] + regs[1]["tokens"]["grande"][0] + 100
    solo = {x["id"]: x["riesgo"] for x in predicciones_por_causa(regs, {"cie10_no_coincide"})}
    assert solo == {1: "revisar", 2: "bajo", 3: "bajo", 4: "revisar"}
