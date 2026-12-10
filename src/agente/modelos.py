"""Modelos de la API pública del agente (docs/contrato_pe4.md)."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..contrato import Aprobador, ErrorDeCampo


class ErrorAgente(Exception):
    """Uso inválido de la API: hilo de otro usuario, aprobación pendiente o nada para reanudar."""


class PendienteAprobacion(BaseModel):
    herramienta: str                    # hoy solo "registrar_novedad"
    argumentos: dict                    # exactamente lo que se va a ejecutar (con usuario_id y thread_id;
    #                                     aprobado_por se suma al ejecutar)
    pedido_por: str                     # usuario_id de quien pidió la acción
    aprobador_requerido: Aprobador      # analista_rrhh | jefe_rrhh, de src/reglas.aprobador_requerido()
    resumen: str                        # "Registrar 4 HS extras al 50 % al legajo 1091 el 2026-12-05"


class DecisionHumana(BaseModel):
    """
    El aprobador tiene que poder aprobar (src/reglas.puede_aprobar) y no ser quien pidió la acción. Eso no se
    valida acá, porque depende de la pendiente: lo hace el nodo pedir_aprobacion.
    """
    model_config = ConfigDict(str_strip_whitespace=True)

    aprobar: bool
    aprobador_id: str                   # del directorio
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
    intentos: int       # 1 o 2 en decidir (tokens, costo y ms suman los dos); 0 en nodos sin modelo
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
    traza: list[PasoTraza]                      # solo el turno actual: traza[inicio_traza:], también al reanudar
    proveedor: str                             # xai | simulado | ...
