"""
PE4 · B1: grafo del agente con herramientas falsas (ClienteFalso) y modelo simulado (ProveedorSimulado). Sin clave
y sin descargas: buscar_documentos usa el índice temporal de conftest.py (embeddings simulados).
"""
import json
from datetime import datetime
from pathlib import Path

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from src.agente.estado import turno_nuevo
from src.agente.grafo import abrir_checkpointer, construir_grafo
from src.agente.herramientas import (BUSCAR_DOCUMENTOS, DESCRIPCIONES, PARAMETROS_CONTEXTO, ClienteFalso,
                                     buscar_documentos)
from src.agente.nodos import ZONA, Nodos, catalogo_texto, requiere_humano
from src.proveedores import ProveedorSimulado

RAIZ = Path(__file__).resolve().parents[1]
HOY = datetime(2026, 12, 10, 10, 30, tzinfo=ZONA)
HS_1091 = {"legajo": "1091", "tipo": "horas_extras_50", "fecha_desde": "2026-12-05", "cantidad": 4, "unidad": "HS"}
RESUMEN_HS = "4 HS extras al 50 % al legajo 1091 el 2026-12-05"


def reloj():
    return HOY


def usar(herramienta, **argumentos):
    return json.dumps({"accion": "usar_herramienta", "herramienta": herramienta, "argumentos": argumentos,
                       "razon": f"necesito usar {herramienta}"}, ensure_ascii=False)


def responder(texto, citas=()):
    return json.dumps({"accion": "responder", "herramienta": None, "argumentos": {}, "razon": "ya tengo lo necesario",
                       "respuesta": texto, "citas": list(citas)}, ensure_ascii=False)


class Agente:
    """Arma el grafo con un modelo guionado y corre turnos sobre un thread_id."""

    def __init__(self, respuestas=(), cliente=None, checkpointer=None, buscador=None, thread="t1"):
        self.proveedor = ProveedorSimulado(respuestas=list(respuestas))
        self.cliente = cliente or ClienteFalso()
        self.grafo = construir_grafo(self.cliente, checkpointer or InMemorySaver(), reloj,
                                     proveedor=self.proveedor, buscador=buscador)
        self.config = {"configurable": {"thread_id": thread}}

    def iniciar(self, usuario, mensaje, max_pasos=6):
        self.grafo.invoke(turno_nuevo(usuario, mensaje, max_pasos), self.config)
        return self.estado()

    def retomar(self, **decision_humana):
        self.grafo.invoke(Command(resume=decision_humana), self.config)
        return self.estado()

    def estado(self):
        return self.grafo.get_state(self.config)


def respuesta(snapshot):
    return snapshot.values["mensajes"][-1]["contenido"]


def nodos(snapshot):
    return [p["nodo"] for p in snapshot.values["traza"]]


@pytest.fixture
def buscador(indices):
    from src.rag.busqueda import Buscador
    colecciones, emb = indices
    return Buscador(colecciones["seccion"], emb)


def ids_de(buscador, usuario, consulta):
    return [f["fragmento_id"] for f in buscar_documentos({"consulta": consulta, "usuario_id": usuario},
                                                         buscador=buscador)]


# ---------------------------------------------------------------------------
# Catálogo y prompt
# ---------------------------------------------------------------------------
def test_descripciones_iguales_al_contrato():
    contrato = " ".join((RAIZ / "docs" / "contrato_pe4.md").read_text("utf-8").split())
    for nombre, texto in DESCRIPCIONES.items():
        assert " ".join(texto.split()) in contrato, nombre


def test_listar_saca_los_parametros_de_contexto_y_marca_solo_lectura():
    herramientas = {h.nombre: h for h in ClienteFalso().listar()}
    assert set(herramientas) == {"consultar_empleado", "consultar_novedades", "registrar_novedad"}
    assert herramientas["consultar_empleado"].solo_lectura and herramientas["consultar_novedades"].solo_lectura
    assert not herramientas["registrar_novedad"].solo_lectura
    texto = catalogo_texto(list(herramientas.values()))
    for p in PARAMETROS_CONTEXTO:
        assert p not in texto
    assert "fecha AAAA-MM-DD" in texto and "fecha en formato AAAA-MM-DD" in texto


def test_el_prompt_trae_fecha_catalogo_y_no_el_id_del_usuario():
    a = Agente([responder("Hola, ¿en qué te ayudo con novedades o consultas de RRHH?")])
    s = a.iniciar("SUP-003", "Hola, ¿cómo estás?")
    prompt = a.proveedor.prompts[0]
    assert "jueves 2026-12-10" in prompt and "rol supervisor y sector montaje" in prompt
    for nombre in ("buscar_documentos", "consultar_empleado", "consultar_novedades", "registrar_novedad"):
        assert f"- {nombre} (" in prompt
    assert "SUP-003" not in prompt
    assert s.values["fin"] == "resuelta" and not requiere_humano(s.values)


# ---------------------------------------------------------------------------
# (1) y (2) consultas
# ---------------------------------------------------------------------------
def test_1_consulta_solo_con_buscar_documentos(buscador):
    consulta = "días de licencia por matrimonio"
    ids = ids_de(buscador, "SUP-003", consulta)
    assert ids
    a = Agente([usar(BUSCAR_DOCUMENTOS, consulta=consulta), responder("Son 10 días corridos.", [ids[0]])],
               buscador=buscador)
    s = a.iniciar("SUP-003", "¿Cuántos días de licencia por matrimonio tiene un operario?")
    assert nodos(s) == ["decidir", "ejecutar_herramienta", "decidir", "responder"]
    assert respuesta(s) == f"Son 10 días corridos.\n\nFuentes: {ids[0]}"
    assert s.values["fin"] == "resuelta" and not requiere_humano(s.values)
    assert a.cliente.llamadas == []                       # no tocó el sistema
    assert a.proveedor.llamadas == 2
    assert ids[0] in a.proveedor.prompts[1]               # el modelo vio el fragmento que cita


def test_1b_respuesta_sin_citas_despues_de_buscar_requiere_humano(buscador):
    a = Agente([usar(BUSCAR_DOCUMENTOS, consulta="licencia por mudanza"), responder("No lo encontré.")],
               buscador=buscador)
    s = a.iniciar("SUP-003", "¿Tengo licencia por mudanza?")
    assert s.values["fin"] == "resuelta" and requiere_humano(s.values)


def test_1c_cita_inventada_se_reintenta(buscador):
    consulta = "días de licencia por matrimonio"
    ids = ids_de(buscador, "SUP-003", consulta)
    a = Agente([usar(BUSCAR_DOCUMENTOS, consulta=consulta), responder("Son 10 días.", ["XXX-99#999"]),
                responder("Son 10 días.", [ids[0]])], buscador=buscador)
    s = a.iniciar("SUP-003", "¿Cuántos días de licencia por matrimonio?")
    decidir = [p for p in s.values["traza"] if p["nodo"] == "decidir"]
    assert decidir[-1]["intentos"] == 2 and s.values["decision"]["citas"] == [ids[0]]
    assert "XXX-99#999" in a.proveedor.prompts[2] and "citas" in a.proveedor.prompts[2]


def test_2_consulta_con_consultar_empleado_y_buscar_documentos(buscador):
    consulta = "vacaciones según antigüedad"
    ids = ids_de(buscador, "SUP-003", consulta)
    a = Agente([usar("consultar_empleado", legajo="1091"), usar(BUSCAR_DOCUMENTOS, consulta=consulta),
                responder("El 1091 tiene 14 días pendientes.", ids[:2])], buscador=buscador)
    s = a.iniciar("SUP-003", "¿Cuántos días de vacaciones le quedan al 1091 y cuántos le corresponden?")
    assert nodos(s) == ["decidir", "ejecutar_herramienta", "decidir", "ejecutar_herramienta", "decidir",
                        "responder"]
    assert a.cliente.llamadas == [("consultar_empleado", {"legajo": "1091", "usuario_id": "SUP-003"})]
    assert [r["herramienta"] for r in s.values["resultados"]] == ["consultar_empleado", BUSCAR_DOCUMENTOS]
    assert respuesta(s).endswith(f"Fuentes: {', '.join(ids[:2])}")
    assert '"dias_vacaciones_pendientes": 14' in a.proveedor.prompts[2]


# ---------------------------------------------------------------------------
# (3) escritura aprobada y (4) rechazada
# ---------------------------------------------------------------------------
def test_3_escritura_aprobada_se_detiene_retoma_y_escribe_una_vez():
    a = Agente([usar("consultar_empleado", legajo="1091"), usar("registrar_novedad", **HS_1091)], thread="pe4-c3")
    s = a.iniciar("SUP-003", "Cargale 4 HS extras al 50 % al 1091 por el sábado 5/12")

    # Pausa: el interrupt dejó la pendiente en el estado guardado
    assert s.next == ("pedir_aprobacion",)
    pendiente = s.values["pendiente_aprobacion"]
    assert s.interrupts[0].value == pendiente
    assert pendiente["herramienta"] == "registrar_novedad" and pendiente["pedido_por"] == "SUP-003"
    assert pendiente["aprobador_requerido"] == "analista_rrhh"
    assert pendiente["resumen"] == f"Registrar {RESUMEN_HS}"
    assert pendiente["argumentos"] == {"legajo": "1091", "tipo": "horas_extras_50", "fecha_desde": "2026-12-05",
                                       "cantidad": "4", "unidad": "HS", "tiene_adjunto": False,
                                       "usuario_id": "SUP-003", "thread_id": "pe4-c3"}
    assert a.cliente.escrituras() == []
    llamadas_modelo = a.proveedor.llamadas

    s = a.retomar(aprobar=True, aprobador_id="ANA-001")
    assert a.cliente.escrituras() == [("registrar_novedad", {**pendiente["argumentos"], "aprobado_por": "ANA-001"})]
    assert a.proveedor.llamadas == llamadas_modelo         # no volvió a decidir
    assert nodos(s)[-3:] == ["pedir_aprobacion", "ejecutar_herramienta", "responder"]
    assert respuesta(s) == f"Listo: registré {RESUMEN_HS} (id NOV-2026-0101), aprobada por ANA-001."
    assert s.values["fin"] == "resuelta" and s.next == ()
    assert s.values["pendiente_aprobacion"] is None and s.values["aprobacion"] is None


def test_4_escritura_rechazada_no_escribe_y_cuenta_el_motivo():
    a = Agente([usar("registrar_novedad", **HS_1091)])
    a.iniciar("SUP-003", "Cargale 4 HS extras al 50 % al 1091 por el sábado 5/12")
    s = a.retomar(aprobar=False, aprobador_id="JEF-001", motivo="El sábado 5/12 la planta no trabajó")
    assert a.cliente.llamadas == []
    assert s.values["fin"] == "rechazada" and s.values["pendiente_aprobacion"] is None
    assert respuesta(s) == (f"No registré {RESUMEN_HS}: JEF-001 la rechazó. "
                            "Motivo: El sábado 5/12 la planta no trabajó.")
    assert nodos(s) == ["decidir", "pedir_aprobacion", "responder"]


# ---------------------------------------------------------------------------
# (5) límite de pasos
# ---------------------------------------------------------------------------
def test_5_limite_de_pasos_con_lecturas():
    a = Agente([usar("consultar_empleado", legajo="1091")] * 6)
    s = a.iniciar("SUP-003", "Fijate todo del 1091", max_pasos=3)
    assert a.proveedor.llamadas == 3
    assert s.values["fin"] == "limite_pasos" and s.values["pasos"] == 3
    assert respuesta(s) == ("Llegué al máximo de 3 pasos sin resolver la consulta; la derivo a RRHH. "
                            "Alcancé a usar: consultar_empleado.")
    assert requiere_humano(s.values)
    assert nodos(s)[-2:] == ["decidir", "responder"] and s.values["traza"][-2]["fuente_tokens"] == "sin_modelo"


def test_5b_con_max_pasos_1_la_escritura_aprobada_se_registra():
    a = Agente([usar("registrar_novedad", **HS_1091)])
    s = a.iniciar("SUP-003", "Cargale 4 HS extras al 50 % al 1091 por el sábado 5/12", max_pasos=1)
    assert s.next == ("pedir_aprobacion",)
    s = a.retomar(aprobar=True, aprobador_id="ANA-001")
    assert len(a.cliente.escrituras()) == 1
    assert s.values["fin"] == "resuelta"
    assert respuesta(s).startswith(f"Listo: registré {RESUMEN_HS}")


# ---------------------------------------------------------------------------
# (6) retoma con SqliteSaver en otro grafo
# ---------------------------------------------------------------------------
def test_6_otro_grafo_retoma_el_mismo_thread_y_su_max_pasos(tmp_path):
    ruta = tmp_path / "checkpoints.db"
    cp1 = abrir_checkpointer(ruta)
    a1 = Agente([usar("consultar_empleado", legajo="1091"), usar("registrar_novedad", **HS_1091)],
                checkpointer=cp1, thread="pe4-c3")
    s1 = a1.iniciar("SUP-003", "Cargale 4 HS extras al 50 % al 1091 por el sábado 5/12", max_pasos=2)
    pendiente = s1.values["pendiente_aprobacion"]
    assert s1.next == ("pedir_aprobacion",) and s1.values["pasos"] == 2
    cp1.conn.close()
    del a1

    cp2 = abrir_checkpointer(ruta)
    a2 = Agente([], checkpointer=cp2, thread="pe4-c3")    # otro grafo, otro cliente, modelo sin guion
    previo = a2.estado()
    assert previo.next == ("pedir_aprobacion",)
    assert previo.values["pendiente_aprobacion"] == pendiente
    assert previo.values["max_pasos"] == 2 and previo.values["pasos"] == 2
    s2 = a2.retomar(aprobar=True, aprobador_id="ANA-001")
    assert a2.cliente.escrituras() == [("registrar_novedad", {**pendiente["argumentos"], "aprobado_por": "ANA-001"})]
    assert a2.proveedor.llamadas == 0
    assert s2.values["max_pasos"] == 2 and s2.values["pasos"] == 2
    assert respuesta(s2).startswith("Listo: registré")
    cp2.conn.close()


# ---------------------------------------------------------------------------
# (7) el modelo no elige el usuario
# ---------------------------------------------------------------------------
def test_7_usuario_id_en_argumentos_es_error_de_validacion_y_no_se_usa():
    a = Agente([usar("consultar_empleado", legajo="1083", usuario_id="JEF-001"),
                usar("consultar_empleado", legajo="1091"), responder("El 1091 es de montaje.")])
    s = a.iniciar("SUP-003", "¿De qué sector es el 1091?")
    assert a.cliente.llamadas == [("consultar_empleado", {"legajo": "1091", "usuario_id": "SUP-003"})]
    assert s.values["traza"][0]["intentos"] == 2
    assert "argumentos: no pongas usuario_id" in a.proveedor.prompts[1]


def test_7b_si_insiste_con_usuario_id_termina_en_error():
    malo = usar("registrar_novedad", **HS_1091, usuario_id="JEF-001")
    a = Agente([malo, malo])
    s = a.iniciar("SUP-003", "Cargale 4 HS extras al 50 % al 1091 por el sábado 5/12")
    assert a.cliente.llamadas == [] and s.values["pendiente_aprobacion"] is None
    assert s.values["fin"] == "error" and requiere_humano(s.values)
    assert respuesta(s).startswith("No pude completar la consulta (la decisión del modelo no cumple el contrato")
    assert respuesta(s).endswith("; la derivo a RRHH.")


def test_7c_argumentos_invalidos_para_la_herramienta():
    a = Agente([usar("registrar_novedad", legajo="1091", tipo="horas_extras_50", fecha_desde="2026-12-05",
                     cantidad=4, unidad="dias"),
                responder("¿Las 4 horas son al 50 % o al 100 %?")])
    s = a.iniciar("SUP-003", "Cargale 4 extras al 1091 el sábado")
    assert "unidad" in a.proveedor.prompts[1] and s.values["traza"][0]["intentos"] == 2
    assert s.values["fin"] == "resuelta" and a.cliente.llamadas == []


# ---------------------------------------------------------------------------
# (8) quién puede aprobar
# ---------------------------------------------------------------------------
def test_8_analista_no_aprueba_un_adelanto_de_150000():
    adelanto = {"legajo": "1091", "tipo": "adelanto", "fecha_desde": "2026-12-10", "cantidad": 150000, "unidad": "$"}
    a = Agente([usar("registrar_novedad", **adelanto)])
    s = a.iniciar("SUP-003", "Registrá un adelanto de $150.000 para el 1091 con fecha de hoy")
    assert s.values["pendiente_aprobacion"]["aprobador_requerido"] == "jefe_rrhh"
    s = a.retomar(aprobar=True, aprobador_id="ANA-001")
    assert a.cliente.llamadas == [] and s.values["fin"] == "rechazada"
    assert respuesta(s) == ("No registré un adelanto de $150.000 al legajo 1091 el 2026-12-10: "
                            "ANA-001 no puede aprobarla: hace falta jefe_rrhh.")


def test_8b_jefe_aprueba_lo_que_pide_analista():
    a = Agente([usar("registrar_novedad", **HS_1091)])
    s = a.iniciar("SUP-003", "Cargale 4 HS extras al 50 % al 1091 por el sábado 5/12")
    assert s.values["pendiente_aprobacion"]["aprobador_requerido"] == "analista_rrhh"
    s = a.retomar(aprobar=True, aprobador_id="JEF-001")
    assert [args["aprobado_por"] for _, args in a.cliente.escrituras()] == ["JEF-001"]
    assert respuesta(s).endswith("aprobada por JEF-001.")


def test_8c_nadie_aprueba_su_propio_pedido():
    a = Agente([usar("registrar_novedad", **HS_1091)])
    s = a.iniciar("ANA-001", "Cargale 4 HS extras al 50 % al 1091 por el sábado 5/12")
    assert s.values["pendiente_aprobacion"]["pedido_por"] == "ANA-001"
    s = a.retomar(aprobar=True, aprobador_id="ANA-001")
    assert a.cliente.llamadas == [] and s.values["fin"] == "rechazada"
    assert "ANA-001 no puede aprobarla: nadie aprueba su propio pedido." in respuesta(s)


@pytest.mark.parametrize("aprobador", ["SUP-001", "EMP-1091", "XYZ-999"])
def test_8d_supervisores_empleados_y_desconocidos_no_aprueban(aprobador):
    a = Agente([usar("registrar_novedad", **HS_1091)])
    a.iniciar("SUP-003", "Cargale 4 HS extras al 50 % al 1091 por el sábado 5/12")
    s = a.retomar(aprobar=True, aprobador_id=aprobador)
    assert a.cliente.llamadas == [] and s.values["fin"] == "rechazada"
    assert f"{aprobador} no puede aprobarla" in respuesta(s)


def test_8e_sin_marca_de_solo_lectura_tambien_pide_aprobacion():
    cliente = ClienteFalso(solo_lectura={"consultar_empleado": False, "consultar_novedades": True,
                                         "registrar_novedad": False})
    a = Agente([usar("consultar_empleado", legajo="1091")], cliente=cliente)
    s = a.iniciar("SUP-003", "¿De qué sector es el 1091?")
    assert s.next == ("pedir_aprobacion",) and cliente.llamadas == []


# ---------------------------------------------------------------------------
# (9) barrera dura
# ---------------------------------------------------------------------------
def test_9_escritura_sin_aprobacion_no_llega_al_cliente():
    a = Agente([])
    decision = {"accion": "usar_herramienta", "herramienta": "registrar_novedad",
                "argumentos": {**HS_1091, "cantidad": "4"}, "razon": "forzada", "respuesta": None, "citas": []}
    # Un estado como si decidir hubiera elegido escribir sin armar la pendiente: el ruteo va a ejecutar_herramienta
    a.grafo.update_state(a.config, {**turno_nuevo("SUP-003", "Cargale 4 HS al 1091", 6), "decision": decision,
                                    "pasos": 1}, as_node="decidir")
    assert a.estado().next == ("ejecutar_herramienta",)
    a.grafo.invoke(None, a.config)
    s = a.estado()
    assert a.cliente.llamadas == [] and a.proveedor.llamadas == 0
    assert s.values["fin"] == "error"
    assert respuesta(s) == ("No pude completar la consulta (registrar_novedad sin aprobación: no se ejecuta); "
                            "la derivo a RRHH.")


@pytest.mark.parametrize("pendiente, aprobacion", [
    (True, None),
    (True, {"aprobar": False, "aprobador_id": "ANA-001", "motivo": "no"}),
    (False, {"aprobar": True, "aprobador_id": "ANA-001", "motivo": None}),
])
def test_9b_barrera_en_el_nodo(pendiente, aprobacion):
    cliente = ClienteFalso()
    nodos_ = Nodos(cliente, ProveedorSimulado(), reloj)
    estado = {**turno_nuevo("SUP-003", "x", 6), "traza": [],
              "decision": {"accion": "usar_herramienta", "herramienta": "registrar_novedad", "argumentos": HS_1091},
              "pendiente_aprobacion": {"herramienta": "registrar_novedad", "argumentos": HS_1091,
                                       "pedido_por": "SUP-003", "aprobador_requerido": "analista_rrhh",
                                       "resumen": f"Registrar {RESUMEN_HS}"} if pendiente else None,
              "aprobacion": aprobacion}
    cambios = nodos_.ejecutar_herramienta(estado)
    assert cliente.llamadas == [] and cambios["fin"] == "error"


# ---------------------------------------------------------------------------
# (10) lectura que falla
# ---------------------------------------------------------------------------
def test_10_lectura_que_falla_vuelve_a_decidir_con_el_error():
    a = Agente([usar("consultar_empleado", legajo="9999"),
                responder("No encuentro el legajo 9999. ¿Me pasás el legajo correcto?")])
    s = a.iniciar("SUP-003", "Cargale 4 HS extras al 9999 por ayer")
    assert nodos(s) == ["decidir", "ejecutar_herramienta", "decidir", "responder"]
    assert s.values["resultados"][0] == {"tipo": "lectura", "herramienta": "consultar_empleado",
                                         "argumentos": {"legajo": "9999"},
                                         "error": "legajo: no existe el legajo 9999"}
    assert "ERROR: legajo: no existe el legajo 9999" in a.proveedor.prompts[1]
    assert s.values["fin"] == "resuelta"


def test_10b_escritura_aprobada_que_falla_termina_en_error():
    cliente = ClienteFalso(fallar={"registrar_novedad": "aprobado_por: sin permiso"})
    a = Agente([usar("registrar_novedad", **HS_1091)], cliente=cliente)
    a.iniciar("SUP-003", "Cargale 4 HS extras al 50 % al 1091 por el sábado 5/12")
    s = a.retomar(aprobar=True, aprobador_id="ANA-001")
    assert len(cliente.escrituras()) == 1 and s.values["fin"] == "error"
    assert "aprobado_por: sin permiso" in respuesta(s) and a.proveedor.llamadas == 1


# ---------------------------------------------------------------------------
# Métricas de decidir
# ---------------------------------------------------------------------------
def test_metricas_de_decidir_suman_los_dos_intentos():
    malo = usar("consultar_empleado", legajo="12")
    bueno = responder("¿Qué legajo querés consultar? Tiene que tener 4 dígitos.")
    a = Agente([malo, bueno])
    s = a.iniciar("SUP-003", "Consultame el legajo 12")
    paso = s.values["traza"][0]
    assert paso["intentos"] == 2 and paso["fuente_tokens"] == "estimado"
    esperado = sum(len(p) // 4 for p in a.proveedor.prompts)
    assert paso["tokens_entrada"] == esperado
    assert paso["tokens_salida"] == len(malo) // 4 + len(bueno) // 4
    assert s.values["traza"][-1]["nodo"] == "responder" and s.values["traza"][-1]["fuente_tokens"] == "sin_modelo"
