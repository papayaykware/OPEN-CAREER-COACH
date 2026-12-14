"""
OPEN-CAREER-COACH · src/apt/router.py
Endpoints REST del módulo A.P.T.

    GET  /apt/schema                  → Esquema (resumen; ?completo=true para todo)
    GET  /apt/schema/factores/{id}    → Un factor
    POST /apt/validate                → Valida y normaliza (200 con 'valido': false si hay errores)
    POST /apt/score                   → Valida y calcula medias (422 si hay errores)
    POST /apt/fill                    → Valida y devuelve el Excel relleno (422 si hay errores)

Sin persistencia: el módulo no guarda nada; cada petición es independiente.

Autor conceptual: Claude (Anthropic)
Director del proyecto: Javi Ciborro (@papayaykware)
Licencia del código: MIT
"""

from __future__ import annotations

import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel, Field

from .excel_io import TemplateMismatchError, fill_template
from .schema import AptSchema, load_schema
from .scoring import compute_scores
from .validation import validate_input

router = APIRouter(prefix="/apt", tags=["APT"])

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@lru_cache(maxsize=1)
def get_schema() -> AptSchema:
    return load_schema()


class AptInput(BaseModel):
    puntuaciones: dict[str, Any] = Field(
        default_factory=dict,
        description="id de factor → 1-5, 'N/A' u opción de la escala. Vacío = sin responder.",
        examples=[{"1": 4, "2": "N/A", "8": "Mixtas"}],
    )
    observaciones: dict[str, str] = Field(default_factory=dict)
    ficha: dict[str, Any] = Field(
        default_factory=dict,
        description="Campos de la ficha de puesto (puesto, fecha AAAA-MM-DD, modalidad…).",
    )


def _validated(body: AptInput):
    report = validate_input(get_schema(), body.puntuaciones, body.observaciones, body.ficha)
    if not report.valido:
        raise HTTPException(422, detail=report.to_dict())
    return report


@router.get("/schema", summary="Esquema del modelo A.P.T.")
async def schema_view(completo: bool = Query(False)):
    s = get_schema()
    return s.raw if completo else s.resumen()


@router.get("/schema/factores/{factor_id}", summary="Un factor del esquema")
async def factor_view(factor_id: int):
    f = get_schema().factor(factor_id)
    if f is None:
        raise HTTPException(404, detail=f"Factor {factor_id} no existe (1-{len(get_schema().factores)}).")
    return {
        "id": f.id, "nombre": f.nombre, "descripcion": f.descripcion, "area": f.area,
        "dimension": f.dimension, "escala_tipo": f.escala_tipo, "opciones": list(f.opciones),
        "incluir_en_media": f.incluir_en_media, "revisar_en_piloto": f.revisar_en_piloto,
    }


@router.post("/validate", summary="Validar puntuaciones")
async def validate(body: AptInput):
    report = validate_input(get_schema(), body.puntuaciones, body.observaciones, body.ficha)
    return report.to_dict()


@router.post("/score", summary="Calcular medias por área y global")
async def score(body: AptInput):
    report = _validated(body)
    return {"validacion": report.to_dict(), "resultado": compute_scores(get_schema(), report.entradas)}


@router.post("/fill", summary="Descargar el Excel relleno", response_class=Response)
async def fill(body: AptInput):
    report = _validated(body)
    with tempfile.TemporaryDirectory() as tmp:
        try:
            out = fill_template(get_schema(), report, Path(tmp) / "apt_relleno.xlsx")
        except TemplateMismatchError as exc:
            raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc))
        data = out.read_bytes()
    return Response(
        content=data, media_type=XLSX_MIME,
        headers={"Content-Disposition": 'attachment; filename="APT_relleno.xlsx"'},
    )
