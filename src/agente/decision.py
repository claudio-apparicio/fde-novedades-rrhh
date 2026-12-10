"""
Decisión del modelo en el nodo `decidir` (docs/contrato_pe4.md, "Decisión del modelo").

El modelo elige UNA acción por paso y la devuelve como JSON. El código la valida con contexto:
  - herramientas: las que existen en este momento (listar() del cliente + buscar_documentos);
  - fragmentos: ids devueltos por buscar_documentos en el hilo (también en turnos anteriores);
  - fecha_referencia: hoy, para la ventana retroactiva de registrar_novedad.
Si no valida, se reintenta una sola vez con los errores por campo (como el Motor de la PE2); si falla otra vez, el
nodo termina con fin = "error". Tokens, costo y ms suman los dos intentos.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError, ValidationInfo, model_validator

from ..contrato import CampoFallido, ErrorDeCampo
from ..motor import PLANTILLA_CORRECCION, describir_errores, extraer_json
from ..precios import calcular_costo
from ..proveedores import ErrorProveedor, Proveedor
from .herramientas import MODELOS_ARGUMENTOS, PARAMETROS_CONTEXTO

NombreHerramienta = Literal["buscar_documentos", "consultar_empleado", "consultar_novedades", "registrar_novedad"]


class Decision(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    accion: Literal["usar_herramienta", "responder"]
    herramienta: Optional[NombreHerramienta] = None
    argumentos: dict = Field(default_factory=dict)      # sin usuario_id, aprobado_por ni thread_id
    razon: str = Field(min_length=5, max_length=300)
    respuesta: Optional[str] = Field(default=None, max_length=1200)   # solo con accion == "responder"
    citas: list[str] = Field(default_factory=list)      # ids de fragmentos devueltos por buscar_documentos

    @model_validator(mode="after")
    def validar_con_contexto(self, info: ValidationInfo) -> "Decision":
        contexto = info.context or {}
        prohibidos = [p for p in PARAMETROS_CONTEXTO if p in self.argumentos]
        if prohibidos:
            raise ErrorDeCampo("argumentos", f"no pongas {', '.join(prohibidos)}: esos datos los pone el código")

        if self.accion == "responder":
            if not self.respuesta:
                raise ErrorDeCampo("respuesta", "con accion 'responder' hace falta la respuesta")
            if self.herramienta or self.argumentos:
                raise ErrorDeCampo("herramienta", "con accion 'responder' no van herramienta ni argumentos")
            if "fragmentos" in contexto:
                validos = set(contexto["fragmentos"])
                inventadas = [c for c in self.citas if c not in validos]
                if inventadas:
                    raise ErrorDeCampo("citas", f"cita fragmentos que no devolvió buscar_documentos: {inventadas}; "
                                       f"válidos: {sorted(validos) or 'ninguno'}")
            return self

        if not self.herramienta:
            raise ErrorDeCampo("herramienta", "con accion 'usar_herramienta' hace falta la herramienta")
        if self.respuesta or self.citas:
            raise ErrorDeCampo("respuesta", "respuesta y citas van solo con accion 'responder'")
        if "herramientas" in contexto and self.herramienta not in contexto["herramientas"]:
            raise ErrorDeCampo("herramienta", f"'{self.herramienta}' no está disponible; opciones: "
                               f"{sorted(contexto['herramientas'])}")
        if "fecha_referencia" in contexto:
            try:
                args = MODELOS_ARGUMENTOS[self.herramienta].model_validate(
                    self.argumentos, context={"fecha_referencia": contexto["fecha_referencia"]})
            except ValidationError as exc:
                detalle = "; ".join(f"{c.campo}: {c.error}" for c in describir_errores(exc))
                raise ErrorDeCampo("argumentos", f"argumentos inválidos para {self.herramienta}: {detalle}") from None
            # Normalizados: lo que se muestra al aprobador es exactamente lo que se ejecuta
            self.argumentos = args.model_dump(mode="json", exclude_none=True)
        return self


@dataclass
class ResultadoDecision:
    decision: Optional[Decision]
    intentos: int = 0
    tokens_entrada: int = 0
    tokens_salida: int = 0              # incluye los de razonamiento (los informa el proveedor)
    tokens_razonamiento: int = 0
    costo_usd: float = 0.0
    ms: int = 0
    errores: list[CampoFallido] = field(default_factory=list)
    error: Optional[str] = None         # motivo si no hubo decisión válida
    respuesta_cruda: Optional[str] = None


def validar_decision(texto: str, contexto: dict) -> Decision:
    return Decision.model_validate(extraer_json(texto), context=contexto)


def decidir(proveedor: Proveedor, sistema: str, mensajes: list[dict], contexto: dict) -> ResultadoDecision:
    """Llama al modelo, valida y, si hace falta, reintenta una vez con los errores por campo."""
    r = ResultadoDecision(decision=None)
    mensajes = list(mensajes)
    for intento in (1, 2):
        r.intentos = intento
        t0 = time.perf_counter()
        try:
            respuesta = proveedor.generar(sistema, mensajes)
        except ErrorProveedor as e:
            r.ms += round((time.perf_counter() - t0) * 1000)
            r.error = f"error del proveedor ({e.tipo.value}): {e.mensaje}"
            return r
        r.ms += round((time.perf_counter() - t0) * 1000)
        r.tokens_entrada += respuesta.tokens_entrada
        r.tokens_salida += respuesta.tokens_salida
        r.tokens_razonamiento += respuesta.tokens_razonamiento
        r.costo_usd = calcular_costo(proveedor.modelo, r.tokens_entrada, r.tokens_salida)
        r.respuesta_cruda = respuesta.texto
        try:
            r.decision = validar_decision(respuesta.texto, contexto)
            r.errores = []
            return r
        except (ValidationError, ValueError) as exc:
            r.errores = describir_errores(exc)
        if intento == 1:
            errores = "\n".join(f"- {c.campo}: {c.error}" for c in r.errores)
            mensajes += [{"role": "assistant", "content": respuesta.texto},
                         {"role": "user", "content": PLANTILLA_CORRECCION.substitute(errores=errores)}]
    r.error = ("la decisión del modelo no cumple el contrato después de 1 reintento ("
               + "; ".join(f"{c.campo}: {c.error}" for c in r.errores) + ")")
    return r
