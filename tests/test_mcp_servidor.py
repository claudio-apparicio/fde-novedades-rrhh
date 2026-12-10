"""Tests del servidor MCP (PE4 · A2) con cliente en memoria del SDK v2. Correr con: pytest tests/test_mcp_servidor.py"""
import asyncio
from datetime import date, timedelta

import pytest
from mcp import Client

from src.mcp_servidor.servidor import (
    DESCRIPCION_CONSULTAR_EMPLEADO,
    DESCRIPCION_CONSULTAR_NOVEDADES,
    DESCRIPCION_REGISTRAR_NOVEDAD,
    crear_servidor,
)
from src.sistema.modelo import FiltrosNovedades, NovedadNueva
from src.sistema.repositorio import SistemaSQLite
from src.sistema.semilla import recrear_base

FECHA_REF = date(2026, 12, 10)


@pytest.fixture()
def entorno_mcp(tmp_path):
    ruta = tmp_path / "mcp_test.db"
    recrear_base(ruta)
    sistema = SistemaSQLite(ruta)
    servidor = crear_servidor(sistema, fecha_referencia=FECHA_REF)
    return servidor, sistema


def _ejecutar(servidor, fn):
    async def _correr():
        async with Client(servidor) as cliente:
            return await fn(cliente)

    return asyncio.run(_correr())


def _tiene_tipo_json_schema(prop: dict, defs: dict) -> bool:
    if "type" in prop:
        return True
    if "$ref" in prop:
        ref_name = prop["$ref"].rsplit("/", 1)[-1]
        return "type" in defs.get(ref_name, {})
    if "anyOf" in prop:
        return any(
            sub.get("type") not in (None, "null") or _tiene_tipo_json_schema(sub, defs)
            for sub in prop["anyOf"]
            if sub.get("type") != "null"
        )
    return False


def test_lista_3_herramientas_con_descripciones_hints_y_esquema(entorno_mcp):
    servidor, _ = entorno_mcp

    async def _check(cliente):
        res = await cliente.list_tools()
        return res.tools

    herramientas = {h.name: h for h in _ejecutar(servidor, _check)}
    assert set(herramientas) == {"consultar_empleado", "consultar_novedades", "registrar_novedad"}

    assert herramientas["consultar_empleado"].description == DESCRIPCION_CONSULTAR_EMPLEADO
    assert herramientas["consultar_novedades"].description == DESCRIPCION_CONSULTAR_NOVEDADES
    assert herramientas["registrar_novedad"].description == DESCRIPCION_REGISTRAR_NOVEDAD

    assert herramientas["consultar_empleado"].annotations.read_only_hint is True
    assert herramientas["consultar_novedades"].annotations.read_only_hint is True
    assert herramientas["registrar_novedad"].annotations.read_only_hint is False

    for nombre, herramienta in herramientas.items():
        esquema = herramienta.input_schema
        defs = esquema.get("$defs", {})
        props = esquema.get("properties", {})
        assert props, f"{nombre} debe tener propiedades en inputSchema"
        for param, prop in props.items():
            assert prop.get("description"), f"{nombre}.{param} debe tener descripción"
            assert _tiene_tipo_json_schema(prop, defs), f"{nombre}.{param} debe tener tipo en inputSchema"
            if param in ("desde", "hasta", "fecha_desde", "fecha_hasta"):
                assert "fecha en formato AAAA-MM-DD" in prop["description"]


@pytest.mark.parametrize("usuario_id", ["SUP-003", "EMP-1091", "ANA-001", "JEF-001"])
def test_consultar_empleado_1091_permitido(entorno_mcp, usuario_id):
    servidor, _ = entorno_mcp

    async def _llamar(cliente):
        return await cliente.call_tool("consultar_empleado", {"legajo": "1091", "usuario_id": usuario_id})

    res = _ejecutar(servidor, _llamar)
    assert res.is_error is False
    datos = res.structured_content
    assert datos["legajo"] == "1091"
    assert datos["sector"] == "montaje"
    assert datos["antiguedad_anios"] == 7
    assert datos["dias_vacaciones_pendientes"] == 14


@pytest.mark.parametrize("usuario_id", ["SUP-001", "EMP-1083"])
def test_consultar_empleado_1091_denegado_fuera_de_alcance(entorno_mcp, usuario_id):
    servidor, _ = entorno_mcp

    async def _llamar(cliente):
        return await cliente.call_tool("consultar_empleado", {"legajo": "1091", "usuario_id": usuario_id})

    res = _ejecutar(servidor, _llamar)
    assert res.is_error is True
    texto = res.content[0].text
    assert "permiso:" in texto


def test_consultar_novedades_con_mas_de_20_filtra_sector_antes_de_limitar(entorno_mcp):
    servidor, sistema = entorno_mcp

    # Sumamos 22 novedades en montaje (además de las 5 de semilla -> 27 en montaje) y 6 en tornería
    for i in range(22):
        nueva = NovedadNueva.model_validate(
            {
                "legajo": "1091",
                "tipo": "horas_extras_50",
                "fecha_desde": date(2026, 12, 1) + timedelta(days=i % 9),
                "cantidad": "2",
                "unidad": "HS",
            },
            context={"fecha_referencia": FECHA_REF},
        )
        sistema.registrar_novedad(nueva, "SUP-003", "ANA-001", f"bulk-montaje-{i}")

    for i in range(6):
        nueva = NovedadNueva.model_validate(
            {
                "legajo": "1083",
                "tipo": "horas_extras_50",
                "fecha_desde": date(2026, 12, 1) + timedelta(days=i),
                "cantidad": "2",
                "unidad": "HS",
            },
            context={"fecha_referencia": FECHA_REF},
        )
        sistema.registrar_novedad(nueva, "SUP-001", "ANA-001", f"bulk-torneria-{i}")

    total_montaje_esperado, _ = sistema.listar_novedades(
        FiltrosNovedades(sector="montaje", limite=100)
    )
    assert total_montaje_esperado == 27

    async def _llamar(cliente):
        return await cliente.call_tool("consultar_novedades", {"usuario_id": "SUP-003"})

    res = _ejecutar(servidor, _llamar)
    assert res.is_error is False
    datos = res.structured_content
    assert datos["total"] == 27
    assert len(datos["novedades"]) == 20
    assert all(n["legajo"] in {"1091", "1102", "1115"} for n in datos["novedades"])


def test_empleado_no_puede_registrar_novedad(entorno_mcp):
    servidor, _ = entorno_mcp

    async def _llamar(cliente):
        return await cliente.call_tool(
            "registrar_novedad",
            {
                "legajo": "1091",
                "tipo": "horas_extras_50",
                "fecha_desde": "2026-12-05",
                "cantidad": "4",
                "unidad": "HS",
                "usuario_id": "EMP-1091",
                "aprobado_por": "ANA-001",
                "thread_id": "th-emp-1",
            },
        )

    res = _ejecutar(servidor, _llamar)
    assert res.is_error is True
    assert "permiso:" in res.content[0].text


def test_adelanto_150000_requiere_jefe_no_analista(entorno_mcp):
    servidor, _ = entorno_mcp

    args_base = {
        "legajo": "1091",
        "tipo": "adelanto",
        "fecha_desde": "2026-12-05",
        "cantidad": "150000",
        "unidad": "$",
        "usuario_id": "SUP-003",
        "thread_id": "th-adelanto-150k",
    }

    async def _con_analista(cliente):
        return await cliente.call_tool("registrar_novedad", {**args_base, "aprobado_por": "ANA-001"})

    res_ana = _ejecutar(servidor, _con_analista)
    assert res_ana.is_error is True
    assert "permiso:" in res_ana.content[0].text

    async def _con_jefe(cliente):
        return await cliente.call_tool("registrar_novedad", {**args_base, "aprobado_por": "JEF-001"})

    res_jef = _ejecutar(servidor, _con_jefe)
    assert res_jef.is_error is False
    datos = res_jef.structured_content
    assert datos["estado"] == "cargada"
    assert datos["aprobada_por"] == "JEF-001"


def test_jefe_puede_aprobar_novedad_que_pide_analista(entorno_mcp):
    servidor, _ = entorno_mcp

    async def _llamar(cliente):
        return await cliente.call_tool(
            "registrar_novedad",
            {
                "legajo": "1091",
                "tipo": "horas_extras_50",
                "fecha_desde": "2026-12-05",
                "cantidad": "4",
                "unidad": "HS",
                "usuario_id": "SUP-003",
                "aprobado_por": "JEF-001",
                "thread_id": "th-jefe-4hs",
            },
        )

    res = _ejecutar(servidor, _llamar)
    assert res.is_error is False
    assert res.structured_content["estado"] == "cargada"
    assert res.structured_content["aprobada_por"] == "JEF-001"


@pytest.mark.parametrize("usuario_id", ["ANA-001", "JEF-001"])
def test_nadie_aprueba_su_propio_pedido(entorno_mcp, usuario_id):
    servidor, _ = entorno_mcp

    async def _llamar(cliente):
        return await cliente.call_tool(
            "registrar_novedad",
            {
                "legajo": "1091",
                "tipo": "horas_extras_50",
                "fecha_desde": "2026-12-05",
                "cantidad": "4",
                "unidad": "HS",
                "usuario_id": usuario_id,
                "aprobado_por": usuario_id,
                "thread_id": f"th-auto-{usuario_id}",
            },
        )

    res = _ejecutar(servidor, _llamar)
    assert res.is_error is True
    assert "permiso:" in res.content[0].text


def test_licencia_enfermedad_sin_adjunto_da_error(entorno_mcp):
    servidor, _ = entorno_mcp

    async def _llamar(cliente):
        return await cliente.call_tool(
            "registrar_novedad",
            {
                "legajo": "1091",
                "tipo": "licencia_enfermedad",
                "fecha_desde": "2026-12-05",
                "fecha_hasta": "2026-12-06",
                "cantidad": "2",
                "unidad": "dias",
                "tiene_adjunto": False,
                "usuario_id": "SUP-003",
                "aprobado_por": "ANA-001",
                "thread_id": "th-enf-sin-adj",
            },
        )

    res = _ejecutar(servidor, _llamar)
    assert res.is_error is True
    assert "tiene_adjunto:" in res.content[0].text


def test_registrar_misma_clave_no_duplica(entorno_mcp):
    servidor, sistema = entorno_mcp
    args = {
        "legajo": "1091",
        "tipo": "horas_extras_50",
        "fecha_desde": "2026-12-05",
        "cantidad": "4",
        "unidad": "HS",
        "usuario_id": "SUP-003",
        "aprobado_por": "ANA-001",
        "thread_id": "th-idempotente",
    }

    async def _doble_llamada(cliente):
        r1 = await cliente.call_tool("registrar_novedad", args)
        r2 = await cliente.call_tool("registrar_novedad", {**args, "cantidad": "4.0"})
        return r1, r2

    r1, r2 = _ejecutar(servidor, _doble_llamada)
    assert r1.is_error is False
    assert r2.is_error is False
    assert r1.structured_content["id"] == r2.structured_content["id"]

    total, _ = sistema.listar_novedades(FiltrosNovedades(limite=50))
    assert total == 16


@pytest.mark.parametrize(
    "campo_esperado,cambios",
    [
        ("cantidad", {"cantidad": "15", "unidad": "HS"}),
        ("unidad", {"tipo": "adelanto", "cantidad": "5000", "unidad": "HS"}),
        ("fecha_desde", {"fecha_desde": "2026-09-01"}),
    ],
)
def test_registrar_fuera_de_rango_o_regla_da_error_por_campo(entorno_mcp, campo_esperado, cambios):
    servidor, _ = entorno_mcp
    args = {
        "legajo": "1091",
        "tipo": "horas_extras_50",
        "fecha_desde": "2026-12-05",
        "cantidad": "4",
        "unidad": "HS",
        "usuario_id": "SUP-003",
        "aprobado_por": "ANA-001",
        "thread_id": "th-fuera-rango",
        **cambios,
    }

    async def _llamar(cliente):
        return await cliente.call_tool("registrar_novedad", args)

    res = _ejecutar(servidor, _llamar)
    assert res.is_error is True
    assert f"{campo_esperado}:" in res.content[0].text


def test_supervisor_no_puede_registrar_otro_sector_y_empleado_ve_solo_su_legajo(entorno_mcp):
    servidor, _ = entorno_mcp

    async def _sup_otro_sector(cliente):
        return await cliente.call_tool(
            "registrar_novedad",
            {
                "legajo": "1091",
                "tipo": "horas_extras_50",
                "fecha_desde": "2026-12-05",
                "cantidad": "4",
                "unidad": "HS",
                "usuario_id": "SUP-001",
                "aprobado_por": "ANA-001",
                "thread_id": "th-sup-ajeno",
            },
        )

    res_sup = _ejecutar(servidor, _sup_otro_sector)
    assert res_sup.is_error is True
    assert "permiso:" in res_sup.content[0].text

    async def _emp_propio(cliente):
        return await cliente.call_tool("consultar_novedades", {"usuario_id": "EMP-1091"})

    res_emp = _ejecutar(servidor, _emp_propio)
    assert res_emp.is_error is False
    datos = res_emp.structured_content
    assert datos["total"] >= 2
    assert all(n["legajo"] == "1091" for n in datos["novedades"])

    async def _emp_ajeno(cliente):
        return await cliente.call_tool(
            "consultar_novedades",
            {"legajo": "1083", "usuario_id": "EMP-1091"},
        )

    res_emp_ajeno = _ejecutar(servidor, _emp_ajeno)
    assert res_emp_ajeno.is_error is True
    assert "permiso:" in res_emp_ajeno.content[0].text


def test_consultar_novedades_solo_pendientes(entorno_mcp):
    servidor, _ = entorno_mcp

    async def _llamar(cliente):
        return await cliente.call_tool(
            "consultar_novedades",
            {"solo_pendientes": True, "usuario_id": "ANA-001"},
        )

    res = _ejecutar(servidor, _llamar)
    assert res.is_error is False
    datos = res.structured_content
    assert datos["total"] >= 2
    assert {n["estado"] for n in datos["novedades"]} <= {"pendiente_analista", "pendiente_jefe"}
