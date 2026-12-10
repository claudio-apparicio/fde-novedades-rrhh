"""Tests del sistema de liquidación simulado (PE4 · A1). Correr con: pytest tests/test_sistema.py"""
import re
import sqlite3
import subprocess
import sys
from datetime import date
from decimal import Decimal

import pytest

from src.contrato import Sector, TipoNovedad, Unidad
from src.sistema.modelo import EstadoSistema, FiltrosNovedades, NovedadNueva
from src.sistema.repositorio import SistemaLiquidacion, SistemaSQLite
from src.sistema.semilla import recrear_base

FECHA_REF = date(2026, 12, 10)


def _nueva_novedad(**cambios) -> NovedadNueva:
    datos = {
        "legajo": "1091",
        "tipo": "horas_extras_50",
        "fecha_desde": date(2026, 12, 5),
        "cantidad": "3.5",
        "unidad": "HS",
        "observacion": "Refuerzo de fin de semana",
    }
    return NovedadNueva.model_validate({**datos, **cambios}, context={"fecha_referencia": FECHA_REF})


@pytest.fixture()
def sistema_sembrado(tmp_path) -> SistemaSQLite:
    ruta = tmp_path / "liquidacion.db"
    recrear_base(ruta)
    return SistemaSQLite(ruta)


def test_sqlite_implementa_protocolo(tmp_path):
    sistema = SistemaSQLite(tmp_path / "vacia.db")
    assert isinstance(sistema, SistemaLiquidacion)


def test_semilla_crea_12_empleados_y_novedades_esperadas(tmp_path):
    ruta = tmp_path / "semilla.db"
    _, cant_empleados, cant_novedades = recrear_base(ruta)

    assert cant_empleados == 12
    assert cant_novedades == 15

    with sqlite3.connect(ruta) as conn:
        total_emp = conn.execute("SELECT COUNT(*) FROM empleados").fetchone()[0]
        total_nov = conn.execute("SELECT COUNT(*) FROM novedades").fetchone()[0]
        por_sector = dict(conn.execute("SELECT sector, COUNT(*) FROM empleados GROUP BY sector").fetchall())
    assert total_emp == 12
    assert total_nov == 15
    assert all(2 <= cantidad <= 3 for cantidad in por_sector.values())

    sistema = SistemaSQLite(ruta)
    assert sistema.obtener_empleado("1091").sector == Sector.MONTAJE
    assert sistema.obtener_empleado("1102").sector == Sector.MONTAJE
    assert sistema.obtener_empleado("1083").sector == Sector.TORNERIA
    assert sistema.obtener_empleado("9999") is None

    # Los 4 estados y horas extras de noviembre para 1091, 1083 y 1102
    total, todas = sistema.listar_novedades(FiltrosNovedades(limite=50))
    assert total == 15
    assert {n.estado for n in todas} == set(EstadoSistema)
    for legajo in ("1091", "1083", "1102"):
        _, novs = sistema.listar_novedades(
            FiltrosNovedades(
                legajo=legajo,
                tipos=[TipoNovedad.HORAS_EXTRAS_50, TipoNovedad.HORAS_EXTRAS_100],
                desde=date(2026, 11, 1),
                hasta=date(2026, 11, 30),
            )
        )
        assert len(novs) >= 1


def test_semilla_cli_recrea_sin_duplicar(tmp_path):
    ruta = tmp_path / "cli.db"
    for _ in range(2):
        res = subprocess.run(
            [sys.executable, "-m", "src.sistema.semilla", "--ruta", str(ruta)],
            capture_output=True,
            text=True,
            check=True,
        )
        assert "12 empleados" in res.stdout

    sistema = SistemaSQLite(ruta)
    total, _ = sistema.listar_novedades(FiltrosNovedades(limite=50))
    assert total == 15


def test_listar_filtra_por_sector_antes_del_limite(sistema_sembrado):
    total_montaje, todas_montaje = sistema_sembrado.listar_novedades(
        FiltrosNovedades(sector=Sector.MONTAJE, limite=50)
    )
    assert total_montaje > 2

    total_limitado, primeras_dos = sistema_sembrado.listar_novedades(
        FiltrosNovedades(sector=Sector.MONTAJE, limite=2)
    )
    assert total_limitado == total_montaje
    assert len(primeras_dos) == 2
    assert [n.id for n in primeras_dos] == [n.id for n in todas_montaje[:2]]
    for nov in primeras_dos:
        assert sistema_sembrado.obtener_empleado(nov.legajo).sector == Sector.MONTAJE


def test_listar_filtra_por_legajo_tipos_estados_y_fechas(sistema_sembrado):
    # Por legajo
    total_1091, novs_1091 = sistema_sembrado.listar_novedades(FiltrosNovedades(legajo="1091"))
    assert total_1091 >= 2
    assert all(n.legajo == "1091" for n in novs_1091)

    # Varios tipos
    tipos_hs = [TipoNovedad.HORAS_EXTRAS_50, TipoNovedad.HORAS_EXTRAS_100]
    total_hs, novs_hs = sistema_sembrado.listar_novedades(FiltrosNovedades(tipos=tipos_hs, limite=50))
    assert total_hs >= 4
    assert all(n.tipo in tipos_hs for n in novs_hs)

    # Varios estados (pendientes)
    estados_pend = [EstadoSistema.PENDIENTE_ANALISTA, EstadoSistema.PENDIENTE_JEFE]
    total_pend, novs_pend = sistema_sembrado.listar_novedades(FiltrosNovedades(estados=estados_pend))
    assert total_pend >= 2
    assert all(n.estado in estados_pend for n in novs_pend)

    # Rango de fechas (solo octubre 2026) y orden descendente
    total_oct, novs_oct = sistema_sembrado.listar_novedades(
        FiltrosNovedades(desde=date(2026, 10, 1), hasta=date(2026, 10, 31))
    )
    assert total_oct >= 3
    assert all(date(2026, 10, 1) <= n.fecha_desde <= date(2026, 10, 31) for n in novs_oct)
    fechas = [n.fecha_desde for n in novs_oct]
    assert fechas == sorted(fechas, reverse=True)


def test_listar_incluye_novedad_que_se_superpone_con_rango(sistema_sembrado):
    vacaciones = _nueva_novedad(
        legajo="1091",
        tipo="vacaciones",
        fecha_desde=date(2026, 10, 28),
        fecha_hasta=date(2026, 11, 3),
        cantidad="7",
        unidad="dias",
        observacion="Vacaciones puente octubre-noviembre",
    )
    registrada = sistema_sembrado.registrar_novedad(
        vacaciones,
        cargada_por="SUP-003",
        aprobada_por="ANA-001",
        clave_idempotencia="clave-vac-superpuesta",
    )

    _, novs_noviembre = sistema_sembrado.listar_novedades(
        FiltrosNovedades(legajo="1091", desde=date(2026, 11, 1), hasta=date(2026, 11, 30))
    )
    assert registrada.id in {n.id for n in novs_noviembre}


def test_registrar_novedad_devuelve_id_cargada_y_preserva_decimal(sistema_sembrado):
    nueva = _nueva_novedad(cantidad="3.5")
    registrada = sistema_sembrado.registrar_novedad(
        nueva,
        cargada_por="SUP-003",
        aprobada_por="ANA-001",
        clave_idempotencia="clave-un-caso-001",
    )

    assert registrada.id
    assert re.fullmatch(r"NOV-2026-\d{4}", registrada.id)
    assert registrada.estado == EstadoSistema.CARGADA
    assert registrada.cargada_por == "SUP-003"
    assert registrada.aprobada_por == "ANA-001"
    assert registrada.cantidad == Decimal("3.5")
    assert registrada.unidad == Unidad.HORAS

    total, _ = sistema_sembrado.listar_novedades(FiltrosNovedades(limite=50))
    assert total == 16


def test_registrar_novedad_es_idempotente_por_clave(sistema_sembrado):
    nueva = _nueva_novedad()
    primera = sistema_sembrado.registrar_novedad(
        nueva,
        cargada_por="SUP-003",
        aprobada_por="ANA-001",
        clave_idempotencia="clave-repetida-xyz",
    )
    segunda = sistema_sembrado.registrar_novedad(
        nueva,
        cargada_por="SUP-003",
        aprobada_por="ANA-001",
        clave_idempotencia="clave-repetida-xyz",
    )

    assert segunda.id == primera.id
    assert segunda == primera
    total, _ = sistema_sembrado.listar_novedades(FiltrosNovedades(limite=50))
    assert total == 16


def test_registrar_novedad_legajo_inexistente_falla_con_error_claro(sistema_sembrado):
    nueva = _nueva_novedad(legajo="9999")
    with pytest.raises(ValueError, match=r"legajo.*9999|9999"):
        sistema_sembrado.registrar_novedad(
            nueva,
            cargada_por="SUP-003",
            aprobada_por="ANA-001",
            clave_idempotencia="clave-legajo-malo",
        )
