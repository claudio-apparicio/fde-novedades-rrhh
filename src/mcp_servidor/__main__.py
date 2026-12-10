"""
Punto de entrada stdio para el servidor MCP "liquidacion-rrhh" (PE4).

Uso:
    python -m src.mcp_servidor

Nunca escribe en stdout (reservado al protocolo JSON-RPC); los logs van a stderr.
"""
from __future__ import annotations

import logging
import sys

from .servidor import crear_servidor


def main() -> None:
    logging.basicConfig(stream=sys.stderr, level=logging.INFO)
    crear_servidor().run(transport="stdio")


if __name__ == "__main__":
    main()
