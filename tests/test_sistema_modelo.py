"""Modelos del sistema de liquidación (PE4). Correr con: pytest tests/test_sistema_modelo.py"""
from datetime import date, timedelta

import pytest
from pydantic import ValidationError

from src.motor import describir_errores
from src.sistema.modelo import FiltrosNovedades, NovedadNueva

HOY = date(2026, 12, 10)


def validar(**cambios) -> NovedadNueva:
    datos = {"legajo": "1091", "tipo": "horas_extras_50", "fecha_desde": date(2026, 12, 5),
             "cantidad": "4", "unidad": "HS"}
    return NovedadNueva.model_validate({**datos, **cambios}, context={"fecha_referencia": HOY})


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
    assert validar(fecha_desde=HOY - timedelta(days=60))
    assert campos_que_fallan(fecha_desde=HOY - timedelta(days=61)) == ["fecha_desde"]


@pytest.mark.parametrize("contexto", [None, {}, {"recibida_en": HOY}])
def test_sin_fecha_referencia_la_validacion_falla(contexto):
    datos = {"legajo": "1091", "tipo": "horas_extras_50", "fecha_desde": HOY, "cantidad": "4", "unidad": "HS"}
    with pytest.raises(ValidationError) as exc:
        NovedadNueva.model_validate(datos, context=contexto)
    assert [c.campo for c in describir_errores(exc.value)] == ["fecha_referencia"]


@pytest.mark.parametrize("tipo", ["licencia_enfermedad", "ausencia_justificada"])
def test_adjunto_obligatorio(tipo):
    assert campos_que_fallan(tipo=tipo, unidad="dias", cantidad="2") == ["tiene_adjunto"]
    assert validar(tipo=tipo, unidad="dias", cantidad="2", tiene_adjunto=True)


def test_fecha_hasta_no_anterior_a_fecha_desde():
    assert campos_que_fallan(fecha_hasta=date(2026, 12, 4)) == ["fecha_hasta"]


@pytest.mark.parametrize("campo", ["usuario_id", "aprobado_por", "thread_id"])
def test_no_acepta_los_campos_que_pone_el_codigo(campo):
    assert campos_que_fallan(**{campo: "ANA-001"}) == [campo]


def test_filtros_por_defecto_no_filtran_y_limitan_a_20():
    f = FiltrosNovedades()
    assert (f.legajo, f.sector, f.tipos, f.estados, f.desde, f.hasta, f.limite) == (None, None, [], [], None, None, 20)


def test_filtros_con_varios_tipos_y_estados():
    f = FiltrosNovedades(sector="montaje", tipos=["horas_extras_50", "horas_extras_100"],
                         estados=["pendiente_analista", "pendiente_jefe"], desde="2026-11-01", limite=2)
    assert [t.value for t in f.tipos] == ["horas_extras_50", "horas_extras_100"]
    assert (f.sector.value, f.desde, f.limite) == ("montaje", date(2026, 11, 1), 2)


@pytest.mark.parametrize("campo,valor", [("legajo", "91"), ("limite", 0), ("usuario_id", "SUP-003")])
def test_filtros_invalidos(campo, valor):
    with pytest.raises(ValidationError):
        FiltrosNovedades(**{campo: valor})
