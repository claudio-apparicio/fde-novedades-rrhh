"""
Genera TODA la evidencia de la PE4 y el PDF, en orden:

  0. python -m src.rag.ingesta                     → índice de documentos que usa buscar_documentos
  1. python -m src.sistema.semilla                 → sistema de liquidación ficticio, de cero
  2. python scripts/cliente_mcp.py                 → resultados/pe4/cliente_mcp.txt
  3. python scripts/demo_agente.py                 → c1, c2, c4, c5 y c3 hasta la pausa (pregunta las aprobaciones)
  4. python scripts/demo_agente.py --solo c3 --retomar   (otro proceso, mismo thread_id)
  5. python -m src.agente.grafo --mermaid          → docs/grafo_agente.mmd
  6. python scripts/generar_pdf_pe4.py             → entrega/FDE_PE4_Aparicio_Claudio.pdf

Uso:  python scripts/evidencia_pe4.py
      python scripts/evidencia_pe4.py --sin-modelo   # todo simulado, sin gastar tokens; el PDF sale como BORRADOR

La salida de cada paso se ve en la terminal (no se captura: la demo necesita que una persona responda).
Si un paso falla, no se corren los siguientes.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from scripts import demo_agente as demo  # noqa: E402


def pasos(sin_modelo: bool, pisar: bool = False) -> list[tuple[str, list[str]]]:
    extra = (["--sin-modelo"] if sin_modelo else []) + (["--pisar"] if pisar else [])
    return [("0. Índice de documentos", ["-m", "src.rag.ingesta"]),
            ("1. Semilla del sistema", ["-m", "src.sistema.semilla"]),
            ("2. Script cliente MCP", ["scripts/cliente_mcp.py"]),
            ("3. Las 5 conversaciones", ["scripts/demo_agente.py", *extra]),
            ("4. Retomar c3 en otro proceso", ["scripts/demo_agente.py", "--solo", "c3", "--retomar", *extra]),
            ("5. Grafo en Mermaid", ["-m", "src.agente.grafo", "--mermaid"]),
            ("6. PDF", ["scripts/generar_pdf_pe4.py"])]


def entorno(sin_modelo: bool) -> dict:
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    if sin_modelo:
        env.update(PROVEEDOR_LLM="simulado", EMBEDDINGS="simulado", SIMULAR="",
                   INDICE_DIR=str(demo.INDICE_SIMULADO))
    return env


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sin-modelo", action="store_true",
                    help="todo simulado; las aprobaciones salen de guion_aprobacion")
    ap.add_argument("--pisar", action="store_true", help="con --sin-modelo, permite reemplazar trazas reales")
    a = ap.parse_args(argv)
    for flujo in (sys.stdout, sys.stderr):
        if hasattr(flujo, "reconfigure"):
            flujo.reconfigure(encoding="utf-8", errors="replace")
    if a.sin_modelo and not a.pisar and demo.hay_trazas_reales(demo.RES, demo.cargar_conversaciones()):
        print("Hay trazas de una corrida real en resultados/pe4/trazas: --sin-modelo las reemplazaría. "
              "Agregá --pisar si es lo que querés.")
        return 1
    demo.RES.mkdir(parents=True, exist_ok=True)

    env = entorno(a.sin_modelo)
    for titulo, comando in pasos(a.sin_modelo, a.pisar):
        print(f"\n▶ {titulo}: python {' '.join(comando)}", flush=True)
        codigo = subprocess.run([sys.executable, *comando], cwd=RAIZ, env=env).returncode
        if codigo != 0:
            print(f"\nERROR en «{titulo}» (código {codigo}): no se corren los pasos siguientes.")
            return 1
    print("\nTodo OK." + ("  (simulado: el PDF es un borrador)" if a.sin_modelo else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
