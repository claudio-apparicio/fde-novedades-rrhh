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

from ..contrato import (REQUIEREN_ADJUNTO, ErrorDeCampo, Sector, TipoNovedad, Unidad, validar_fechas,
                        validar_unidad_y_cantidad)

PATRON_LEGAJO = r"^\d{4}$"
FORMATO_FECHA = "fecha en formato AAAA-MM-DD"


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
    id: str                             # texto opaco: lo define el sistema que está detrás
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
    tiene_adjunto: bool = False
    origen: str
    clave_idempotencia: Optional[str] = None
    creada_en: datetime


class FiltrosNovedades(BaseModel):
    """
    Filtros de listar_novedades. Una lista vacía o un campo sin valor no filtran. El sistema los aplica todos en la
    consulta y recién después limita; el alcance por rol (sector o legajo) lo fuerza antes el servidor MCP.
    """
    model_config = ConfigDict(extra="forbid")

    legajo: Optional[str] = Field(default=None, pattern=PATRON_LEGAJO)
    sector: Optional[Sector] = None
    tipos: list[TipoNovedad] = Field(default_factory=list)
    estados: list[EstadoSistema] = Field(default_factory=list)
    desde: Optional[date] = Field(default=None, description=FORMATO_FECHA)
    hasta: Optional[date] = Field(default=None, description=FORMATO_FECHA)
    limite: int = Field(default=20, ge=1)


class NovedadNueva(BaseModel):
    """
    Lo que se pide registrar. usuario_id, aprobado_por y thread_id no son campos de este modelo (los pone el
    código): si vienen en los argumentos, la validación falla.

    La ventana retroactiva se mide contra context["fecha_referencia"] (date), que es obligatorio: nunca contra la
    fecha de la máquina.
    """
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    legajo: str = Field(pattern=PATRON_LEGAJO)
    tipo: TipoNovedad
    fecha_desde: date = Field(description=FORMATO_FECHA)
    fecha_hasta: Optional[date] = Field(default=None, description=FORMATO_FECHA)
    cantidad: Decimal = Field(gt=0)
    unidad: Unidad
    observacion: Optional[str] = Field(default=None, max_length=200)
    tiene_adjunto: bool = False

    @model_validator(mode="after")
    def validar_reglas(self, info: ValidationInfo) -> "NovedadNueva":
        referencia = (info.context or {}).get("fecha_referencia")
        if referencia is None:
            raise ErrorDeCampo("fecha_referencia", "falta context['fecha_referencia']: sin esa fecha no se puede "
                               "medir la ventana retroactiva")
        validar_fechas(self.fecha_desde, self.fecha_hasta, referencia)
        validar_unidad_y_cantidad(self.tipo, self.unidad, self.cantidad)
        if self.tipo in REQUIEREN_ADJUNTO and not self.tiene_adjunto:
            raise ErrorDeCampo("tiene_adjunto", f"{self.tipo.value} necesita un adjunto (certificado)")
        return self
