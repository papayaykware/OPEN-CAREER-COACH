"""
OPEN-CAREER-COACH · src/apt/scoring.py
Medias por área y global a partir de entradas ya validadas.

Dos cálculos, porque difieren:
  · media_area / global        → solo factores con incluir_en_media = True
                                  (excluye los 12 nominales del esquema)
  · media_area_excel / global_excel → todos los factores con puntuación numérica,
                                  igual que las fórmulas AVERAGE del Dashboard del Excel
Las puntuaciones N/A y los factores sin responder no cuentan en ninguna media.
La media global es la media de las medias de área (no de los factores).
Índice descriptivo, sin validación psicométrica.

Autor conceptual: Claude (Anthropic)
Director del proyecto: Javi Ciborro (@papayaykware)
Licencia del código: MIT
"""

from __future__ import annotations

from statistics import fmean
from typing import Optional

from .schema import AptSchema
from .validation import NormalizedEntry


def _r(x: Optional[float]) -> Optional[float]:
    return None if x is None else round(x, 2)


def compute_scores(schema: AptSchema, entradas: dict[int, NormalizedEntry]) -> dict:
    areas_out = []
    medias, medias_excel = [], []

    for a in schema.areas:
        factores = schema.factores_de_area(a["numero"])
        incluidos = [f for f in factores if f.incluir_en_media]
        pts_incl = [entradas[f.id].puntuacion for f in incluidos
                    if f.id in entradas and entradas[f.id].puntuacion is not None]
        pts_todos = [entradas[f.id].puntuacion for f in factores
                     if f.id in entradas and entradas[f.id].puntuacion is not None]
        na = sum(1 for f in factores if f.id in entradas and entradas[f.id].na)

        m = fmean(pts_incl) if pts_incl else None
        m_x = fmean(pts_todos) if pts_todos else None
        if m is not None:
            medias.append(m)
        if m_x is not None:
            medias_excel.append(m_x)

        areas_out.append({
            "numero": a["numero"], "nombre": a["nombre"],
            "media": _r(m), "media_excel": _r(m_x),
            "n_factores": len(factores),
            "n_incluidos_en_media": len(incluidos),
            "n_puntuados_en_media": len(pts_incl),
            "n_puntuados_total": len(pts_todos),
            "n_na": na,
            "cobertura": _r(len(pts_incl) / len(incluidos)) if incluidos else None,
            "categorias_nominales": {
                f.id: entradas[f.id].categoria for f in factores
                if f.id in entradas and entradas[f.id].categoria
            },
        })

    revisar = sorted(
        f.id for f in schema.factores.values()
        if f.revisar_en_piloto and f.id in entradas and entradas[f.id].puntuacion is not None
    )
    return {
        "areas": areas_out,
        "global": _r(fmean(medias)) if medias else None,
        "global_excel": _r(fmean(medias_excel)) if medias_excel else None,
        "areas_con_datos": len(medias),
        "factores_a_revisar_en_piloto": revisar,
        "aviso": schema.meta.get("aviso_metodologico"),
    }
