"""
Servidor MCP "liquidacion-rrhh" (PE4 · SDK oficial v2).

Expone tres herramientas tipadas (`consultar_empleado`, `consultar_novedades`, `registrar_novedad`)
sobre `SistemaLiquidacion`, aplicando en el servidor la matriz de permisos por rol/sector, las
reglas de aprobación de `src/reglas.py` y la validación de `NovedadNueva`.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Optional
from zoneinfo import ZoneInfo

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field, ValidationError

from ..contrato import Sector, TipoNovedad, Unidad
from ..motor import describir_errores
from ..rag.permisos import PermisoDenegado, Rol, Usuario, obtener_usuario
from ..reglas import aprobador_requerido, puede_aprobar
from ..sistema.modelo import (
    FORMATO_FECHA,
    PATRON_LEGAJO,
    EstadoSistema,
    FiltrosNovedades,
    NovedadNueva,
)
from ..sistema.repositorio import SistemaLiquidacion, SistemaSQLite
from ..sistema.semilla import resolver_ruta_db

ZONA_AR = ZoneInfo("America/Buenos_Aires")

DESCRIPCION_CONSULTAR_EMPLEADO = (
    "Devuelve los datos de un empleado por su legajo de 4 dígitos: sector, categoría, fecha de ingreso, "
    "antigüedad y saldo de días de vacaciones pendientes. Usala para verificar que un legajo existe y a qué "
    "sector pertenece antes de cargar una novedad, o para responder sobre su saldo de vacaciones. No modifica nada."
)

DESCRIPCION_CONSULTAR_NOVEDADES = (
    "Lista las novedades ya cargadas en el sistema de liquidación, con filtros opcionales: legajo; tipos "
    "(uno o varios de horas_extras_50, horas_extras_100, ausencia_justificada, ausencia_injustificada, "
    "licencia_enfermedad, licencia_particular, vacaciones, franco_compensatorio, adelanto; si preguntan por horas "
    "extras en general, pasá los dos tipos de horas extras, y si preguntan por todo, no filtres por tipo); estado o "
    "solo las pendientes de aprobación; y rango de fechas. Devuelve como máximo 20 y el total que cumple el filtro. "
    "Para el saldo de días de vacaciones de alguien, usá consultar_empleado. No modifica nada."
)

DESCRIPCION_REGISTRAR_NOVEDAD = (
    "Registra una novedad nueva en el sistema de liquidación de sueldos. ES UNA ESCRITURA: antes de ejecutarse, "
    "una persona de RRHH tiene que aprobarla (el agente pide la aprobación). Usala solo cuando el mensaje pide "
    "cargar una novedad y ya tenés legajo, tipo, fecha, cantidad y unidad; si falta alguno, pedilo en la respuesta "
    "en vez de inventarlo. Las licencias por enfermedad y las ausencias justificadas necesitan certificado "
    "(tiene_adjunto = true)."
)


class SalidaEmpleado(BaseModel):
    """Salida estructurada de `consultar_empleado`."""

    legajo: str
    sector: Sector
    categoria: str
    fecha_ingreso: date
    antiguedad_anios: int
    dias_vacaciones_pendientes: int


class ItemNovedad(BaseModel):
    """Resumen de una novedad devuelto dentro de `consultar_novedades`."""

    id: str
    legajo: str
    tipo: TipoNovedad
    fecha_desde: date
    fecha_hasta: Optional[date] = None
    cantidad: Decimal
    unidad: Unidad
    estado: EstadoSistema
    aprobada_por: Optional[str] = None


class SalidaNovedades(BaseModel):
    """Salida estructurada de `consultar_novedades`."""

    total: int
    novedades: list[ItemNovedad]


class SalidaRegistroNovedad(BaseModel):
    """Salida estructurada de `registrar_novedad`."""

    id: str
    estado: EstadoSistema
    aprobada_por: str
    creada_en: datetime


def _obtener_usuario_valido(usuario_id: str) -> Usuario:
    try:
        return obtener_usuario(usuario_id)
    except PermisoDenegado as exc:
        raise ToolError(f"permiso: {exc}") from None


def _calcular_antiguedad(fecha_ingreso: date, fecha_referencia: date) -> int:
    anios = fecha_referencia.year - fecha_ingreso.year - (
        (fecha_referencia.month, fecha_referencia.day) < (fecha_ingreso.month, fecha_ingreso.day)
    )
    return max(0, anios)


def _clave_idempotencia(
    thread_id: str,
    nueva: NovedadNueva,
    usuario_id: str,
    aprobado_por: str,
) -> str:
    carga = {
        "thread_id": thread_id,
        "usuario_id": usuario_id,
        "aprobado_por": aprobado_por,
        "legajo": nueva.legajo,
        "tipo": nueva.tipo.value,
        "fecha_desde": nueva.fecha_desde.isoformat(),
        "fecha_hasta": nueva.fecha_hasta.isoformat() if nueva.fecha_hasta else None,
        "cantidad": format(nueva.cantidad.normalize(), "f"),
        "unidad": nueva.unidad.value,
        "tiene_adjunto": nueva.tiene_adjunto,
        "observacion": nueva.observacion,
    }
    serializado = json.dumps(carga, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(serializado.encode("utf-8")).hexdigest()


def _formatear_errores_validacion(exc: ValidationError) -> str:
    errores = describir_errores(exc)
    return "; ".join(f"{e.campo}: {e.error}" for e in errores)


def crear_servidor(
    sistema: SistemaLiquidacion | None = None,
    fecha_referencia: date | None = None,
) -> MCPServer:
    """Crea y configura el servidor MCP v2 `liquidacion-rrhh` con las 3 herramientas del contrato."""
    repo: SistemaLiquidacion = sistema if sistema is not None else SistemaSQLite(resolver_ruta_db())
    servidor = MCPServer("liquidacion-rrhh")

    def _fecha_ref() -> date:
        return fecha_referencia if fecha_referencia is not None else datetime.now(ZONA_AR).date()

    @servidor.tool(
        description=DESCRIPCION_CONSULTAR_EMPLEADO,
        annotations=ToolAnnotations(read_only_hint=True),
    )
    def consultar_empleado(
        legajo: str = Field(description="Legajo del empleado de 4 dígitos (por ejemplo '1091')"),
        usuario_id: str = Field(description="Identificador del usuario del directorio que consulta"),
    ) -> SalidaEmpleado:
        usuario = _obtener_usuario_valido(usuario_id)
        if not re.fullmatch(PATRON_LEGAJO, legajo):
            raise ToolError("legajo: debe tener exactamente 4 dígitos")

        if usuario.rol == Rol.EMPLEADO:
            legajo_propio = usuario.id.removeprefix("EMP-")
            if legajo != legajo_propio:
                raise ToolError(
                    f"permiso: como empleado solo podés consultar tu propio legajo ({legajo_propio})"
                )

        empleado = repo.obtener_empleado(legajo)
        if empleado is None:
            raise ToolError(f"legajo: no existe el empleado {legajo}")

        if usuario.rol == Rol.SUPERVISOR and empleado.sector != usuario.sector:
            sector_usuario = usuario.sector.value if usuario.sector else "sin asignar"
            raise ToolError(
                f"permiso: el legajo {legajo} pertenece a {empleado.sector.value}, fuera de tu sector ({sector_usuario})"
            )

        return SalidaEmpleado(
            legajo=empleado.legajo,
            sector=empleado.sector,
            categoria=empleado.categoria,
            fecha_ingreso=empleado.fecha_ingreso,
            antiguedad_anios=_calcular_antiguedad(empleado.fecha_ingreso, _fecha_ref()),
            dias_vacaciones_pendientes=empleado.dias_vacaciones_pendientes,
        )

    @servidor.tool(
        description=DESCRIPCION_CONSULTAR_NOVEDADES,
        annotations=ToolAnnotations(read_only_hint=True),
    )
    def consultar_novedades(
        legajo: Optional[str] = Field(
            default=None, description="Legajo del empleado de 4 dígitos para filtrar"
        ),
        tipos: Optional[list[TipoNovedad]] = Field(
            default=None, description="Lista opcional de tipos de novedad a incluir"
        ),
        estado: Optional[EstadoSistema] = Field(
            default=None, description="Estado específico de la novedad"
        ),
        solo_pendientes: bool = Field(
            default=False,
            description="Si es true, filtra pendientes (pendiente_analista o pendiente_jefe)",
        ),
        desde: Optional[date] = Field(
            default=None, description=f"Inicio del rango ({FORMATO_FECHA})"
        ),
        hasta: Optional[date] = Field(
            default=None, description=f"Fin del rango ({FORMATO_FECHA})"
        ),
        usuario_id: str = Field(description="Identificador del usuario del directorio que consulta"),
    ) -> SalidaNovedades:
        usuario = _obtener_usuario_valido(usuario_id)
        if legajo is not None and not re.fullmatch(PATRON_LEGAJO, legajo):
            raise ToolError("legajo: debe tener exactamente 4 dígitos")
        if desde is not None and hasta is not None and hasta < desde:
            raise ToolError("fecha_hasta: no puede ser anterior a desde")

        if solo_pendientes:
            pendientes = [EstadoSistema.PENDIENTE_ANALISTA, EstadoSistema.PENDIENTE_JEFE]
            if estado is not None:
                if estado not in pendientes:
                    raise ToolError(
                        f"estado: no podés combinar solo_pendientes=true con estado '{estado.value}'"
                    )
                estados = [estado]
            else:
                estados = pendientes
        else:
            estados = [estado] if estado is not None else []

        # El alcance se fuerza en FiltrosNovedades para que SQLite filtre antes de limitar a 20
        legajo_filtro = legajo
        sector_filtro: Optional[Sector] = None
        if usuario.rol == Rol.EMPLEADO:
            legajo_propio = usuario.id.removeprefix("EMP-")
            if legajo is not None and legajo != legajo_propio:
                raise ToolError(
                    f"permiso: como empleado solo podés consultar tus propias novedades ({legajo_propio})"
                )
            legajo_filtro = legajo_propio
        elif usuario.rol == Rol.SUPERVISOR:
            if usuario.sector is None:
                raise ToolError("permiso: el supervisor no tiene sector asignado")
            sector_filtro = usuario.sector

        filtros = FiltrosNovedades(
            legajo=legajo_filtro,
            sector=sector_filtro,
            tipos=tipos or [],
            estados=estados,
            desde=desde,
            hasta=hasta,
            limite=20,
        )
        total, filas = repo.listar_novedades(filtros)
        return SalidaNovedades(
            total=total,
            novedades=[
                ItemNovedad(
                    id=n.id,
                    legajo=n.legajo,
                    tipo=n.tipo,
                    fecha_desde=n.fecha_desde,
                    fecha_hasta=n.fecha_hasta,
                    cantidad=n.cantidad,
                    unidad=n.unidad,
                    estado=n.estado,
                    aprobada_por=n.aprobada_por,
                )
                for n in filas
            ],
        )

    @servidor.tool(
        description=DESCRIPCION_REGISTRAR_NOVEDAD,
        annotations=ToolAnnotations(read_only_hint=False),
    )
    def registrar_novedad(
        legajo: str = Field(description="Legajo del empleado de 4 dígitos"),
        tipo: TipoNovedad = Field(description="Tipo de novedad a registrar"),
        fecha_desde: date = Field(description=f"Fecha de inicio o de la novedad ({FORMATO_FECHA})"),
        fecha_hasta: Optional[date] = Field(
            default=None, description=f"Fecha de fin si abarca varios días ({FORMATO_FECHA})"
        ),
        cantidad: Decimal = Field(description="Cantidad numérica acorde a la unidad"),
        unidad: Unidad = Field(description="Unidad de la cantidad: HS, dias o $"),
        tiene_adjunto: bool = Field(
            default=False, description="Indica si se presentó certificado o adjunto"
        ),
        observacion: Optional[str] = Field(
            default=None, description="Observación adicional opcional (hasta 200 caracteres)"
        ),
        usuario_id: str = Field(description="Identificador del usuario que solicita el registro"),
        aprobado_por: str = Field(description="Identificador de la persona de RRHH que aprueba"),
        thread_id: str = Field(description="Identificador del hilo para garantizar idempotencia"),
    ) -> SalidaRegistroNovedad:
        solicitante = _obtener_usuario_valido(usuario_id)
        if solicitante.rol == Rol.EMPLEADO:
            raise ToolError("permiso: un empleado no puede registrar novedades")

        aprobador = _obtener_usuario_valido(aprobado_por)
        if aprobado_por == usuario_id:
            raise ToolError("permiso: nadie puede aprobar su propio pedido")
        if not thread_id.strip():
            raise ToolError("thread_id: no puede estar vacío")

        try:
            nueva = NovedadNueva.model_validate(
                {
                    "legajo": legajo,
                    "tipo": tipo,
                    "fecha_desde": fecha_desde,
                    "fecha_hasta": fecha_hasta,
                    "cantidad": cantidad,
                    "unidad": unidad,
                    "tiene_adjunto": tiene_adjunto,
                    "observacion": observacion,
                },
                context={"fecha_referencia": _fecha_ref()},
            )
        except ValidationError as exc:
            raise ToolError(_formatear_errores_validacion(exc)) from None

        requerido = aprobador_requerido(nueva.tipo, nueva.cantidad)
        if not puede_aprobar(aprobador.rol.value, requerido):
            raise ToolError(
                f"permiso: {aprobado_por} ({aprobador.rol.value}) no puede aprobar esta novedad; "
                f"hace falta {requerido.value}"
            )

        empleado = repo.obtener_empleado(nueva.legajo)
        if empleado is None:
            raise ToolError(f"legajo: no existe el empleado {nueva.legajo}")

        if solicitante.rol == Rol.SUPERVISOR and empleado.sector != solicitante.sector:
            sector_usuario = solicitante.sector.value if solicitante.sector else "sin asignar"
            raise ToolError(
                f"permiso: el legajo {nueva.legajo} pertenece a {empleado.sector.value}, "
                f"fuera de tu sector ({sector_usuario})"
            )

        clave = _clave_idempotencia(thread_id, nueva, usuario_id, aprobado_por)
        try:
            registrada = repo.registrar_novedad(
                nueva,
                cargada_por=usuario_id,
                aprobada_por=aprobado_por,
                clave_idempotencia=clave,
            )
        except ValueError as exc:
            raise ToolError(str(exc)) from None

        return SalidaRegistroNovedad(
            id=registrada.id,
            estado=registrada.estado,
            aprobada_por=registrada.aprobada_por or aprobado_por,
            creada_en=registrada.creada_en,
        )

    return servidor
