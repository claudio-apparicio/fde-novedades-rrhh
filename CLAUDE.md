# CLAUDE.md · contexto para trabajar en este repo

Proyecto del curso **Forward Deployed Engineer** (Coderhouse) de Claudio Aparicio. Asistente de novedades de
personal para el área de RRHH de una pyme industrial metalúrgica: los supervisores informan horas extras,
ausencias, licencias, vacaciones y adelantos en texto libre; el asistente los estructura, valida, pide lo que
falta y propone el registro que aprueba una persona de RRHH.

El estado completo del proyecto (ficha de la PE1, decisiones, supuestos, mediciones) vive en el Proyecto de
claude.ai "Forward Deployed Engineer": empezar por `claude/00_LEEME_estado_del_proyecto.md`.

## Convenciones
- Idioma: castellano rioplatense en código, comentarios, mensajes, README y documentos.
- Un repo que crece por pre-entrega; al cerrar cada una: `git tag peN` (PE2 = commit aa3aecd; PE3 = RAG).
  Las etiquetas las sube Claudio (`git push origin peN`): desde el entorno de Claude el push de tags da 403.
- Nunca subir `.env` ni claves. `.env.example` solo con nombres de variables.
- Solo datos ficticios o anonimizados. Nada de CUIL, domicilios ni nombres reales de empleados.
- El modelo interpreta, el código decide: el estado y quién aprueba van en `src/reglas.py`, no en el prompt.
- Los prompts van en `src/prompts/*.txt` (plantillas `string.Template`), nunca dentro de funciones.
- Toda salida del modelo se valida con Pydantic (`src/contrato.py`); reintento único con los errores por campo.
- Toda llamada mide tokens (`usage`, incluidos los de razonamiento), costo en USD y latencia en ms.
- Precios en `src/precios.py` con su fuente; si se agrega un modelo, cargar su precio publicado.
- RAG (PE3): los permisos se aplican en la consulta a la base (where de ChromaDB + BM25 por rol), nunca
  después de recuperar. El rol sale de `datos/usuarios.json`, no del mensaje. Los permisos de documentos
  viven en `documentos/catalogo.json` (denegado por defecto; una sección solo restringe). Ningún fragmento
  cruza una sección. El modelo solo puede citar fragmentos recibidos; requiere_humano lo decide el código.
- Si se agrega una variable de entorno, documentarla en `.env.example` y copiar el archivo al README
  (`tests/test_repo.py` lo verifica).

## Comandos
```bash
pip install -r requirements.txt
pytest                                   # sin clave
PROVEEDOR_LLM=simulado python -m src.motor --mensaje "..."
python scripts/medir.py                  # necesita clave en .env
python scripts/demo_errores.py
python scripts/generar_pdf.py            # PDF de la PE2 en entrega/
python -m src.rag.ingesta                # índice ChromaDB (EMBEDDINGS=simulado para no descargar el modelo)
python scripts/evidencia_pe3.py          # evidencia y PDF de la PE3 (--sin-modelo para no gastar tokens)
python scripts/verificar_clon_limpio.py  # sigue el README desde un clon limpio
```

## PE4 · Agente con LangGraph, MCP y aprobación humana
Antes de tocar nada, leer `docs/contrato_pe4.md` y `docs/plan_pe4.md` (ahí está qué archivos son de cada pista).
Rama de integración: `pe4-agente`.

- SDK de MCP v2: `MCPServer` y `Client`. Nada de `mcp.server.fastmcp` (en v2 no existe). El servidor no escribe en
  stdout (lo usa el protocolo): logs a stderr. El cliente lanza el servidor con `sys.executable`.
- `usuario_id`, `aprobado_por` y `thread_id` los pone el código; el modelo nunca los ve ni los elige.

Comandos de la PE4 (a partir de I1; antes de la integración todavía no andan en `pe4-agente`):
```bash
python -m src.sistema.semilla            # a partir de I1: recrea el sistema de liquidación ficticio
python -m src.mcp_servidor               # a partir de I1: servidor MCP por stdio
python scripts/cliente_mcp.py            # a partir de I1: lista y llama herramientas del servidor
python -m src.agente.cli --usuario SUP-003 --thread pe4-c3 "mensaje"              # a partir de I1
python -m src.agente.cli --thread pe4-c3 --aprobar --aprobador ANA-001            # a partir de I1: retoma
python -m src.agente.grafo --mermaid     # a partir de I1: escribe docs/grafo_agente.mmd
python scripts/demo_agente.py            # a partir de I1: las 5 conversaciones (necesita clave)
python scripts/generar_pdf_pe4.py        # a partir de I1: PDF de la PE4 en entrega/
python scripts/evidencia_pe4.py          # a partir de I1: todo (--sin-modelo para no gastar tokens)
```

## Entorno de Claudio
Windows, Python con venv en `.venv`. La clave disponible es de xAI (`PROVEEDOR_LLM=xai`, grok-4.3).
Desde el entorno de Claude no hay salida a las APIs de modelos ni a Hugging Face: las mediciones reales
(LLM y embeddings locales) las corre Claudio. En el entorno de Claude se prueba con `EMBEDDINGS=simulado`
y `PROVEEDOR_LLM=simulado`.
