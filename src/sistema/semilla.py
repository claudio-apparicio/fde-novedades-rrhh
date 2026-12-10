"""
Script de semilla para recrear la base SQLite del sistema de liquidación simulado (PE4).

Carga 12 empleados ficticios (2 o 3 por sector, sin nombres de personas) y 15 novedades de
septiembre a noviembre de 2026 en los cuatro estados posibles.

Uso:
    python -m src.sistema.semilla
    python -m src.sistema.semilla --ruta datos/sistema_liquidacion.db
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path

from .repositorio import SistemaSQLite

RAIZ = Path(__file__).resolve().parents[2]
RUTA_DEFECTO = RAIZ / "datos" / "sistema_liquidacion.db"

# 12 empleados ficticios (2 o 3 por sector, sin nombres de personas)
EMPLEADOS_SEMILLA: tuple[tuple[str, str, str, str, int], ...] = (
    # montaje (3)
    ("1091", "montaje", "Oficial múltiple", "2019-04-15", 14),
    ("1102", "montaje", "Oficial", "2021-08-02", 10),
    ("1115", "montaje", "Operario calificado", "2023-03-20", 7),
    # torneria (3)
    ("1083", "torneria", "Oficial especializado", "2017-11-06", 21),
    ("1087", "torneria", "Medio oficial", "2022-05-16", 14),
    ("1094", "torneria", "Operario", "2024-09-09", 7),
    # soldadura (2)
    ("1042", "soldadura", "Oficial múltiple", "2018-02-12", 14),
    ("1056", "soldadura", "Oficial", "2022-10-03", 10),
    # deposito (2)
    ("1061", "deposito", "Operario calificado", "2020-07-01", 12),
    ("1078", "deposito", "Operario", "2025-01-13", 5),
    # mantenimiento (2)
    ("1024", "mantenimiento", "Oficial especializado", "2016-06-20", 18),
    ("1039", "mantenimiento", "Medio oficial", "2023-11-01", 14),
)

# 15 novedades ficticias de septiembre a noviembre de 2026 en los 4 estados
NOVEDADES_SEMILLA: tuple[tuple[str, str, str, str, str | None, str, str, int, str, str, str | None, str | None, str, str | None, str], ...] = (
    ("NOV-2026-0001", "1091", "horas_extras_100", "2026-09-12", None, "10", "HS", 0,
     "cargada", "SUP-003", "JEF-001", "Entrega línea 2", "semilla", None, "2026-09-12T18:30:00-03:00"),
    ("NOV-2026-0002", "1083", "licencia_enfermedad", "2026-09-09", "2026-09-15", "7", "dias", 1,
     "cargada", "SUP-001", "ANA-001", "Reposo médico con certificado", "semilla", None, "2026-09-15T10:00:00-03:00"),
    ("NOV-2026-0003", "1042", "adelanto", "2026-09-21", None, "120000", "$", 0,
     "cargada", "ANA-001", "JEF-001", "Anticipo solicitado por ventanilla", "semilla", None, "2026-09-21T11:15:00-03:00"),
    ("NOV-2026-0004", "1061", "ausencia_injustificada", "2026-09-24", "2026-09-24", "1", "dias", 0,
     "cargada", "SUP-004", "ANA-001", "Inasistencia sin aviso", "semilla", None, "2026-09-24T09:00:00-03:00"),
    ("NOV-2026-0005", "1024", "horas_extras_50", "2026-10-03", None, "6", "HS", 0,
     "cargada", "SUP-005", "ANA-001", "Mantenimiento preventivo de compresor", "semilla", None, "2026-10-03T17:45:00-03:00"),
    ("NOV-2026-0006", "1115", "vacaciones", "2026-10-12", "2026-10-16", "5", "dias", 0,
     "cargada", "SUP-003", "ANA-001", "Vacaciones programadas", "semilla", None, "2026-10-05T14:20:00-03:00"),
    ("NOV-2026-0007", "1087", "licencia_particular", "2026-10-19", "2026-10-19", "1", "dias", 0,
     "rechazada", "SUP-001", None, "Sin cupo operativo en el turno", "semilla", None, "2026-10-18T16:10:00-03:00"),
    ("NOV-2026-0008", "1056", "franco_compensatorio", "2026-10-26", "2026-10-26", "1", "dias", 0,
     "cargada", "SUP-002", "ANA-001", "Compensación por guardia de fin de semana", "semilla", None, "2026-10-25T12:00:00-03:00"),
    ("NOV-2026-0009", "1078", "adelanto", "2026-11-04", None, "150000", "$", 0,
     "rechazada", "SUP-004", None, "Supera tope de anticipo vigente", "semilla", None, "2026-11-04T15:30:00-03:00"),
    ("NOV-2026-0010", "1039", "ausencia_justificada", "2026-11-06", "2026-11-06", "1", "dias", 1,
     "cargada", "SUP-005", "ANA-001", "Certificado de examen presentado", "semilla", None, "2026-11-06T09:40:00-03:00"),
    ("NOV-2026-0011", "1091", "horas_extras_50", "2026-11-12", None, "4", "HS", 0,
     "cargada", "SUP-003", "ANA-001", "Armado de subconjunto urgente", "semilla", None, "2026-11-12T19:00:00-03:00"),
    ("NOV-2026-0012", "1083", "horas_extras_50", "2026-11-14", None, "5.5", "HS", 0,
     "pendiente_analista", "SUP-001", None, "Mecanizado lote 48", "semilla", None, "2026-11-14T18:15:00-03:00"),
    ("NOV-2026-0013", "1102", "horas_extras_100", "2026-11-21", None, "9", "HS", 0,
     "pendiente_jefe", "SUP-003", None, "Cierre de despacho sábado", "semilla", None, "2026-11-21T17:30:00-03:00"),
    ("NOV-2026-0014", "1094", "ausencia_justificada", "2026-11-24", "2026-11-25", "2", "dias", 1,
     "pendiente_analista", "SUP-001", None, "Constancia médica adjunta", "semilla", None, "2026-11-24T08:50:00-03:00"),
    ("NOV-2026-0015", "1102", "horas_extras_50", "2026-11-27", None, "3", "HS", 0,
     "pendiente_analista", "SUP-003", None, "Ajuste final de línea 1", "semilla", None, "2026-11-27T18:45:00-03:00"),
)


def resolver_ruta_db(ruta: str | Path | None = None) -> Path:
    """Resuelve la ruta de la base SQLite usando `--ruta`, `RUTA_SISTEMA_DB` o el valor por defecto."""
    if ruta is not None:
        return Path(ruta)
    desde_entorno = os.getenv("RUTA_SISTEMA_DB", "").strip()
    return Path(desde_entorno) if desde_entorno else RUTA_DEFECTO


def recrear_base(ruta: str | Path | None = None) -> tuple[Path, int, int]:
    """Recrea la base SQLite desde cero con los empleados y novedades de semilla."""
    destino = resolver_ruta_db(ruta)
    if destino.exists():
        destino.unlink()

    sistema = SistemaSQLite(destino)
    with sistema._conexion() as conn:
        conn.executemany(
            "INSERT INTO empleados (legajo, sector, categoria, fecha_ingreso, dias_vacaciones_pendientes) "
            "VALUES (?, ?, ?, ?, ?)",
            EMPLEADOS_SEMILLA,
        )
        conn.executemany(
            "INSERT INTO novedades ("
            "id, legajo, tipo, fecha_desde, fecha_hasta, cantidad, unidad, tiene_adjunto, "
            "estado, cargada_por, aprobada_por, observacion, origen, clave_idempotencia, creada_en"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            NOVEDADES_SEMILLA,
        )

    return destino, len(EMPLEADOS_SEMILLA), len(NOVEDADES_SEMILLA)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Recrea la base SQLite simulada del sistema de liquidación con datos ficticios."
    )
    parser.add_argument(
        "--ruta",
        type=Path,
        default=None,
        help="Ruta del archivo SQLite a recrear (por defecto RUTA_SISTEMA_DB o datos/sistema_liquidacion.db).",
    )
    args = parser.parse_args(argv)
    destino, cant_empleados, cant_novedades = recrear_base(args.ruta)
    print(f"Base recreada en {destino}: {cant_empleados} empleados y {cant_novedades} novedades.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
