"""
OPEN-CAREER-COACH · src/apt
Módulo A.P.T. (Análisis de Puestos de Trabajo) — carga de esquema, validación,
cálculo de medias y volcado a la plantilla de Excel.

Autor conceptual: Claude (Anthropic)
Director del proyecto: Javi Ciborro (@papayaykware)
Licencia del código: MIT. Los datos de data/apt/ se rigen por CC BY-NC 4.0.
"""

from .schema import AptSchema, Factor, load_schema, default_data_dir
from .validation import validate_input, ValidationReport, NormalizedEntry
from .scoring import compute_scores
from .excel_io import fill_template

__all__ = [
    "AptSchema", "Factor", "load_schema", "default_data_dir",
    "validate_input", "ValidationReport", "NormalizedEntry",
    "compute_scores", "fill_template",
]
