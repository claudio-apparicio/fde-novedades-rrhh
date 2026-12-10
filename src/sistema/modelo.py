"""
Modelos del sistema de liquidación (PE4). En la PE4 los respalda un SQLite ficticio y en la PE5 un legacy:
el contrato del servidor MCP no cambia.

Las reglas de una novedad nueva son las mismas de la Salida del motor: se reusan de src/contrato.py.
Los permisos no van acá: van en el servidor MCP.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, model_validator

from ..contrato import Sector, TipoNovedad, Unidad, validar_fechas, validar_unidad_y_cantidad

PATRON_LEGAJO = r"^\d{4}$"


class EstadoSistema(str, Enum):
    PENDIENTE_ANALISTA = "pendiente_analista"
    PENDIENTE_JEFE = "pendiente_jefe"
    CARGADA = "cargada"
    RECHAZADA = "rechazada"


class Empleado(BaseModel):
    legajo: str = Field(pattern=PATRON_LEGAJO)
    sector: Sector
    categoria: str                      # categoría laboral (no es la Categoria de un mensaje)
    fecha_ingreso: date
    dias_vacaciones_pendientes: int = Field(ge=0)


class NovedadRegistrada(BaseModel):
    """Una fila de la tabla novedades. No revalida rangos: es historia ya cargada."""
    id: str                             # NOV-2026-NNNN
    legajo: str = Field(pattern=PATRON_LEGAJO)
    tipo: TipoNovedad
    fecha_desde: date
    fecha_hasta: Optional[date] = None
    cantidad: Decimal
    unidad: Unidad
    estado: EstadoSistema
    cargada_por: str
    aprobada_por: Optional[str] = None
    observacion: Optional[str] = None
    origen: str
    thread_id: Optional[str] = None
    clave_idempotencia: Optional[str] = None
    creada_en: datetime


class NovedadNueva(BaseModel):
    """
    Lo que se pide registrar. usuario_id, aprobado_por y thread_id no son campos de este modelo (los pone el
    código): si vienen en los argumentos, la validación falla.

    La ventana retroactiva se mide contra context["recibida_en"], como en Salida; sin contexto, contra hoy.
    """
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    legajo: str = Field(pattern=PATRON_LEGAJO)
    tipo: TipoNovedad
    fecha_desde: date
    fecha_hasta: Optional[date] = None
    cantidad: Decimal = Field(gt=0)
    unidad: Unidad
    observacion: Optional[str] = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def validar_reglas(self, info: ValidationInfo) -> "NovedadNueva":
        recibida = (info.context or {}).get("recibida_en") or datetime.now()
        validar_fechas(self.fecha_desde, self.fecha_hasta, recibida)
        validar_unidad_y_cantidad(self.tipo, self.unidad, self.cantidad)
        return self
