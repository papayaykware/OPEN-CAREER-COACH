"""
OPEN-CAREER-COACH · src/apt/validation.py
Validación y normalización de puntuaciones, observaciones y ficha de puesto
contra apt_schema.json.

Reglas de puntuación por factor:
  · vacío / None            → sin responder (no cuenta)
  · entero 1-5              → puntuación
  · texto = opción de escala → ordinal con mapa: se traduce a 1-5;
                               nominal: se guarda como categoría, sin puntuación;
                               ordinal sin mapa (4 opciones): error, pide 1-5
  · "N/A"                   → no aplica (no cuenta en medias). Se comprueba después
                               de las opciones: en el factor 130 «No aplica» es una
                               categoría de la escala, no un N/A

Autor conceptual: Claude (Anthropic)
Director del proyecto: Javi Ciborro (@papayaykware)
Licencia del código: MIT
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Optional

from .schema import AptSchema, Factor

NA_TOKENS = {"n/a", "na", "n.a.", "no aplica"}
MAX_TEXTO = 5000


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s.strip())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", s).casefold()


@dataclass
class NormalizedEntry:
    id: int
    puntuacion: Optional[int] = None      # 1-5 o None
    na: bool = False
    categoria: Optional[str] = None       # solo nominales
    observacion: Optional[str] = None
    origen: str = "numero"                # numero | opcion | na | categoria | observacion


@dataclass
class ValidationReport:
    errores: list[dict] = field(default_factory=list)
    avisos: list[dict] = field(default_factory=list)
    entradas: dict[int, NormalizedEntry] = field(default_factory=dict)
    ficha: dict[str, Any] = field(default_factory=dict)

    @property
    def valido(self) -> bool:
        return not self.errores

    def _err(self, campo: str, mensaje: str, id_: Optional[int] = None) -> None:
        self.errores.append({"campo": campo, "id": id_, "mensaje": mensaje})

    def _warn(self, campo: str, mensaje: str, id_: Optional[int] = None) -> None:
        self.avisos.append({"campo": campo, "id": id_, "mensaje": mensaje})

    def to_dict(self) -> dict:
        return {
            "valido": self.valido,
            "n_entradas": len(self.entradas),
            "errores": self.errores,
            "avisos": self.avisos,
        }


def _parse_id(raw: Any) -> Optional[int]:
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw
    if isinstance(raw, str) and raw.strip().isdigit():
        return int(raw.strip())
    return None


def _entry(report: ValidationReport, fid: int) -> NormalizedEntry:
    return report.entradas.setdefault(fid, NormalizedEntry(id=fid))


def _score_value(report: ValidationReport, f: Factor, value: Any) -> None:
    campo = "puntuaciones"
    if value is None or (isinstance(value, str) and not value.strip()):
        return  # sin responder

    # numérico
    num: Optional[float] = None
    if isinstance(value, bool):
        report._err(campo, "Valor booleano no válido; use 1-5, N/A o una opción de la escala.", f.id)
        return
    if isinstance(value, (int, float)):
        num = float(value)
    elif isinstance(value, str) and re.fullmatch(r"\d+(\.0+)?", value.strip()):
        num = float(value.strip())
    if num is not None:
        if not num.is_integer() or not 1 <= num <= 5:
            report._err(campo, f"Puntuación {value!r} fuera de rango: debe ser un entero entre 1 y 5.", f.id)
            return
        e = _entry(report, f.id)
        e.puntuacion, e.origen = int(num), "numero"
        if not f.incluir_en_media:
            report._warn(campo, "Factor nominal: la puntuación se registra pero no entra en las medias.", f.id)
        return

    # texto: opción de escala
    if isinstance(value, str):
        buscado = _norm(value)
        canon = next((o for o in f.opciones if _norm(o) == buscado), None)
        if canon is None and buscado in NA_TOKENS:
            e = _entry(report, f.id)
            e.na, e.origen = True, "na"
            return
        if canon is None:
            ejemplos = "; ".join(f.opciones[:5]) if f.opciones else "este factor no tiene opciones de escala"
            report._err(campo, f"Valor {value!r} no reconocido. Use 1-5, N/A u opción de la escala ({ejemplos}).", f.id)
            return
        if f.escala_tipo != "nominal" and not f.mapa_puntuacion:
            report._err(campo, f"La opción {canon!r} es válida pero esta escala no tiene mapa automático a 1-5: indique la puntuación numérica.", f.id)
            return
        e = _entry(report, f.id)
        if f.escala_tipo == "nominal":
            e.categoria, e.origen = canon, "categoria"
        else:
            e.puntuacion, e.origen = f.mapa_puntuacion[canon], "opcion"
        return

    report._err(campo, f"Tipo de valor no admitido ({type(value).__name__}).", f.id)


def validate_input(
    schema: AptSchema,
    puntuaciones: Optional[dict] = None,
    observaciones: Optional[dict] = None,
    ficha: Optional[dict] = None,
) -> ValidationReport:
    """Valida y normaliza. No lanza excepciones por datos de usuario: todo va al informe."""
    report = ValidationReport()

    for raw_id, value in (puntuaciones or {}).items():
        fid = _parse_id(raw_id)
        f = schema.factor(fid) if fid is not None else None
        if f is None:
            report._err("puntuaciones", f"Factor desconocido: {raw_id!r} (ids válidos: 1-{len(schema.factores)}).")
            continue
        _score_value(report, f, value)

    for raw_id, texto in (observaciones or {}).items():
        fid = _parse_id(raw_id)
        f = schema.factor(fid) if fid is not None else None
        if f is None:
            report._err("observaciones", f"Factor desconocido: {raw_id!r}.")
            continue
        if texto is None or (isinstance(texto, str) and not texto.strip()):
            continue
        if not isinstance(texto, str):
            report._err("observaciones", "La observación debe ser texto.", fid)
            continue
        if len(texto) > MAX_TEXTO:
            report._err("observaciones", f"Observación demasiado larga (máx. {MAX_TEXTO} caracteres).", fid)
            continue
        e = _entry(report, fid)
        e.observacion = texto.strip()
        if e.origen == "numero" and e.puntuacion is None and not e.na and e.categoria is None:
            e.origen = "observacion"

    campos = {c["clave"]: c for c in schema.ficha}
    for clave, valor in (ficha or {}).items():
        c = campos.get(clave)
        if c is None:
            report._err("ficha", f"Campo de ficha desconocido: {clave!r}.")
            continue
        if valor is None or (isinstance(valor, str) and not valor.strip()):
            continue
        tipo = c["tipo"]
        if tipo == "fijo":
            report._err("ficha", f"El campo {clave!r} es fijo (versión del modelo) y no se puede modificar.")
        elif tipo == "enum":
            canon = next((o for o in c["opciones"] if isinstance(valor, str) and _norm(o) == _norm(valor)), None)
            if canon is None:
                report._err("ficha", f"{clave}: use una de {c['opciones']}.")
            else:
                report.ficha[clave] = canon
        elif tipo == "fecha":
            try:
                d = valor if isinstance(valor, date) else date.fromisoformat(str(valor).strip())
                report.ficha[clave] = d
            except ValueError:
                report._err("ficha", f"{clave}: fecha no válida; use el formato AAAA-MM-DD.")
        else:  # texto, texto_largo
            if not isinstance(valor, str):
                report._err("ficha", f"{clave}: debe ser texto.")
            elif len(valor) > MAX_TEXTO:
                report._err("ficha", f"{clave}: demasiado largo (máx. {MAX_TEXTO} caracteres).")
            else:
                report.ficha[clave] = valor.strip()

    return report
