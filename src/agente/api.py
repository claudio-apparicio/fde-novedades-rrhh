"""
API pública del agente (docs/contrato_pe4.md). Acá están solo las firmas: la implementación es el paso B2.
"""
from __future__ import annotations

from .modelos import DecisionHumana, ErrorAgente, Turno

__all__ = ["ErrorAgente", "iniciar", "reanudar", "estado"]

PENDIENTE = "se implementa en el paso B2 de la PE4"


def iniciar(usuario_id: str, mensaje: str, thread_id: str, *, max_pasos: int | None = None) -> Turno:
    """
    Arranca un turno. Termina con respuesta o queda esperando una aprobación.
    ErrorAgente si el hilo es de otro usuario o tiene una aprobación pendiente.
    """
    raise NotImplementedError(PENDIENTE)


def reanudar(thread_id: str, decision: DecisionHumana) -> Turno:
    """
    Retoma, con la decisión de una persona, un turno que quedó esperando aprobación.
    ErrorAgente si no hay una aprobación pendiente.
    """
    raise NotImplementedError(PENDIENTE)


def estado(thread_id: str) -> dict:
    """Lo que guardó el checkpointer para ese hilo (para mostrar la retoma)."""
    raise NotImplementedError(PENDIENTE)
