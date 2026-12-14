"""
OPEN-CAREER-COACH · src/apt/schema.py
Carga y consulta del esquema apt_schema.json (generado desde el Excel v2.0).

Autor conceptual: Claude (Anthropic)
Director del proyecto: Javi Ciborro (@papayaykware)
Licencia del código: MIT
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

SCHEMA_FILENAME = "apt_schema.json"
TEMPLATE_FILENAME = "Modelo_APT_Martin_Gonzalez_v2.0.xlsx"


def default_data_dir() -> Path:
    """Directorio de datos APT: APT_DATA_DIR si existe, si no data/apt/ del repo."""
    env = os.environ.get("APT_DATA_DIR")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[2] / "data" / "apt"


@dataclass(frozen=True)
class Factor:
    id: int
    nombre: str
    descripcion: str
    dimension: Optional[str]
    area: int
    escala_tipo: str                     # ordinal | nominal | descriptivo
    opciones: tuple[str, ...]
    mapa_puntuacion: Optional[dict[str, int]]
    incluir_en_media: bool
    revisar_en_piloto: bool
    hoja: str
    celda_puntuacion: str
    celda_observaciones: str


@dataclass
class AptSchema:
    meta: dict
    puntuacion: dict
    ficha: list[dict]
    areas: list[dict]                    # áreas sin la lista de factores
    factores: dict[int, Factor] = field(default_factory=dict)
    raw: dict = field(default_factory=dict)

    def factor(self, fid: int) -> Optional[Factor]:
        return self.factores.get(fid)

    def factores_de_area(self, numero: int) -> list[Factor]:
        return [f for f in self.factores.values() if f.area == numero]

    def resumen(self) -> dict:
        """Vista compacta: metadatos y, por área, nombre y rango de ids."""
        return {
            "meta": self.meta,
            "puntuacion": self.puntuacion,
            "areas": [
                {
                    "numero": a["numero"], "nombre": a["nombre"], "ambito": a["ambito"],
                    "n_factores": a["n_factores"],
                    "ids": [f.id for f in self.factores_de_area(a["numero"])],
                }
                for a in self.areas
            ],
        }


def load_schema(path: Optional[Path | str] = None) -> AptSchema:
    """Carga el esquema y comprueba su coherencia interna."""
    p = Path(path) if path else default_data_dir() / SCHEMA_FILENAME
    with open(p, encoding="utf-8") as fh:
        raw = json.load(fh)

    factores: dict[int, Factor] = {}
    areas_planas: list[dict] = []
    for area in raw["fases"]["III"]["areas"]:
        areas_planas.append({k: v for k, v in area.items() if k != "factores"})
        for f in area["factores"]:
            fid = f["id"]
            if fid in factores:
                raise ValueError(f"Esquema inválido: id de factor duplicado ({fid})")
            esc = f["escala"]
            factores[fid] = Factor(
                id=fid, nombre=f["nombre"], descripcion=f["descripcion"],
                dimension=f.get("dimension"), area=area["numero"],
                escala_tipo=esc["tipo"], opciones=tuple(esc["opciones"]),
                mapa_puntuacion=esc.get("mapa_puntuacion_sugerido"),
                incluir_en_media=f["incluir_en_media"],
                revisar_en_piloto=f["revisar_en_piloto"],
                hoja=f["excel"]["hoja"],
                celda_puntuacion=f["excel"]["celda_puntuacion"],
                celda_observaciones=f["excel"]["celda_observaciones"],
            )

    esperado = raw["meta"]["recuentos"]["factores"]
    if len(factores) != esperado:
        raise ValueError(f"Esquema inválido: {len(factores)} factores, se esperaban {esperado}")

    return AptSchema(
        meta=raw["meta"], puntuacion=raw["puntuacion"],
        ficha=raw["ficha_puesto"]["campos"], areas=areas_planas,
        factores=factores, raw=raw,
    )
