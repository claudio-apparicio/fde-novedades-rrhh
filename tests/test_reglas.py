"""Reglas de aprobación (PE4). Correr con: pytest tests/test_reglas.py -v"""
from decimal import Decimal

import pytest

from src.contrato import Aprobador, TipoNovedad
from src.reglas import aprobador_requerido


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
