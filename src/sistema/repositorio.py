"""
Repositorio del sistema de liquidación de sueldos simulado (PE4).

Define el protocolo `SistemaLiquidacion` (la interfaz estable que en la PE5 respaldará un sistema legacy)
y la implementación `SistemaSQLite` sobre SQLite. El sistema no decide permisos ni conoce nada de LangGraph:
aplica en SQL los filtros que recibe y garantiza idempotencia por `clave_idempotencia`.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Iterator, Protocol, runtime_checkable
from zoneinfo import ZoneInfo

from .modelo import Empleado, EstadoSistema, FiltrosNovedades, NovedadNueva, NovedadRegistrada

ZONA_AR = ZoneInfo("America/Buenos_Aires")

_ESQUEMA_SQL = """
CREATE TABLE IF NOT EXISTS empleados (
    legajo TEXT PRIMARY KEY,
    sector TEXT NOT NULL,
    categoria TEXT NOT NULL,
    fecha_ingreso TEXT NOT NULL,
    dias_vacaciones_pendientes INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS novedades (
    id TEXT PRIMARY KEY,
    legajo TEXT NOT NULL REFERENCES empleados(legajo),
    tipo TEXT NOT NULL,
    fecha_desde TEXT NOT NULL,
    fecha_hasta TEXT,
    cantidad TEXT NOT NULL,
    unidad TEXT NOT NULL,
    tiene_adjunto INTEGER NOT NULL DEFAULT 0,
    estado TEXT NOT NULL,
    cargada_por TEXT NOT NULL,
    aprobada_por TEXT,
    observacion TEXT,
    origen TEXT NOT NULL,
    clave_idempotencia TEXT UNIQUE,
    creada_en TEXT NOT NULL
);
"""


@runtime_checkable
class SistemaLiquidacion(Protocol):
    """Interfaz del sistema de liquidación consumida por el servidor MCP."""

    def obtener_empleado(self, legajo: str) -> Empleado | None: ...

    def listar_novedades(self, filtros: FiltrosNovedades) -> tuple[int, list[NovedadRegistrada]]: ...

    def registrar_novedad(
        self,
        nueva: NovedadNueva,
        cargada_por: str,
        aprobada_por: str,
        clave_idempotencia: str,
    ) -> NovedadRegistrada: ...


def _fila_a_empleado(fila: sqlite3.Row) -> Empleado:
    return Empleado(
        legajo=fila["legajo"],
        sector=fila["sector"],
        categoria=fila["categoria"],
        fecha_ingreso=fila["fecha_ingreso"],
        dias_vacaciones_pendientes=fila["dias_vacaciones_pendientes"],
    )


def _fila_a_novedad(fila: sqlite3.Row) -> NovedadRegistrada:
    return NovedadRegistrada(
        id=fila["id"],
        legajo=fila["legajo"],
        tipo=fila["tipo"],
        fecha_desde=fila["fecha_desde"],
        fecha_hasta=fila["fecha_hasta"],
        cantidad=Decimal(fila["cantidad"]),
        unidad=fila["unidad"],
        estado=fila["estado"],
        cargada_por=fila["cargada_por"],
        aprobada_por=fila["aprobada_por"],
        observacion=fila["observacion"],
        tiene_adjunto=bool(fila["tiene_adjunto"]),
        origen=fila["origen"],
        clave_idempotencia=fila["clave_idempotencia"],
        creada_en=fila["creada_en"],
    )


def _armar_filtros_sql(filtros: FiltrosNovedades) -> tuple[str, list[object]]:
    """Traduce `FiltrosNovedades` a cláusula WHERE y parámetros SQL."""
    condiciones: list[str] = []
    parametros: list[object] = []

    if filtros.legajo is not None:
        condiciones.append("n.legajo = ?")
        parametros.append(filtros.legajo)

    if filtros.sector is not None:
        condiciones.append("e.sector = ?")
        parametros.append(filtros.sector.value)

    if filtros.tipos:
        marcadores = ", ".join("?" for _ in filtros.tipos)
        condiciones.append(f"n.tipo IN ({marcadores})")
        parametros.extend(t.value for t in filtros.tipos)

    if filtros.estados:
        marcadores = ", ".join("?" for _ in filtros.estados)
        condiciones.append(f"n.estado IN ({marcadores})")
        parametros.extend(est.value for est in filtros.estados)

    if filtros.desde is not None:
        condiciones.append("COALESCE(n.fecha_hasta, n.fecha_desde) >= ?")
        parametros.append(filtros.desde.isoformat())

    if filtros.hasta is not None:
        condiciones.append("n.fecha_desde <= ?")
        parametros.append(filtros.hasta.isoformat())

    where = f"WHERE {' AND '.join(condiciones)}" if condiciones else ""
    return where, parametros


class SistemaSQLite:
    """Implementación SQLite de `SistemaLiquidacion` (una conexión por operación)."""

    def __init__(self, ruta: str | Path) -> None:
        self.ruta = Path(ruta)
        if str(ruta) != ":memory:":
            self.ruta.parent.mkdir(parents=True, exist_ok=True)
        self._inicializar_esquema()

    @contextmanager
    def _conexion(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.ruta)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                conn.execute("PRAGMA foreign_keys = ON")
                yield conn
        finally:
            conn.close()

    def _inicializar_esquema(self) -> None:
        with self._conexion() as conn:
            conn.executescript(_ESQUEMA_SQL)

    def obtener_empleado(self, legajo: str) -> Empleado | None:
        with self._conexion() as conn:
            fila = conn.execute(
                "SELECT legajo, sector, categoria, fecha_ingreso, dias_vacaciones_pendientes "
                "FROM empleados WHERE legajo = ?",
                (legajo,),
            ).fetchone()
        return _fila_a_empleado(fila) if fila is not None else None

    def listar_novedades(self, filtros: FiltrosNovedades) -> tuple[int, list[NovedadRegistrada]]:
        where, params = _armar_filtros_sql(filtros)
        base_from = "FROM novedades n JOIN empleados e ON e.legajo = n.legajo"

        with self._conexion() as conn:
            total = conn.execute(
                f"SELECT COUNT(*) AS total {base_from} {where}",
                params,
            ).fetchone()["total"]

            filas = conn.execute(
                f"SELECT n.id, n.legajo, n.tipo, n.fecha_desde, n.fecha_hasta, n.cantidad, "
                f"n.unidad, n.tiene_adjunto, n.estado, n.cargada_por, n.aprobada_por, "
                f"n.observacion, n.origen, n.clave_idempotencia, n.creada_en "
                f"{base_from} {where} "
                f"ORDER BY n.fecha_desde DESC, n.creada_en DESC, n.id DESC "
                f"LIMIT ?",
                [*params, filtros.limite],
            ).fetchall()

        return int(total), [_fila_a_novedad(f) for f in filas]

    def _siguiente_id(self, conn: sqlite3.Connection, anio: int) -> str:
        prefijo = f"NOV-{anio}-"
        filas = conn.execute(
            "SELECT id FROM novedades WHERE id LIKE ?",
            (f"{prefijo}%",),
        ).fetchall()
        ultimo = 0
        for fila in filas:
            sufijo = str(fila["id"]).removeprefix(prefijo)
            if sufijo.isdigit():
                ultimo = max(ultimo, int(sufijo))
        return f"{prefijo}{ultimo + 1:04d}"

    def registrar_novedad(
        self,
        nueva: NovedadNueva,
        cargada_por: str,
        aprobada_por: str,
        clave_idempotencia: str,
    ) -> NovedadRegistrada:
        with self._conexion() as conn:
            existente = conn.execute(
                "SELECT * FROM novedades WHERE clave_idempotencia = ?",
                (clave_idempotencia,),
            ).fetchone()
            if existente is not None:
                return _fila_a_novedad(existente)

            empleado = conn.execute(
                "SELECT 1 FROM empleados WHERE legajo = ?",
                (nueva.legajo,),
            ).fetchone()
            if empleado is None:
                raise ValueError(f"legajo: no existe el empleado con legajo {nueva.legajo}")

            ahora = datetime.now(ZONA_AR)
            nuevo_id = self._siguiente_id(conn, ahora.year)
            creada_en_iso = ahora.isoformat(timespec="seconds")

            conn.execute(
                "INSERT INTO novedades ("
                "id, legajo, tipo, fecha_desde, fecha_hasta, cantidad, unidad, "
                "tiene_adjunto, estado, cargada_por, aprobada_por, observacion, "
                "origen, clave_idempotencia, creada_en"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    nuevo_id,
                    nueva.legajo,
                    nueva.tipo.value,
                    nueva.fecha_desde.isoformat(),
                    nueva.fecha_hasta.isoformat() if nueva.fecha_hasta else None,
                    str(nueva.cantidad),
                    nueva.unidad.value,
                    1 if nueva.tiene_adjunto else 0,
                    EstadoSistema.CARGADA.value,
                    cargada_por,
                    aprobada_por,
                    nueva.observacion,
                    "mcp",
                    clave_idempotencia,
                    creada_en_iso,
                ),
            )

            fila = conn.execute(
                "SELECT * FROM novedades WHERE id = ?",
                (nuevo_id,),
            ).fetchone()

        return _fila_a_novedad(fila)
