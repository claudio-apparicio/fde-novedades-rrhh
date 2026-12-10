"""Reglas de aprobación (PE4). Correr con: pytest tests/test_reglas.py -v"""
from decimal import Decimal

import pytest

from src.contrato import Aprobador, TipoNovedad
from src.rag.permisos import Rol
from src.reglas import aprobador_requerido, puede_aprobar


@pytest.mark.parametrize("tipo,cantidad,esperado", [
    (TipoNovedad.HORAS_EXTRAS_50, "8", Aprobador.ANALISTA_RRHH),
    (TipoNovedad.HORAS_EXTRAS_100, "8", Aprobador.ANALISTA_RRHH),
    (TipoNovedad.HORAS_EXTRAS_50, "8.5", Aprobador.JEFE_RRHH),
    (TipoNovedad.HORAS_EXTRAS_100, "8.5", Aprobador.JEFE_RRHH),
    (TipoNovedad.ADELANTO, "100000", Aprobador.ANALISTA_RRHH),
    (TipoNovedad.ADELANTO, "100001", Aprobador.JEFE_RRHH),
    (TipoNovedad.VACACIONES, "10", Aprobador.ANALISTA_RRHH),
])
def test_aprobador_requerido(tipo, cantidad, esperado):
    assert aprobador_requerido(tipo, Decimal(cantidad)) == esperado


@pytest.mark.parametrize("rol,requerido,puede", [
    (Rol.JEFE, Aprobador.ANALISTA_RRHH, True),
    (Rol.JEFE, Aprobador.JEFE_RRHH, True),
    (Rol.ANALISTA, Aprobador.ANALISTA_RRHH, True),
    (Rol.ANALISTA, Aprobador.JEFE_RRHH, False),
    (Rol.SUPERVISOR, Aprobador.ANALISTA_RRHH, False),
    (Rol.SUPERVISOR, Aprobador.JEFE_RRHH, False),
    (Rol.EMPLEADO, Aprobador.ANALISTA_RRHH, False),
    (Rol.EMPLEADO, Aprobador.JEFE_RRHH, False),
])
def test_puede_aprobar(rol, requerido, puede):
    assert puede_aprobar(rol, requerido) is puede
