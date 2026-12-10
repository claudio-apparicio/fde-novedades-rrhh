"""Modelos de la API pública del agente (docs/contrato_pe4.md)."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..contrato import Aprobador, ErrorDeCampo


class PendienteAprobacion(BaseModel):
    herramienta: str                    # hoy solo "registrar_novedad"
    argumentos: dict                    # exactamente lo que se va a ejecutar (con usuario_id y thread_id)
    aprobador_requerido: Aprobador      # de src/reglas.aprobador_requerido()
    resumen: str                        # "Registrar 4 HS extras al 50 % al legajo 1091 el 05/12/2026"


class DecisionHumana(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    aprobar: bool
    aprobador_id: str                   # del directorio; tiene que tener el rol requerido
    motivo: Optional[str] = None        # obligatorio si aprobar es False

    @model_validator(mode="after")
    def motivo_del_rechazo(self) -> "DecisionHumana":
        if not self.aprobar and not self.motivo:
            raise ErrorDeCampo("motivo", "para rechazar hay que informar el motivo")
        return self


class PasoTraza(BaseModel):
    n: int
    nodo: str
    herramienta: Optional[str]
    argumentos: Optional[dict]
    resultado: str = Field(max_length=200)      # resumen
    tokens_entrada: int
    tokens_salida: int
    costo_usd: float
    ms: int
    fuente_tokens: Literal["usage", "estimado", "sin_modelo"]


class Turno(BaseModel):
    thread_id: str
    situacion: Literal["esperando_aprobacion", "terminada"]
    pendiente: Optional[PendienteAprobacion]
    respuesta: Optional[str]
    fin: Optional[Literal["resuelta", "rechazada", "limite_pasos", "error"]]
    requiere_humano: bool
    traza: list[PasoTraza]
    proveedor: str                              # xai | simulado | ...
