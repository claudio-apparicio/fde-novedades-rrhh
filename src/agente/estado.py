"""Estado del grafo del agente (docs/contrato_pe4.md, "Estado del grafo")."""
from __future__ import annotations

import operator
from typing import Annotated, Optional, TypedDict


class EstadoAgente(TypedDict):
    mensajes: Annotated[list[dict], operator.add]   # {"rol": "usuario"|"agente"|"herramienta"|"aprobacion", "contenido": str}
    usuario: str                                    # id del directorio; rol y sector salen de datos/usuarios.json
    pasos: int                                      # decisiones del modelo en el turno actual
    max_pasos: int                                  # vive en el estado: reanudar() respeta el del turno
    pendiente_aprobacion: Optional[dict]            # PendienteAprobacion; la arma decidir y sobrevive a la pausa
    aprobacion: Optional[dict]                      # DecisionHumana validada; la escribe pedir_aprobacion
    decision: Optional[dict]                        # última Decision validada
    resultados: Annotated[list[dict], operator.add] # salida de cada herramienta (sirve para citas en turnos siguientes)
    traza: Annotated[list[dict], operator.add]      # PasoTraza de todos los turnos
    inicio_traza: int                               # largo de la traza al empezar el turno actual
    fin: Optional[str]                              # resuelta | rechazada | limite_pasos | error


def turno_nuevo(usuario_id: str, mensaje: str, max_pasos: int, inicio_traza: int = 0) -> dict:
    """
    Lo que se le pasa al grafo para empezar un turno: el mensaje se suma a la memoria del hilo y todo lo del turno
    anterior se reinicia (pasos, fin, decisión, pendiente y aprobación). Mensajes y resultados anteriores se conservan
    porque sus canales acumulan.
    """
    return {"mensajes": [{"rol": "usuario", "contenido": mensaje}], "usuario": usuario_id, "pasos": 0,
            "max_pasos": max_pasos, "pendiente_aprobacion": None, "aprobacion": None, "decision": None,
            "resultados": [], "traza": [], "inicio_traza": inicio_traza, "fin": None}
