"""
OPEN-CAREER-COACH · tests/test_apt.py
Tests del módulo A.P.T.: esquema, validación, medias, volcado a Excel y endpoints.

Autor conceptual: Claude (Anthropic)
Director del proyecto: Javi Ciborro (@papayaykware)
Licencia del código: MIT
"""

import shutil
import subprocess
from pathlib import Path

import openpyxl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.apt import compute_scores, fill_template, load_schema, validate_input
from src.apt.excel_io import TemplateMismatchError
from src.apt.router import router
from src.apt.schema import TEMPLATE_FILENAME, default_data_dir

NOMINALES = {8, 16, 17, 108, 109, 110, 111, 112, 113, 114, 117, 130}


@pytest.fixture(scope="module")
def schema():
    return load_schema()


def _con_mapa(schema):
    return next(f for f in schema.factores.values() if f.mapa_puntuacion)


# ───────────── Esquema ─────────────

class TestSchema:
    def test_recuentos(self, schema):
        assert len(schema.factores) == 131
        assert len(schema.areas) == 12
        assert sorted(schema.factores) == list(range(1, 132))
        assert sum(a["n_factores"] for a in schema.areas) == 131

    def test_nominales_excluidos_de_media(self, schema):
        excluidos = {f.id for f in schema.factores.values() if not f.incluir_en_media}
        assert excluidos == NOMINALES

    def test_ids_duplicados_se_rechazan(self, tmp_path):
        import json
        raw = json.loads((default_data_dir() / "apt_schema.json").read_text(encoding="utf-8"))
        raw["fases"]["III"]["areas"][0]["factores"][1]["id"] = raw["fases"]["III"]["areas"][0]["factores"][0]["id"]
        p = tmp_path / "s.json"
        p.write_text(json.dumps(raw), encoding="utf-8")
        with pytest.raises(ValueError, match="duplicado"):
            load_schema(p)


# ───────────── Validación ─────────────

class TestValidacion:
    def test_numero_na_y_vacio(self, schema):
        r = validate_input(schema, {"1": 4, "2": "N/A", "3": "", "4": None, "5": "3"})
        assert r.valido
        assert r.entradas[1].puntuacion == 4
        assert r.entradas[2].na and r.entradas[2].puntuacion is None
        assert 3 not in r.entradas and 4 not in r.entradas
        assert r.entradas[5].puntuacion == 3

    @pytest.mark.parametrize("valor", [0, 6, 3.5, -1, True, "abc", [1]])
    def test_valores_invalidos(self, schema, valor):
        r = validate_input(schema, {"1": valor})
        assert not r.valido and r.errores[0]["id"] == 1

    def test_factor_desconocido(self, schema):
        r = validate_input(schema, {"0": 3, "132": 3, "x": 3})
        assert len(r.errores) == 3

    def test_opcion_con_mapa(self, schema):
        f = _con_mapa(schema)
        r = validate_input(schema, {f.id: f.opciones[2].upper()})   # insensible a mayúsculas
        assert r.valido and r.entradas[f.id].puntuacion == 3 and r.entradas[f.id].origen == "opcion"

    def test_nominal_guarda_categoria_sin_puntuar(self, schema):
        r = validate_input(schema, {"130": "híbrido habitual"})
        assert r.valido
        e = r.entradas[130]
        assert e.categoria == "Híbrido habitual" and e.puntuacion is None and not e.na

    def test_no_aplica_es_categoria_en_130_y_na_en_el_resto(self, schema):
        r = validate_input(schema, {"130": "No aplica", "1": "No aplica", "2": "n/a"})
        assert r.valido
        assert r.entradas[130].categoria == "No aplica" and not r.entradas[130].na
        assert r.entradas[1].na and r.entradas[2].na

    def test_numero_en_nominal_avisa(self, schema):
        r = validate_input(schema, {"108": 3})
        assert r.valido and r.avisos and r.avisos[0]["id"] == 108

    def test_opcion_sin_mapa_pide_numero(self, schema):
        f = schema.factor(12)                      # escala de 4 opciones
        r = validate_input(schema, {"12": f.opciones[0]})
        assert not r.valido and "numérica" in r.errores[0]["mensaje"]
        assert 12 not in r.entradas

    def test_observaciones(self, schema):
        r = validate_input(schema, {"1": 3}, {"1": "  evidencia  ", "2": "", "3": "solo texto"})
        assert r.entradas[1].observacion == "evidencia"
        assert 2 not in r.entradas
        assert r.entradas[3].origen == "observacion" and r.entradas[3].puntuacion is None
        assert not validate_input(schema, None, {"1": 5}).valido
        assert not validate_input(schema, None, {"500": "x"}).valido

    def test_ficha(self, schema):
        r = validate_input(schema, ficha={"puesto": "Auxiliar", "fecha": "2026-12-09", "modalidad": "remoto"})
        assert r.valido and r.ficha["modalidad"] == "Remoto" and r.ficha["fecha"].year == 2026
        assert not validate_input(schema, ficha={"modalidad": "mixto"}).valido
        assert not validate_input(schema, ficha={"fecha": "09/12/2026"}).valido
        assert not validate_input(schema, ficha={"version_modelo": "v3"}).valido
        assert not validate_input(schema, ficha={"inventado": "x"}).valido


# ───────────── Medias ─────────────

class TestScoring:
    def test_media_area_y_global(self, schema):
        r = validate_input(schema, {"1": 2, "2": 4, "3": "N/A"})      # área 1: factores 1-9
        out = compute_scores(schema, r.entradas)
        a1 = out["areas"][0]
        n_incl = sum(1 for f in schema.factores_de_area(1) if f.incluir_en_media)
        assert n_incl == 8                       # el factor 8 (nominal) está en el área 1
        assert a1["media"] == 3.0 and a1["n_puntuados_en_media"] == 2 and a1["n_na"] == 1
        assert a1["cobertura"] == round(2 / n_incl, 2)
        assert out["global"] == 3.0 and out["areas_con_datos"] == 1

    def test_nominal_no_entra_en_media_pero_si_en_excel(self, schema):
        # factor 8 (nominal) está en el área 2 junto a ordinales
        area = schema.factor(8).area
        ordinal = next(f for f in schema.factores_de_area(area) if f.incluir_en_media)
        r = validate_input(schema, {str(ordinal.id): 5, "8": 1})
        a = compute_scores(schema, r.entradas)["areas"][area - 1]
        assert a["media"] == 5.0
        assert a["media_excel"] == 3.0
        assert a["n_puntuados_total"] == 2 and a["n_puntuados_en_media"] == 1

    def test_sin_datos(self, schema):
        out = compute_scores(schema, {})
        assert out["global"] is None and out["global_excel"] is None
        assert all(a["media"] is None for a in out["areas"])

    def test_revisar_en_piloto(self, schema):
        r = validate_input(schema, {"10": 3, "11": 3})
        assert compute_scores(schema, r.entradas)["factores_a_revisar_en_piloto"] == [10]


# ───────────── Excel ─────────────

def _relleno(schema, tmp_path, puntuaciones, observaciones=None, ficha=None):
    r = validate_input(schema, puntuaciones, observaciones, ficha)
    assert r.valido, r.errores
    return r, fill_template(schema, r, tmp_path / "out.xlsx")


class TestExcel:
    def test_celdas_correctas_y_estructura_conservada(self, schema, tmp_path):
        f = next(x for x in schema.factores.values() if x.mapa_puntuacion and x.id > 10)
        r, out = _relleno(schema, tmp_path,
                          {"1": 4, "2": "N/A", "130": "Remoto 100%", f.id: 5},
                          {"1": "visto en entrevista"},
                          {"puesto": "Auxiliar de clínica", "fecha": "2026-12-09", "modalidad": "Híbrido"})
        wb = openpyxl.load_workbook(out)
        f1 = schema.factor(1)
        assert wb[f1.hoja][f1.celda_puntuacion].value == 4
        assert wb[f1.hoja][f1.celda_observaciones].value == "visto en entrevista"
        f2 = schema.factor(2)
        assert wb[f2.hoja][f2.celda_puntuacion].value == "N/A"
        f130 = schema.factor(130)
        assert wb[f130.hoja][f130.celda_puntuacion].value is None
        assert wb[f130.hoja][f130.celda_observaciones].value.startswith("Categoría: ")
        ficha = wb["Ficha de Puesto"]
        assert ficha["B3"].value == "Auxiliar de clínica" and ficha["E6"].value == "Híbrido"
        # estructura: gráfico, validaciones, fórmulas, nº de hojas
        assert len(wb.sheetnames) == 20
        assert len(wb["Dashboard"]._charts) == 1
        assert all(len(wb[h].data_validations.dataValidation) == 1 for h in wb.sheetnames if h.startswith("Fase III"))
        assert str(wb["Dashboard"]["B4"].value).startswith("=IFERROR(AVERAGE(")
        assert wb.calculation.fullCalcOnLoad is True

    def test_informe_con_errores_no_se_vuelca(self, schema, tmp_path):
        r = validate_input(schema, {"1": 9})
        with pytest.raises(ValueError):
            fill_template(schema, r, tmp_path / "x.xlsx")

    def test_plantilla_con_valores_se_rechaza(self, schema, tmp_path):
        wb = openpyxl.load_workbook(default_data_dir() / TEMPLATE_FILENAME)
        f = schema.factor(1)
        wb[f.hoja][f.celda_puntuacion] = 3
        sucia = tmp_path / "sucia.xlsx"
        wb.save(sucia)
        with pytest.raises(TemplateMismatchError):
            fill_template(schema, validate_input(schema, {"1": 2}), tmp_path / "o.xlsx", template_path=sucia)

    @pytest.mark.skipif(shutil.which("soffice") is None, reason="LibreOffice no disponible")
    def test_dashboard_de_excel_coincide_con_media_excel(self, schema, tmp_path):
        """Recalcula con LibreOffice y compara cada media del Dashboard con compute_scores."""
        import random
        rnd = random.Random(7)
        punt = {str(fid): rnd.randint(1, 5) for fid in schema.factores if rnd.random() < 0.7}
        punt.update({"2": "N/A", "20": "N/A"})
        r, out = _relleno(schema, tmp_path, punt)
        calc = tmp_path / "calc"
        subprocess.run(["soffice", "--headless", "--convert-to", "xlsx", "--outdir", str(calc), str(out)],
                       check=True, capture_output=True, timeout=180)
        dash = openpyxl.load_workbook(calc / "out.xlsx", data_only=True)["Dashboard"]
        res = compute_scores(schema, r.entradas)
        for area, a in zip(schema.areas, res["areas"]):
            celda = area["dashboard"]["celda_media"].split("!")[1]
            esperado = a["media_excel"]
            obtenido = dash[celda].value
            assert obtenido not in (None, ""), (area["nombre"], celda)
            assert round(float(obtenido), 2) == esperado, (area["nombre"], obtenido, esperado)
        assert round(float(dash["B17"].value), 2) == res["global_excel"]


# ───────────── API ─────────────

@pytest.fixture(scope="module")
def client():
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


class TestApi:
    def test_schema_resumen_y_completo(self, client):
        r = client.get("/apt/schema").json()
        assert len(r["areas"]) == 12 and "factores" not in r["areas"][0]
        assert len(client.get("/apt/schema?completo=true").json()["fases"]["III"]["areas"]) == 12

    def test_factor(self, client):
        assert client.get("/apt/schema/factores/8").json()["escala_tipo"] == "nominal"
        assert client.get("/apt/schema/factores/999").status_code == 404

    def test_validate_devuelve_200_con_errores(self, client):
        r = client.post("/apt/validate", json={"puntuaciones": {"1": 9}})
        assert r.status_code == 200 and r.json()["valido"] is False

    def test_score_ok_y_422(self, client):
        ok = client.post("/apt/score", json={"puntuaciones": {"1": 2, "2": 4}})
        assert ok.status_code == 200 and ok.json()["resultado"]["global"] == 3.0
        bad = client.post("/apt/score", json={"puntuaciones": {"1": 9}})
        assert bad.status_code == 422 and bad.json()["detail"]["errores"]

    def test_fill_devuelve_xlsx_valido(self, client, tmp_path):
        r = client.post("/apt/fill", json={"puntuaciones": {"1": 4}, "ficha": {"puesto": "Cuidador"}})
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("application/vnd.openxmlformats")
        p = tmp_path / "r.xlsx"
        p.write_bytes(r.content)
        assert openpyxl.load_workbook(p)["Ficha de Puesto"]["B3"].value == "Cuidador"
        assert client.post("/apt/fill", json={"puntuaciones": {"1": 9}}).status_code == 422
