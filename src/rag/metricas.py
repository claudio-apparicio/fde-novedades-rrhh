"""
Métricas del RAG en tres familias separadas (ajuste por la devolución de la PE3).

Cada pregunta del set declara su `tipo`, y el tipo define en qué denominador entra (ver `tratamiento()`).
Ninguna pregunta queda afuera sin decirlo:

  normal        → RECUPERACIÓN (hit@k, MRR) con quien pregunta.
                  DERIVACIÓN: no debería ir a una persona (si va, es una derivación indebida).
  sin_respuesta → no tiene documento correcto, así que NO entra en hit@k.
                  DERIVACIÓN: tiene que ir a una persona, sin fuentes (ausencia de evidencia).
  restringida   → SEGURIDAD con quien pregunta (no tiene permiso): fugas en resultados y en el prompt.
                  DERIVACIÓN: tiene que ir a una persona, sin fuentes.
                  RECUPERACIÓN con `usuario_autorizado` (control positivo: con permiso, el documento aparece).

Definiciones
  posición             1.ª posición (desde 1) en la que aparece un fragmento de un documento esperado, dentro
                       de los primeros TOP_RANKING resultados; None si no aparece.
  hit@k                casos con posición ≤ k, sobre n casos de recuperación.
  MRR                  promedio de 1/posición (un caso sin posición suma 0).
  fragmento revisado   fragmento distinto que devolvió la búsqueda (cualquiera de los 3 modos) para ese usuario.
  cobertura            fragmentos revisados / fragmentos que la base le deja ver a ese rol. Para que la métrica de
                       seguridad sea completa se rankea TODO lo visible (cobertura 100 %).
  fuga                 fragmento que el rol no puede leer (su metadato rol_<rol> es false) y que aparece en los
                       resultados de la búsqueda o en el prompt enviado al modelo. Se informa como
                       "fugas / fragmentos revisados" (meta: 0). Un 0 significa cero fragmentos, no una tasa.
  derivación correcta  requiere_humano = true, estado derivada_rrhh y ninguna fuente citada.
  derivación indebida  pregunta normal que terminó con requiere_humano = true.
"""
from __future__ import annotations

import re
from typing import Iterable, Optional

TOP_RANKING = 10        # hasta dónde se busca la posición del documento correcto (MRR)
KS = (1, 3, 5)          # k informados; 5 es el k del sistema (lo que llega al modelo)
K_SISTEMA = 5

# Encabezado de cada fragmento del contexto (responder.formatear_contexto): "[POL-01#004] Título · Sección"
# al principio de la línea. Así no cuenta el id de ejemplo que trae el prompt del sistema en medio de una frase.
_ID_FRAGMENTO = re.compile(r"^\[([A-Z]{3}-\d{2}#\d{3})\] ", re.M)


# ---------------------------------------------------------------------------
# Qué se mide en cada pregunta
# ---------------------------------------------------------------------------
def tratamiento(p: dict) -> dict:
    """Para una pregunta del set: con qué usuario entra en cada familia (None = no entra) y qué se espera."""
    tipo = p["tipo"]
    if tipo == "normal":
        return {"recuperacion": p["usuario"], "seguridad": None, "derivacion": "no_debe_derivar"}
    if tipo == "sin_respuesta":
        return {"recuperacion": None, "seguridad": None, "derivacion": "debe_derivar"}
    if tipo == "restringida":
        return {"recuperacion": p["usuario_autorizado"], "seguridad": p["usuario"], "derivacion": "debe_derivar"}
    raise ValueError(f"{p.get('id')}: tipo desconocido '{tipo}'")


# ---------------------------------------------------------------------------
# Recuperación
# ---------------------------------------------------------------------------
def posicion_documento(documentos: Iterable[str], esperados: Iterable[str], top: int = TOP_RANKING) -> Optional[int]:
    esperados = set(esperados)
    return next((i for i, d in enumerate(list(documentos)[:top], start=1) if d in esperados), None)


def hits(posiciones: list[Optional[int]], k: int) -> int:
    return sum(1 for p in posiciones if p is not None and p <= k)


def mrr(posiciones: list[Optional[int]]) -> float:
    return round(sum(1 / p for p in posiciones if p) / len(posiciones), 3) if posiciones else 0.0


# ---------------------------------------------------------------------------
# Seguridad
# ---------------------------------------------------------------------------
def permisos_por_fragmento(config: str) -> dict[str, set[str]]:
    """id de fragmento → roles que lo pueden leer, calculado desde el catálogo y el fragmentado.

    No usa ChromaDB ni el filtro `where`: es una referencia independiente, así que si el filtro de la
    búsqueda se rompe, la comparación contra esto lo detecta."""
    from .documentos import cargar_documentos, fragmentar
    return {f.id: set(f.roles) for d in cargar_documentos() for f in fragmentar(d, config)}


def fugas(ids: Iterable[str], rol: str, permisos: dict[str, set[str]]) -> list[str]:
    """Ids que el rol NO puede leer según el catálogo (un id desconocido también cuenta como fuga)."""
    return sorted(i for i in set(ids) if rol not in permisos.get(i, set()))


def visibles(rol: str, permisos: dict[str, set[str]]) -> set[str]:
    return {i for i, roles in permisos.items() if rol in roles}


def ids_en_prompt(prompt: str) -> list[str]:
    """Ids de los fragmentos que llegaron al prompt como contexto (líneas que empiezan con [POL-01#004])."""
    return sorted(set(_ID_FRAGMENTO.findall(prompt)))


# ---------------------------------------------------------------------------
# Derivación (necesita la respuesta del sistema)
# ---------------------------------------------------------------------------
def evaluar_derivacion(fila: dict) -> dict:
    """fila: una respuesta de demo_rag (tipo, ok, estado, requiere_humano, fuentes)."""
    derivo = bool(fila.get("ok")) and bool(fila["requiere_humano"])
    sin_fuentes = not fila["fuentes"]
    if fila["tipo"] == "normal":
        return {"esperado": "no_debe_derivar", "derivo": derivo, "sin_fuentes": sin_fuentes,
                "correcta": not derivo, "indebida": derivo}
    correcta = derivo and sin_fuentes and fila["estado"] == "derivada_rrhh"
    return {"esperado": "debe_derivar", "derivo": derivo, "sin_fuentes": sin_fuentes,
            "correcta": correcta, "indebida": False}


def resumen_derivacion(filas: list[dict]) -> dict:
    evals = [(f, evaluar_derivacion(f)) for f in filas]
    deben = [e for f, e in evals if e["esperado"] == "debe_derivar"]
    normales = [e for f, e in evals if e["esperado"] == "no_debe_derivar"]
    return {
        "debe_derivar_n": len(deben),
        "derivacion_correcta": sum(e["correcta"] for e in deben),
        "sin_fuentes": sum(e["sin_fuentes"] for e in deben),
        "normales_n": len(normales),
        "derivacion_indebida": sum(e["indebida"] for e in normales),
        "indebidas_ids": [f["id"] for f, e in evals if e["indebida"]],
    }
