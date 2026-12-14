"""
OPEN-CAREER-COACH · src/apt/excel_io.py
Volcado de puntuaciones, observaciones y ficha a la plantilla Excel v2.0.

Escribe en las celdas indicadas por apt_schema.json (hoja + celda), no en posiciones
fijas del código. Parte siempre de la plantilla original sin tocar. Se conservan las
fórmulas del Dashboard (recalculan al abrir) y la validación de datos de las hojas.

Autor conceptual: Claude (Anthropic)
Director del proyecto: Javi Ciborro (@papayaykware)
Licencia del código: MIT
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import openpyxl

from .schema import AptSchema, TEMPLATE_FILENAME, default_data_dir
from .validation import ValidationReport


class TemplateMismatchError(RuntimeError):
    """La plantilla no coincide con el esquema (hoja o celda inexistente/ocupada)."""


def _check_template(wb: openpyxl.Workbook, schema: AptSchema) -> None:
    faltan = sorted({f.hoja for f in schema.factores.values() if f.hoja not in wb.sheetnames})
    if faltan:
        raise TemplateMismatchError(f"Hojas del esquema ausentes en la plantilla: {faltan}")
    ocupadas = [
        f"{f.hoja}!{f.celda_puntuacion}" for f in schema.factores.values()
        if wb[f.hoja][f.celda_puntuacion].value is not None
    ]
    if ocupadas:
        raise TemplateMismatchError(
            f"La plantilla ya trae valores en celdas de puntuación ({len(ocupadas)}), p. ej. {ocupadas[:3]}. "
            "Use la plantilla en blanco."
        )


def fill_template(
    schema: AptSchema,
    report: ValidationReport,
    out_path: Path | str,
    template_path: Optional[Path | str] = None,
) -> Path:
    """Escribe el informe validado en una copia de la plantilla. Exige informe válido."""
    if not report.valido:
        raise ValueError("No se puede volcar un informe con errores de validación.")

    tpl = Path(template_path) if template_path else default_data_dir() / TEMPLATE_FILENAME
    wb = openpyxl.load_workbook(tpl)
    _check_template(wb, schema)

    for fid, e in report.entradas.items():
        f = schema.factores[fid]
        ws = wb[f.hoja]
        if e.na:
            ws[f.celda_puntuacion] = "N/A"
        elif e.puntuacion is not None:
            ws[f.celda_puntuacion] = e.puntuacion
        partes = []
        if e.categoria:
            partes.append(f"Categoría: {e.categoria}")
        if e.observacion:
            partes.append(e.observacion)
        if partes:
            ws[f.celda_observaciones] = " · ".join(partes)

    ficha_ws = wb[schema.raw["ficha_puesto"]["hoja"]]
    campos = {c["clave"]: c for c in schema.ficha}
    for clave, valor in report.ficha.items():
        ficha_ws[campos[clave]["celda"]] = valor

    wb.calculation.fullCalcOnLoad = True   # Excel recalcula el Dashboard al abrir
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    return out
