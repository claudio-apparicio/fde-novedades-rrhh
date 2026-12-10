"""NovedadNueva aplica las mismas reglas que la Salida del motor (PE4). Correr con: pytest tests/test_sistema_modelo.py"""
from datetime import date, datetime, timedelta

import pytest
from pydantic import ValidationError

from src.motor import describir_errores
from src.sistema.modelo import NovedadNueva

HOY = datetime(2026, 12, 10, 9, 0)


def validar(**cambios) -> NovedadNueva:
    datos = {"legajo": "1091", "tipo": "horas_extras_50", "fecha_desde": date(2026, 12, 5),
             "cantidad": "4", "unidad": "HS"}
    return NovedadNueva.model_validate({**datos, **cambios}, context={"recibida_en": HOY})


def campos_que_fallan(**cambios) -> list[str]:
    with pytest.raises(ValidationError) as exc:
        validar(**cambios)
    return [c.campo for c in describir_errores(exc.value)]


@pytest.mark.parametrize("tipo,unidad,cantidad", [
    ("horas_extras_50", "HS", "0.5"), ("horas_extras_100", "HS", "12"),
    ("vacaciones", "dias", "1"), ("vacaciones", "dias", "30"),
    ("adelanto", "$", "1000"), ("adelanto", "$", "500000"),
])
def test_rangos_en_los_bordes(tipo, unidad, cantidad):
    assert validar(tipo=tipo, unidad=unidad, cantidad=cantidad)


@pytest.mark.parametrize("tipo,unidad,cantidad", [
    ("horas_extras_50", "HS", "0.4"), ("horas_extras_100", "HS", "12.5"),
    ("vacaciones", "dias", "0.5"), ("vacaciones", "dias", "31"),
    ("adelanto", "$", "999"), ("adelanto", "$", "500001"),
])
def test_fuera_de_rango(tipo, unidad, cantidad):
    assert campos_que_fallan(tipo=tipo, unidad=unidad, cantidad=cantidad) == ["cantidad"]


@pytest.mark.parametrize("tipo,unidad", [("horas_extras_50", "dias"), ("adelanto", "HS"), ("vacaciones", "$")])
def test_unidad_acorde_al_tipo(tipo, unidad):
    assert campos_que_fallan(tipo=tipo, unidad=unidad) == ["unidad"]


def test_ventana_de_60_dias():
    assert validar(fecha_desde=HOY.date() - timedelta(days=60))
    assert campos_que_fallan(fecha_desde=HOY.date() - timedelta(days=61)) == ["fecha_desde"]


def test_sin_contexto_la_ventana_se_mide_contra_hoy():
    datos = {"legajo": "1091", "tipo": "horas_extras_50", "cantidad": "4", "unidad": "HS"}
    assert NovedadNueva.model_validate({**datos, "fecha_desde": date.today()})
    with pytest.raises(ValidationError):
        NovedadNueva.model_validate({**datos, "fecha_desde": date.today() - timedelta(days=61)})


def test_fecha_hasta_no_anterior_a_fecha_desde():
    assert campos_que_fallan(fecha_hasta=date(2026, 12, 4)) == ["fecha_hasta"]


@pytest.mark.parametrize("campo", ["usuario_id", "aprobado_por", "thread_id"])
def test_no_acepta_los_campos_que_pone_el_codigo(campo):
    assert campos_que_fallan(**{campo: "ANA-001"}) == [campo]
