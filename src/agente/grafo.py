"""
Grafo del agente (docs/contrato_pe4.md, "Nodos y flujo").

    START → decidir
    decidir → ejecutar_herramienta | pedir_aprobacion | responder
    ejecutar_herramienta → decidir | responder
    pedir_aprobacion → ejecutar_herramienta | responder
    responder → END

El ruteo lo decide el estado que dejó cada nodo (fin, pendiente_aprobacion), nunca el modelo directamente.
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Optional

from langgraph.graph import END, START, StateGraph

from ..proveedores import Proveedor, crear_proveedor_desde_entorno
from ..rag.busqueda import Buscador
from .estado import EstadoAgente
from .herramientas import ClienteHerramientas
from .nodos import DECIDIR, EJECUTAR_HERRAMIENTA, PEDIR_APROBACION, RESPONDER, Nodos, Reloj

RAIZ = Path(__file__).resolve().parents[2]
RUTA_CHECKPOINTS_POR_DEFECTO = RAIZ / "datos" / "checkpoints_agente.db"
MAX_PASOS_POR_DEFECTO = 6


def ruta_checkpoints() -> Path:
    return Path(os.getenv("RUTA_CHECKPOINTS", "").strip() or RUTA_CHECKPOINTS_POR_DEFECTO)


def max_pasos_por_defecto() -> int:
    return int(os.getenv("MAX_PASOS_AGENTE", "").strip() or MAX_PASOS_POR_DEFECTO)


def abrir_checkpointer(ruta: Optional[Path] = None):
    """SqliteSaver sobre RUTA_CHECKPOINTS (o la ruta dada): el hilo se puede retomar desde otro proceso."""
    from langgraph.checkpoint.sqlite import SqliteSaver
    ruta = Path(ruta or ruta_checkpoints())
    ruta.parent.mkdir(parents=True, exist_ok=True)
    return SqliteSaver(sqlite3.connect(str(ruta), check_same_thread=False))


def _despues_de_decidir(estado: EstadoAgente) -> str:
    if estado.get("fin"):
        return RESPONDER
    if estado.get("pendiente_aprobacion"):
        return PEDIR_APROBACION
    return EJECUTAR_HERRAMIENTA


def _despues_de_ejecutar(estado: EstadoAgente) -> str:
    return RESPONDER if estado.get("fin") else DECIDIR


def _despues_de_aprobar(estado: EstadoAgente) -> str:
    return RESPONDER if estado.get("fin") else EJECUTAR_HERRAMIENTA


def construir_grafo(cliente: ClienteHerramientas, checkpointer, reloj: Optional[Reloj] = None, *,
                    proveedor: Optional[Proveedor] = None, buscador: Optional[Buscador] = None):
    """
    cliente: herramientas MCP (ClienteFalso en los tests). checkpointer: SqliteSaver (abrir_checkpointer) o
    InMemorySaver. reloj: devuelve la fecha y hora de hoy (por defecto, la actual en America/Buenos_Aires).
    proveedor y buscador se inyectan en los tests; por defecto, crear_proveedor_desde_entorno() y el índice de la PE3.
    """
    nodos = Nodos(cliente, proveedor or crear_proveedor_desde_entorno(), reloj, buscador)
    g = StateGraph(EstadoAgente)
    g.add_node(DECIDIR, nodos.decidir)
    g.add_node(EJECUTAR_HERRAMIENTA, nodos.ejecutar_herramienta)
    g.add_node(PEDIR_APROBACION, nodos.pedir_aprobacion)
    g.add_node(RESPONDER, nodos.responder)
    g.add_edge(START, DECIDIR)
    g.add_conditional_edges(DECIDIR, _despues_de_decidir, [EJECUTAR_HERRAMIENTA, PEDIR_APROBACION, RESPONDER])
    g.add_conditional_edges(EJECUTAR_HERRAMIENTA, _despues_de_ejecutar, [DECIDIR, RESPONDER])
    g.add_conditional_edges(PEDIR_APROBACION, _despues_de_aprobar, [EJECUTAR_HERRAMIENTA, RESPONDER])
    g.add_edge(RESPONDER, END)
    return g.compile(checkpointer=checkpointer)
