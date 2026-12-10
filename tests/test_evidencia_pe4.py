"""
Demo de las 5 conversaciones y PDF de la PE4, sin agente ni clave: se reemplaza la API (src/agente/api.py) por
Turnos de ejemplo. Los resultados van a una carpeta temporal.
"""
import json
import re
from pathlib import Path

import pytest
from pypdf import PdfReader

from scripts import demo_agente as demo
from scripts import evidencia_pe4 as evidencia
from scripts import generar_pdf_pe4 as pdf
from src.agente.modelos import PasoTraza, PendienteAprobacion, Turno

RAIZ = Path(__file__).resolve().parents[1]
CONVERSACIONES = demo.cargar_conversaciones()

MERMAID = """---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	decidir(decidir)
	ejecutar_herramienta(ejecutar_herramienta)
	pedir_aprobacion(pedir_aprobacion)
	responder(responder)
	__end__([<p>__end__</p>]):::last
	__start__ --> decidir;
	decidir -.-> ejecutar_herramienta;
	decidir -.-> pedir_aprobacion;
	decidir -.-> responder;
	ejecutar_herramienta -.-> decidir;
	ejecutar_herramienta -.-> responder;
	pedir_aprobacion -.-> ejecutar_herramienta;
	pedir_aprobacion -.-> responder;
	responder --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
"""


# ---------------------------------------------------------------- una API de agente de mentira
def paso(n, nodo, proveedor, herramienta=None, argumentos=None, resultado="ok"):
    modelo = nodo == "decidir"
    return PasoTraza(n=n, nodo=nodo, herramienta=herramienta, argumentos=argumentos, resultado=resultado,
                     intentos=1 if modelo else 0, tokens_entrada=900 if modelo else 0,
                     tokens_salida=80 if modelo else 0, costo_usd=0.0013 if modelo else 0.0,
                     ms=1200 if modelo else 15,
                     fuente_tokens=("usage" if proveedor == "xai" else "estimado") if modelo else "sin_modelo")


def turno(thread_id, traza, proveedor, fin=None, respuesta=None, pendiente=None, requiere=False):
    return Turno(thread_id=thread_id, situacion="esperando_aprobacion" if pendiente else "terminada",
                 pendiente=pendiente, respuesta=respuesta, fin=fin, requiere_humano=requiere,
                 traza=traza, proveedor=proveedor)


class AgenteDeEjemplo:
    def __init__(self, proveedor="xai"):
        self.proveedor = proveedor
        self.pendientes: dict[str, PendienteAprobacion] = {}
        self.previas: dict[str, list] = {}
        self.reanudados: list[str] = []

    def _lectura(self, herramienta, argumentos, desde=1):
        p = self.proveedor
        return [paso(desde, "decidir", p, herramienta, argumentos, "usar_herramienta"),
                paso(desde + 1, "ejecutar_herramienta", p, herramienta, argumentos,
                     "resultado de la herramienta, bastante largo para que haya que recortarlo " * 2)]

    def _escritura(self, tid, usuario, argumentos, aprobador, resumen):
        argumentos = {**argumentos, "usuario_id": usuario, "thread_id": tid}
        traza = self._lectura("consultar_empleado", {"legajo": argumentos["legajo"]})
        traza.append(paso(3, "decidir", self.proveedor, "registrar_novedad", argumentos, "pide aprobación"))
        self.previas[tid] = traza
        self.pendientes[tid] = PendienteAprobacion(herramienta="registrar_novedad", argumentos=argumentos,
                                                   pedido_por=usuario, aprobador_requerido=aprobador, resumen=resumen)
        return turno(tid, traza, self.proveedor, pendiente=self.pendientes[tid])

    def iniciar(self, usuario_id, mensaje, thread_id, *, max_pasos=None):
        p = self.proveedor
        if thread_id == "pe4-c3":
            return self._escritura(thread_id, usuario_id,
                                   {"legajo": "1091", "tipo": "horas_extras_50", "fecha_desde": "2026-12-05",
                                    "cantidad": "4", "unidad": "HS"}, "analista_rrhh",
                                   "Registrar 4 HS extras al 50 % al legajo 1091 el 2026-12-05")
        if thread_id == "pe4-c4":
            return self._escritura(thread_id, usuario_id,
                                   {"legajo": "1083", "tipo": "adelanto", "fecha_desde": "2026-12-10",
                                    "cantidad": "150000", "unidad": "$"}, "jefe_rrhh",
                                   "Registrar un adelanto de $150.000 al legajo 1083 el 2026-12-10")
        if thread_id == "pe4-c5":
            traza = self._lectura("consultar_novedades", {"legajo": "1091"})
            traza += self._lectura("consultar_novedades", {"legajo": "1083"}, desde=3)
            traza.append(paso(5, "responder", p, resultado="límite de pasos"))
            return turno(thread_id, traza, p, fin="limite_pasos", requiere=True,
                         respuesta="Llegué al máximo de 2 pasos sin resolver la consulta; la derivo a RRHH.")
        traza = self._lectura("buscar_documentos", {"consulta": mensaje})
        traza += [paso(3, "decidir", p, resultado="responder"), paso(4, "responder", p, resultado="resuelta")]
        return turno(thread_id, traza, p, fin="resuelta",
                     respuesta="Respuesta de ejemplo con sus fuentes. Fuentes: PRO-02#001")

    def reanudar(self, thread_id, decision):
        p = self.proveedor
        self.reanudados.append(thread_id)
        pendiente = self.pendientes.pop(thread_id)
        traza = self.previas[thread_id] + [paso(4, "pedir_aprobacion", p, "registrar_novedad",
                                                resultado="decisión humana")]
        if decision.aprobar:
            traza.append(paso(5, "ejecutar_herramienta", p, "registrar_novedad", pendiente.argumentos, "cargada"))
            traza.append(paso(6, "responder", p))
            return turno(thread_id, traza, p, fin="resuelta",
                         respuesta=f"Listo: registré {pendiente.resumen} (id NOV-2026-0016), aprobada por "
                                   f"{decision.aprobador_id}.")
        traza.append(paso(5, "responder", p))
        return turno(thread_id, traza, p, fin="rechazada",
                     respuesta=f"No registré {pendiente.resumen}: {decision.aprobador_id} la rechazó. Motivo: "
                               f"{decision.motivo}.")

    def estado(self, thread_id):
        pendiente = self.pendientes.get(thread_id)
        return {"usuario": "SUP-003", "pasos": 2, "max_pasos": 6,
                "pendiente_aprobacion": pendiente.model_dump(mode="json") if pendiente else None,
                "mensajes": [{"rol": "usuario", "contenido": "x"}] * 3, "traza": [{}] * 3}


def preparar(monkeypatch, tmp_path, proveedor="xai", respuestas=()):
    agente = AgenteDeEjemplo(proveedor)
    for nombre in ("iniciar", "reanudar", "estado"):
        monkeypatch.setattr(demo.api, nombre, getattr(agente, nombre))
    monkeypatch.setattr(demo, "RES", tmp_path / "pe4")
    monkeypatch.setattr(demo, "contar_novedades", lambda legajo: 2)
    # preparar_entorno cambia os.environ: se restaura al terminar cada test
    for variable in ("PROVEEDOR_LLM", "EMBEDDINGS", "SIMULAR", "INDICE_DIR", "MAX_PASOS_AGENTE"):
        monkeypatch.setenv(variable, "")
    monkeypatch.setenv("RUTA_CHECKPOINTS", str(tmp_path / "checkpoints.db"))
    cola = iter(respuestas)

    def entrada(_texto=""):
        try:
            return next(cola)
        except StopIteration:
            raise EOFError from None

    monkeypatch.setattr("builtins.input", entrada)
    return agente


# c4 rechaza JEF-001 (la demo corre c1, c2, c4, c5 y después c3, que corta en la pausa); c3 aprueba ANA-001
PERSONA = ["n", "JEF-001", "supera lo autorizado", "s", "ANA-001"]


def correr_las_5(monkeypatch, tmp_path, proveedor="xai", sin_modelo=False):
    agente = preparar(monkeypatch, tmp_path, proveedor, [] if sin_modelo else PERSONA)
    extra = ["--sin-modelo"] if sin_modelo else []
    assert demo.main(extra) == 0
    assert demo.main(["--solo", "c3", "--retomar", *extra]) == 0
    return agente


def docs_de_ejemplo(tmp_path) -> Path:
    """Bitácora con los 3 pedidos reales del plan y decisiones de media página: el caso largo para las 3 páginas."""
    plan = (RAIZ / "docs" / "plan_pe4.md").read_text("utf-8")
    pedidos = [re.search(rf"### {i} · .*?\n```\n(.*?)\n```", plan, re.S).group(1) for i in ("A1", "A2", "A3")]
    decisiones = plan.split("## Decisiones y trade-offs", 1)[1].split("\n", 1)[1].split("## Riesgos")[0]
    docs = tmp_path / "docs"
    docs.mkdir(exist_ok=True)
    (docs / "bitacora_pe4.md").write_text(
        "# PE4 · Bitácora\n\n## 3 prompts del servidor MCP\n\n"
        + "".join(f"### Prompt {i}\n```\n{p}\n```\n" for i, p in enumerate(pedidos, start=1))
        + "\n## 1 error detectado y corregido\n\n- **Qué pasó:** ejemplo.\n", encoding="utf-8")
    (docs / "decisiones_pe4.md").write_text("# PE4 · Decisiones\n\n" + decisiones, encoding="utf-8")
    (docs / "ajustes_pe3.md").write_text((RAIZ / "docs" / "ajustes_pe3.md").read_text("utf-8"), encoding="utf-8")
    return docs


def generar(tmp_path):
    res = tmp_path / "pe4"
    cliente = ["$ python scripts/cliente_mcp.py"]
    for nombre in ("consultar_empleado", "consultar_novedades", "registrar_novedad"):
        cliente += [f"- {nombre}: " + "descripción larga de la herramienta " * 12]
        cliente += [f"    parametro_{i}: string (descripción del parámetro)" for i in range(12)]
    cliente += ["consultar_empleado(legajo=1091) con SUP-003 -> montaje", "... con SUP-001 -> sin permiso"]
    (res / "cliente_mcp.txt").write_text("\n".join(cliente), encoding="utf-8")
    mmd = tmp_path / "grafo_agente.mmd"
    mmd.write_text(MERMAID, encoding="utf-8")
    salida = tmp_path / "pe4.pdf"
    codigo = pdf.main(["--resultados", str(res), "--docs", str(docs_de_ejemplo(tmp_path)), "--mermaid", str(mmd),
                       "--salida", str(salida)])
    return codigo, salida


def paginas(ruta: Path) -> list[str]:
    return [p.extract_text().replace("\xa0", " ") for p in PdfReader(str(ruta)).pages]


def sin_espacios(texto: str) -> str:
    return re.sub(r"\s+", "", texto)


def traza(tmp_path, cid: str) -> dict:
    return json.loads((tmp_path / "pe4" / "trazas" / f"{cid}.json").read_text("utf-8"))


# ---------------------------------------------------------------- conversaciones
def test_las_5_conversaciones():
    assert [c["id"] for c in CONVERSACIONES] == ["c1", "c2", "c3", "c4", "c5"]
    assert [c["tipo"] for c in CONVERSACIONES] == ["consulta", "consulta", "aprobada_retomada", "rechazada", "limite"]
    claves = {"id", "tipo", "usuario", "thread_id", "mensaje", "max_pasos", "retomar_en_otro_proceso",
              "guion_aprobacion", "esperado"}
    assert all(set(c) == claves and c["thread_id"] == f"pe4-{c['id']}" for c in CONVERSACIONES)
    assert [c["id"] for c in CONVERSACIONES if c["retomar_en_otro_proceso"]] == ["c3"]
    assert CONVERSACIONES[4]["max_pasos"] == 2


# ---------------------------------------------------------------- demo
def test_c3_queda_en_pausa_sin_reanudar_y_guarda_el_estado(monkeypatch, tmp_path):
    agente = preparar(monkeypatch, tmp_path)
    assert demo.main(["--solo", "c3"]) == 0
    assert agente.reanudados == []
    estado = json.loads((tmp_path / "pe4" / "trazas" / "c3_estado_en_pausa.json").read_text("utf-8"))
    assert estado["pendiente_aprobacion"]["herramienta"] == "registrar_novedad"
    assert traza(tmp_path, "c3")["turno"]["situacion"] == "esperando_aprobacion"
    assert "--solo c3 --retomar" in (tmp_path / "pe4" / "trazas" / "c3_terminal_pausa.txt").read_text("utf-8")


def test_demo_completa_con_aprobaciones_de_una_persona(monkeypatch, tmp_path):
    agente = correr_las_5(monkeypatch, tmp_path)
    assert agente.reanudados == ["pe4-c4", "pe4-c3"]
    c3, c4 = traza(tmp_path, "c3"), traza(tmp_path, "c4")
    assert c3["decision_humana"] == {"origen": "persona", "aprobar": True, "aprobador_id": "ANA-001", "motivo": None}
    assert c4["decision_humana"]["motivo"] == "supera lo autorizado" and c4["turno"]["fin"] == "rechazada"
    assert c4["novedades_legajo"] == {"legajo": "1083", "antes": 2, "despues": 2}
    assert traza(tmp_path, "c5")["turno"]["fin"] == "limite_pasos"
    resumen = (tmp_path / "pe4" / "conversaciones.md").read_text("utf-8")
    assert all(f"| c{i} |" in resumen for i in range(1, 6))
    assert "| 2 / 2 |" in resumen and "BORRADOR" not in resumen
    assert "| c4 | 1083 | 2 | 2 | novedades |" in resumen


def test_sin_persona_en_la_terminal_no_se_aprueba_nada(monkeypatch, tmp_path):
    agente = preparar(monkeypatch, tmp_path)       # input() devuelve EOF
    assert demo.main(["--solo", "c4"]) == 1
    assert agente.reanudados == []
    assert traza(tmp_path, "c4")["turno"]["situacion"] == "esperando_aprobacion"


def test_si_una_rechazada_escribe_la_demo_falla(monkeypatch, tmp_path):
    preparar(monkeypatch, tmp_path, respuestas=["n", "JEF-001", "no corresponde"])
    cantidades = iter([2, 3])
    monkeypatch.setattr(demo, "contar_novedades", lambda legajo: next(cantidades))
    assert demo.main(["--solo", "c4"]) == 1


def test_olvidar_hilos_borra_solo_los_de_la_demo(monkeypatch, tmp_path):
    from typing import TypedDict

    from langgraph.checkpoint.sqlite import SqliteSaver
    from langgraph.graph import END, START, StateGraph

    class Estado(TypedDict):
        x: int

    def hilo(tid):
        return {"configurable": {"thread_id": tid}}

    ruta = tmp_path / "checkpoints.db"
    monkeypatch.setenv("RUTA_CHECKPOINTS", str(ruta))
    grafo = StateGraph(Estado)
    grafo.add_node("a", lambda estado: {"x": estado["x"] + 1})
    grafo.add_edge(START, "a")
    grafo.add_edge("a", END)
    with SqliteSaver.from_conn_string(str(ruta)) as saver:
        for tid in ("pe4-c1", "hilo-ajeno"):
            grafo.compile(checkpointer=saver).invoke({"x": 1}, hilo(tid))
    demo.olvidar_hilos(["pe4-c1"])
    with SqliteSaver.from_conn_string(str(ruta)) as saver:
        assert saver.get_tuple(hilo("pe4-c1")) is None
        assert saver.get_tuple(hilo("hilo-ajeno")) is not None


def test_sin_modelo_usa_el_guion_y_lo_dice(monkeypatch, tmp_path):
    correr_las_5(monkeypatch, tmp_path, "simulado", sin_modelo=True)
    assert traza(tmp_path, "c3")["decision_humana"]["origen"] == "guion"
    assert "guion, no una persona" in (tmp_path / "pe4" / "conversaciones.md").read_text("utf-8")
    retoma = (tmp_path / "pe4" / "trazas" / "c3_terminal_retoma.txt").read_text("utf-8")
    assert "decisión del GUION, no de una persona" in retoma


def test_sin_modelo_no_pisa_una_corrida_real(monkeypatch, tmp_path):
    correr_las_5(monkeypatch, tmp_path)
    antes = traza(tmp_path, "c1")
    assert demo.main(["--sin-modelo"]) == 1
    assert evidencia.main(["--sin-modelo"]) == 1
    assert traza(tmp_path, "c1") == antes


def test_evidencia_en_orden():
    comandos = [" ".join(c) for _, c in evidencia.pasos(sin_modelo=True)]
    esperado = ["src.rag.ingesta", "src.sistema.semilla", "cliente_mcp.py", "demo_agente.py --sin-modelo",
                "--solo c3 --retomar --sin-modelo", "src.agente.grafo --mermaid", "generar_pdf_pe4.py"]
    assert len(comandos) == len(esperado) and all(e in c for e, c in zip(esperado, comandos))


# ---------------------------------------------------------------- PDF
def test_pdf_real_hasta_3_paginas_sin_marca(monkeypatch, tmp_path):
    correr_las_5(monkeypatch, tmp_path)
    codigo, salida = generar(tmp_path)
    hojas = paginas(salida)
    texto = "\n".join(hojas)
    assert codigo == 0 and 2 <= len(hojas) <= 3
    assert "BORRADOR" not in texto
    assert "\u25a0" not in texto          # una tabulación del Mermaid sale como cuadro negro
    plano = sin_espacios(texto)
    for c in CONVERSACIONES:
        assert f"thread_id {c['thread_id']}" in texto
        assert sin_espacios(c["mensaje"]) in plano
    for linea in MERMAID.splitlines():
        assert sin_espacios(linea) in plano, linea
    for seccion in ("Qué se construyó", "El grafo", "Las 5 conversaciones", "Script cliente", "Conversación retomada",
                    "Bitácora del asistente", "Decisiones y trade-offs", "Ajustes por la devolución de la PE3"):
        assert seccion in texto
    assert "etiqueta pe4" in texto and "github.com/claudio-apparicio/fde-novedades-rrhh" in texto
    posiciones = [texto.index(s) for s in ("El grafo", "Script cliente", "Conversación retomada",
                                           "Bitácora del asistente", "Ajustes por la devolución")]
    assert posiciones == sorted(posiciones)


def test_pdf_simulado_lleva_borrador_en_cada_pagina(monkeypatch, tmp_path, capsys):
    correr_las_5(monkeypatch, tmp_path, "simulado", sin_modelo=True)
    codigo, salida = generar(tmp_path)
    hojas = paginas(salida)
    assert codigo == 0 and len(hojas) <= 3
    assert all("BORRADOR · DATOS SIMULADOS" in h for h in hojas)
    assert "BORRADOR" in capsys.readouterr().out


def test_pdf_no_se_genera_si_falta_retomar(monkeypatch, tmp_path, capsys):
    preparar(monkeypatch, tmp_path, respuestas=["n", "JEF-001", "no"])
    assert demo.main([]) == 0
    codigo, salida = generar(tmp_path)
    assert codigo == 1 and not salida.exists()
    assert "retomar c3" in capsys.readouterr().out


# ---------------------------------------------------------------- ajustes de la PE3
def celdas(texto: str, empieza: str) -> list[str]:
    fila = next(ln for ln in texto.splitlines() if ln.startswith(empieza))
    return [c.strip().strip("*") for c in fila.strip("|").split("|")]


def test_los_numeros_de_ajustes_coinciden_con_las_metricas():
    ajustes = (RAIZ / "docs" / "ajustes_pe3.md").read_text("utf-8")
    metricas = (RAIZ / "resultados" / "pe3" / "metricas_pe3.md").read_text("utf-8")

    hibrida = celdas(metricas, "| **seccion** |")           # fragmentado, n.º, búsqueda, hit@1, @3, @5, MRR
    esperado = " · ".join([*hibrida[3:6], hibrida[6].replace(".", ",")])
    assert celdas(ajustes, "| A. Recuperación")[2].startswith(esperado)
    n = hibrida[3].split("/")[1]
    assert f"(n = {n})" in celdas(ajustes, "| A. Recuperación")[0] and f"## A. Recuperación · n = {n}" in metricas

    resultados = celdas(metricas, "| Resultados de búsqueda")       # dónde, casos, fugas, revisados, cobertura
    prompt = celdas(metricas, "| Prompt enviado al modelo")
    cobertura = resultados[4].split(" de ")[0]
    assert (f"{resultados[2]} fragmentos no permitidos en {resultados[3]} revisados (cobertura {cobertura})"
            in ajustes)
    assert f"{prompt[2]} fragmentos no permitidos en {prompt[3]} enviados" in ajustes
    assert f"{resultados[2]} de {resultados[3]} y {prompt[2]} de {prompt[3]}" in ajustes

    correcta = celdas(metricas, "| Derivación correcta")[2]
    sin_fuentes = celdas(metricas, "| Sin fuentes")[2]
    indebida = celdas(metricas, "| Derivación indebida")[2]          # "1/6 (P04)"
    assert f"| {correcta} · {sin_fuentes} |" in ajustes and f"aparte ({sin_fuentes})" in ajustes
    assert f"| {indebida.rstrip(')')}, caso conocido) |" in ajustes
