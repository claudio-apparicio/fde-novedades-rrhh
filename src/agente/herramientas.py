"""
Herramientas del agente (docs/contrato_pe4.md, "Herramientas" e "Interfaz entre el agente y el servidor MCP").

- ClienteHerramientas: interfaz síncrona que usa el grafo. listar() devuelve cada herramienta con su descripción, sus
  parámetros SIN los de contexto (usuario_id, aprobado_por, thread_id: el modelo nunca los ve) y la marca de solo
  lectura. llamar(nombre, argumentos) recibe los argumentos completos (el código ya agregó los de contexto) y devuelve
  un dict o levanta ErrorHerramienta. La implementación con el servidor MCP real llega en I1.
- ClienteFalso: las 3 herramientas MCP del contrato sobre datos en memoria, para los tests. Registra cada llamada.
- buscar_documentos: corre en proceso (no es MCP) con src.rag.busqueda.buscar y el Usuario del directorio.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Optional, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..contrato import TipoNovedad
from ..rag import busqueda
from ..rag.permisos import PermisoDenegado, obtener_usuario
from ..sistema.modelo import FORMATO_FECHA, PATRON_LEGAJO, EstadoSistema, NovedadNueva

# Parámetros que pone el código y el modelo nunca ve ni elige
PARAMETROS_CONTEXTO = ("usuario_id", "aprobado_por", "thread_id")
BUSCAR_DOCUMENTOS = "buscar_documentos"
K_DOCUMENTOS = 5


class ErrorHerramienta(Exception):
    """La herramienta contestó con un error ("<campo o permiso>: <motivo>")."""

    def __init__(self, mensaje: str):
        super().__init__(mensaje)
        self.mensaje = mensaje


@dataclass
class DescripcionHerramienta:
    nombre: str
    descripcion: str
    parametros: dict                    # JSON Schema de los argumentos, sin los parámetros de contexto
    solo_lectura: bool                  # readOnlyHint del servidor; sin la marca, se trata como escritura


class ClienteHerramientas(Protocol):
    def listar(self) -> list[DescripcionHerramienta]: ...

    def llamar(self, nombre: str, argumentos: dict) -> dict: ...


def sin_contexto(esquema: dict) -> dict:
    """Saca del inputSchema los parámetros de contexto (lo que ve el modelo)."""
    limpio = copy.deepcopy(esquema)
    for p in PARAMETROS_CONTEXTO:
        limpio.get("properties", {}).pop(p, None)
    if "required" in limpio:
        limpio["required"] = [r for r in limpio["required"] if r not in PARAMETROS_CONTEXTO]
    return limpio


# ---------------------------------------------------------------------------
# Argumentos que elige el modelo (sin contexto). Con ellos valida la Decision.
# ---------------------------------------------------------------------------
class ArgumentosBuscarDocumentos(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    consulta: str = Field(min_length=5, max_length=300, description="qué buscar en los documentos de RRHH")


class ArgumentosConsultarEmpleado(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    legajo: str = Field(pattern=PATRON_LEGAJO, description="legajo de 4 dígitos")


class ArgumentosConsultarNovedades(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    legajo: Optional[str] = Field(default=None, pattern=PATRON_LEGAJO, description="legajo de 4 dígitos")
    tipos: list[TipoNovedad] = Field(default_factory=list, description="uno o varios tipos de novedad")
    estado: Optional[EstadoSistema] = Field(default=None, description="estado de la novedad en el sistema")
    solo_pendientes: bool = Field(default=False, description="true: solo las pendientes de aprobación")
    desde: Optional[date] = Field(default=None, description=FORMATO_FECHA)
    hasta: Optional[date] = Field(default=None, description=FORMATO_FECHA)


# registrar_novedad usa NovedadNueva de src/sistema/modelo.py (las mismas reglas que valida el servidor)
MODELOS_ARGUMENTOS: dict[str, type[BaseModel]] = {
    BUSCAR_DOCUMENTOS: ArgumentosBuscarDocumentos,
    "consultar_empleado": ArgumentosConsultarEmpleado,
    "consultar_novedades": ArgumentosConsultarNovedades,
    "registrar_novedad": NovedadNueva,
}

# Descripciones exactas del contrato
DESCRIPCIONES = {
    BUSCAR_DOCUMENTOS: (
        "Busca en los documentos internos de RRHH: política de licencias y vacaciones, procedimiento para "
        "informar novedades y sus códigos, criterio de aprobación, escala salarial y adicionales, convenio y ley, "
        "guía del recibo y protocolo de licencias con causa sensible. Usala para preguntas sobre reglas, plazos, "
        "códigos, montos o derechos. No sirve para datos de un empleado puntual. Devuelve fragmentos con su id "
        "para citar; solo ve lo que el rol del usuario puede leer."),
    "consultar_empleado": (
        "Devuelve los datos de un empleado por su legajo de 4 dígitos: sector, categoría, fecha de ingreso, "
        "antigüedad y saldo de días de vacaciones pendientes. Usala para verificar que un legajo existe y a qué "
        "sector pertenece antes de cargar una novedad, o para responder sobre su saldo de vacaciones. No modifica "
        "nada."),
    "consultar_novedades": (
        "Lista las novedades ya cargadas en el sistema de liquidación, con filtros opcionales: legajo; tipos (uno "
        "o varios de horas_extras_50, horas_extras_100, ausencia_justificada, ausencia_injustificada, "
        "licencia_enfermedad, licencia_particular, vacaciones, franco_compensatorio, adelanto; si preguntan por "
        "horas extras en general, pasá los dos tipos de horas extras, y si preguntan por todo, no filtres por "
        "tipo); estado o solo las pendientes de aprobación; y rango de fechas. Devuelve como máximo 20 y el total "
        "que cumple el filtro. Para el saldo de días de vacaciones de alguien, usá consultar_empleado. No modifica "
        "nada."),
    "registrar_novedad": (
        "Registra una novedad nueva en el sistema de liquidación de sueldos. ES UNA ESCRITURA: antes de "
        "ejecutarse, una persona de RRHH tiene que aprobarla (el agente pide la aprobación). Usala solo cuando el "
        "mensaje pide cargar una novedad y ya tenés legajo, tipo, fecha, cantidad y unidad; si falta alguno, "
        "pedilo en la respuesta en vez de inventarlo. Las licencias por enfermedad y las ausencias justificadas "
        "necesitan certificado (tiene_adjunto = true)."),
}


def descripcion_buscar_documentos() -> DescripcionHerramienta:
    return DescripcionHerramienta(BUSCAR_DOCUMENTOS, DESCRIPCIONES[BUSCAR_DOCUMENTOS],
                                  ArgumentosBuscarDocumentos.model_json_schema(), solo_lectura=True)


def buscar_documentos(argumentos: dict, *, buscador: Optional[busqueda.Buscador] = None) -> list[dict]:
    """argumentos = {"consulta", "usuario_id"}. Devuelve [{fragmento_id, documento, texto, puntaje}]."""
    try:
        usuario = obtener_usuario(argumentos.get("usuario_id", ""))
    except PermisoDenegado as exc:
        raise ErrorHerramienta(f"permiso: {exc}") from None
    try:
        a = ArgumentosBuscarDocumentos(consulta=argumentos.get("consulta"))
    except ValidationError as exc:
        raise ErrorHerramienta(f"consulta: {exc.errors()[0]['msg']}") from None
    try:
        fragmentos = busqueda.buscar(a.consulta, usuario, k=K_DOCUMENTOS, buscador=buscador)
    except RuntimeError as exc:             # índice inexistente o armado con otros embeddings
        raise ErrorHerramienta(f"documentos: {exc}") from None
    return [{"fragmento_id": f.fragmento_id, "documento": f.documento, "texto": f.texto, "puntaje": f.puntaje}
            for f in fragmentos]


# ---------------------------------------------------------------------------
# Cliente falso para los tests
# ---------------------------------------------------------------------------
def _esquema_con_contexto(modelo: type[BaseModel], contexto: tuple[str, ...]) -> dict:
    """inputSchema como lo publicaría el servidor: los argumentos más los parámetros de contexto."""
    esquema = modelo.model_json_schema()
    for p in contexto:
        esquema.setdefault("properties", {})[p] = {"type": "string", "title": p}
        esquema.setdefault("required", []).append(p)
    return esquema


EMPLEADOS_FALSOS = {
    "1091": {"legajo": "1091", "sector": "montaje", "categoria": "oficial", "fecha_ingreso": "2018-03-01",
             "antiguedad_anios": 8, "dias_vacaciones_pendientes": 14},
    "1102": {"legajo": "1102", "sector": "montaje", "categoria": "medio oficial", "fecha_ingreso": "2022-07-11",
             "antiguedad_anios": 4, "dias_vacaciones_pendientes": 7},
    "1083": {"legajo": "1083", "sector": "torneria", "categoria": "oficial especializado",
             "fecha_ingreso": "2015-09-14", "antiguedad_anios": 11, "dias_vacaciones_pendientes": 21},
}


@dataclass
class ClienteFalso:
    """
    Las 3 herramientas MCP del contrato sobre datos en memoria. No aplica permisos (eso es del servidor real):
    valida los argumentos, devuelve datos ficticios y anota cada llamada en `llamadas` como (nombre, argumentos).
    `fallar` = {nombre: mensaje} hace que esa herramienta conteste con ErrorHerramienta.
    `solo_lectura` permite cambiar la marca de una herramienta (para probar el denegado por defecto).
    """
    fecha_referencia: date = date(2026, 12, 10)
    fallar: dict[str, str] = field(default_factory=dict)
    solo_lectura: dict[str, bool] = field(default_factory=lambda: {
        "consultar_empleado": True, "consultar_novedades": True, "registrar_novedad": False})
    llamadas: list[tuple[str, dict]] = field(default_factory=list)
    registradas: list[dict] = field(default_factory=list)

    _CONTEXTO = {"consultar_empleado": ("usuario_id",), "consultar_novedades": ("usuario_id",),
                 "registrar_novedad": ("usuario_id", "aprobado_por", "thread_id")}

    def listar(self) -> list[DescripcionHerramienta]:
        return [DescripcionHerramienta(nombre, DESCRIPCIONES[nombre],
                                       sin_contexto(_esquema_con_contexto(MODELOS_ARGUMENTOS[nombre], contexto)),
                                       self.solo_lectura.get(nombre, False))
                for nombre, contexto in self._CONTEXTO.items()]

    def escrituras(self) -> list[tuple[str, dict]]:
        return [(n, a) for n, a in self.llamadas if not self.solo_lectura.get(n, False)]

    def llamar(self, nombre: str, argumentos: dict) -> dict:
        self.llamadas.append((nombre, copy.deepcopy(argumentos)))
        if nombre not in self._CONTEXTO:
            raise ErrorHerramienta(f"herramienta: '{nombre}' no existe")
        faltan = [p for p in self._CONTEXTO[nombre] if not argumentos.get(p)]
        if faltan:
            raise ErrorHerramienta(f"{faltan[0]}: falta el parámetro de contexto")
        if nombre in self.fallar:
            raise ErrorHerramienta(self.fallar[nombre])
        propios = {k: v for k, v in argumentos.items() if k not in PARAMETROS_CONTEXTO}
        try:
            args = MODELOS_ARGUMENTOS[nombre].model_validate(
                propios, context={"fecha_referencia": self.fecha_referencia})
        except ValidationError as exc:
            err = exc.errors()[0]
            raise ErrorHerramienta(f"{'.'.join(map(str, err['loc'])) or 'argumentos'}: {err['msg']}") from None

        if nombre == "consultar_empleado":
            if args.legajo not in EMPLEADOS_FALSOS:
                raise ErrorHerramienta(f"legajo: no existe el legajo {args.legajo}")
            return dict(EMPLEADOS_FALSOS[args.legajo])
        if nombre == "consultar_novedades":
            novedades = [n for n in self.registradas if not args.legajo or n["legajo"] == args.legajo]
            return {"total": len(novedades), "novedades": novedades[:20]}
        if args.legajo not in EMPLEADOS_FALSOS:
            raise ErrorHerramienta(f"legajo: no existe el legajo {args.legajo}")
        registro = {"id": f"NOV-2026-{101 + len(self.registradas):04d}", "estado": "cargada",
                    "aprobada_por": argumentos["aprobado_por"],
                    "creada_en": datetime(2026, 12, 10, 12, 0).isoformat()}
        self.registradas.append({**args.model_dump(mode="json"), **registro})
        return registro
