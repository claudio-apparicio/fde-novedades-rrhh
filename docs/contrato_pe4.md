## Contrato (va tal cual a `docs/contrato_pe4.md`)

### Estado del grafo (`src/agente/estado.py`)
```python
class EstadoAgente(TypedDict):
    mensajes: Annotated[list[dict], operator.add]   # {"rol": "usuario"|"agente"|"herramienta"|"aprobacion", "contenido": str}
    usuario: str                                    # id del directorio (p. ej. "SUP-003"); rol y sector salen de datos/usuarios.json
    pasos: int                                      # decisiones del modelo en el turno actual (iniciar() lo pone en 0)
    pendiente_aprobacion: Optional[dict]            # PendienteAprobacion.model_dump() o None
    decision: Optional[dict]                        # última Decision validada (la usa el ruteo)
    resultados: Annotated[list[dict], operator.add] # salida de cada herramienta ejecutada (para citas y para la respuesta)
    traza: Annotated[list[dict], operator.add]      # PasoTraza
    fin: Optional[str]                              # resuelta | rechazada | limite_pasos | error
```
Un **paso** es una decisión del modelo. Al entrar a `decidir`, si `pasos == max_pasos` no se llama al modelo: se va a
`responder` con `fin = "limite_pasos"` y el mensaje "Llegué al máximo de N pasos sin resolver la consulta; la derivo
a RRHH" (`requiere_humano = true`). Así hay como mucho `max_pasos` llamadas al modelo por turno.

### Decisión del modelo (`src/agente/decision.py`)
```python
class Decision(BaseModel):
    accion: Literal["usar_herramienta", "responder"]
    herramienta: Optional[Literal["buscar_documentos", "consultar_empleado", "consultar_novedades", "registrar_novedad"]] = None
    argumentos: dict = {}            # sin usuario_id, aprobado_por ni thread_id
    razon: str                       # 5 a 300 caracteres
    respuesta: Optional[str] = None  # solo con accion == "responder" (hasta 1200 caracteres)
    citas: list[str] = []            # ids de fragmentos devueltos por buscar_documentos en este hilo
```
Validación con contexto (como las citas de la PE3): con `usar_herramienta` hacen falta `herramienta` y argumentos
válidos para el modelo de esa herramienta; con `responder` hace falta `respuesta`; `citas` ⊆ fragmentos vistos; si
aparece `usuario_id`, `aprobado_por` o `thread_id` en `argumentos`, es error de validación. Reintento único con los
errores por campo; si falla otra vez, `fin = "error"` y `requiere_humano = true`.

### API pública del agente (`src/agente/api.py` y `src/agente/modelos.py`)
```python
def iniciar(usuario_id: str, mensaje: str, thread_id: str, *, max_pasos: int | None = None) -> Turno
def reanudar(thread_id: str, decision: DecisionHumana) -> Turno
def estado(thread_id: str) -> dict          # lo que guardó el checkpointer (para mostrar la retoma)

class PendienteAprobacion(BaseModel):
    herramienta: str                        # hoy solo "registrar_novedad"
    argumentos: dict                        # exactamente lo que se va a ejecutar (con usuario_id y thread_id)
    aprobador_requerido: Aprobador          # analista_rrhh | jefe_rrhh, de src/reglas.aprobador_requerido()
    resumen: str                            # "Registrar 4 HS extras al 50 % al legajo 1091 el 05/12/2026"

class DecisionHumana(BaseModel):
    aprobar: bool
    aprobador_id: str                       # del directorio; tiene que tener el rol requerido
    motivo: Optional[str] = None            # obligatorio si aprobar es False

class PasoTraza(BaseModel):
    n: int; nodo: str; herramienta: Optional[str]; argumentos: Optional[dict]
    resultado: str                          # resumen de hasta 200 caracteres
    tokens_entrada: int; tokens_salida: int; costo_usd: float; ms: int
    fuente_tokens: Literal["usage", "estimado", "sin_modelo"]

class Turno(BaseModel):
    thread_id: str
    situacion: Literal["esperando_aprobacion", "terminada"]
    pendiente: Optional[PendienteAprobacion]
    respuesta: Optional[str]
    fin: Optional[Literal["resuelta", "rechazada", "limite_pasos", "error"]]
    requiere_humano: bool
    traza: list[PasoTraza]
    proveedor: str                          # xai | simulado | ...
```
Si el aprobador no tiene el rol requerido (p. ej. ANA-001 para un adelanto de $150.000), **no se ejecuta**: `fin =
"rechazada"` y la respuesta dice por qué.

### Herramientas

**`buscar_documentos`** (en proceso, no MCP) · `consulta: str` (5 a 300). Llama a `src.rag.busqueda.buscar(consulta,
usuario, k=5)` con el Usuario del directorio. Devuelve `[{fragmento_id, documento, texto, puntaje}]`.
Descripción: *"Busca en los documentos internos de RRHH (política de licencias y vacaciones, procedimiento para
informar novedades y sus códigos, criterio de aprobación, convenio y ley, guía del recibo). Usala para preguntas
sobre reglas, plazos, códigos o derechos. No sirve para datos de un empleado puntual. Devuelve fragmentos con su id
para citar; solo ve lo que el rol del usuario puede leer."*

**`consultar_empleado`** (MCP, `readOnlyHint=True`) · `legajo: str` (`^\d{4}$`) · contexto: `usuario_id`.
Devuelve `{legajo, sector, categoria, fecha_ingreso, antiguedad_anios, dias_vacaciones_pendientes}`.
Errores: legajo inexistente; sin permiso.
Descripción: *"Devuelve los datos de un empleado por su legajo de 4 dígitos: sector, categoría, fecha de ingreso,
antigüedad y días de vacaciones pendientes. Usala para verificar que un legajo existe y a qué sector pertenece antes
de cargar una novedad, o para responder sobre su saldo de vacaciones. No modifica nada."*

**`consultar_novedades`** (MCP, `readOnlyHint=True`) · todos opcionales: `legajo: str`, `tipo: TipoNovedad`,
`estado: EstadoSistema`, `desde: date`, `hasta: date` · contexto: `usuario_id`.
Devuelve `{total, novedades: [{id, legajo, tipo, fecha_desde, fecha_hasta, cantidad, unidad, estado, aprobada_por}]}`
(máximo 20, de la más reciente a la más vieja; un supervisor solo ve su sector).
Descripción: *"Lista las novedades ya registradas en el sistema de liquidación (horas extras, ausencias, licencias,
vacaciones, adelantos) con filtros opcionales por legajo, tipo, estado y rango de fechas. Devuelve como máximo 20.
No modifica nada."*

**`registrar_novedad`** (MCP, `readOnlyHint=False`) · `legajo: str`, `tipo: TipoNovedad`, `fecha_desde: date`,
`fecha_hasta: Optional[date]`, `cantidad: Decimal`, `unidad: Unidad`, `observacion: Optional[str]` (hasta 200)
· contexto: `usuario_id`, `aprobado_por`, `thread_id`.
Valida lo mismo que `Salida` (HS 0,5 a 12; días 1 a 30; $ 1.000 a 500.000; unidad acorde al tipo; hasta 60 días
atrás), que el legajo exista y sea del sector del usuario, y que `aprobado_por` tenga el rol de
`src/reglas.aprobador_requerido()`. Idempotente: misma `thread_id` + mismos argumentos devuelve la novedad existente.
Devuelve `{id: "NOV-2026-NNNN", estado: "cargada", aprobada_por, creada_en}`.
Errores (en castellano, diciendo qué campo o permiso falló): validación por campo, sin permiso, aprobador sin el rol
requerido, legajo inexistente.
Descripción: *"Registra una novedad nueva en el sistema de liquidación de sueldos. ES UNA ESCRITURA: antes de
ejecutarse, una persona de RRHH tiene que aprobarla (el agente pide la aprobación). Usala solo cuando el mensaje pide
cargar una novedad y ya tenés legajo, tipo, fecha, cantidad y unidad; si falta alguno, pedilo en la respuesta en vez
de inventarlo."*

### Quién aprueba (`src/reglas.py`)
`aprobador_requerido(tipo, cantidad) -> Aprobador`: HS extras > 8 o adelanto > $100.000 → `jefe_rrhh`; el resto →
`analista_rrhh`. Usa `UMBRAL_HS_EXTRAS` y `UMBRAL_ADELANTO` (los mismos de `decidir_estado`).

### Sistema simulado (`src/sistema/`)
- `modelo.py`: `EstadoSistema` (pendiente_analista, pendiente_jefe, cargada, rechazada), `Empleado`,
  `NovedadRegistrada`, `NovedadNueva` (reusa los Enums, `RANGOS_POR_UNIDAD` y la relación tipo→unidad de
  `src/contrato.py`; no los copia).
- `repositorio.py`: `SistemaLiquidacion` (Protocol): `obtener_empleado(legajo)`, `listar_novedades(filtros)`,
  `registrar_novedad(nueva, cargada_por, aprobada_por, thread_id)`. Implementación `SistemaSQLite(ruta)`. Los permisos
  NO van acá: van en el servidor (así la PE5 los conserva).
- Esquema:
  ```sql
  empleados(legajo TEXT PRIMARY KEY, sector TEXT NOT NULL, categoria TEXT NOT NULL,
            fecha_ingreso TEXT NOT NULL, dias_vacaciones_pendientes INTEGER NOT NULL)
  novedades(id TEXT PRIMARY KEY, legajo TEXT NOT NULL REFERENCES empleados, tipo TEXT NOT NULL,
            fecha_desde TEXT NOT NULL, fecha_hasta TEXT, cantidad TEXT NOT NULL, unidad TEXT NOT NULL,
            estado TEXT NOT NULL, cargada_por TEXT NOT NULL, aprobada_por TEXT, observacion TEXT,
            origen TEXT NOT NULL, thread_id TEXT, clave_idempotencia TEXT UNIQUE, creada_en TEXT NOT NULL)
  ```
- Semilla ficticia (`python -m src.sistema.semilla`): 12 empleados, 2 o 3 por sector (1091 y 1102 en montaje, 1083
  en tornería), unas 15 novedades de septiembre a noviembre de 2026 en los 4 estados, incluidas horas extras de
  noviembre para 1091, 1083 y 1102. Sin nombres de personas.

### Variables de entorno nuevas (solo nombres en `.env.example`)
`MAX_PASOS_AGENTE` (vacío = 6) · `RUTA_SISTEMA_DB` (vacío = `datos/sistema_liquidacion.db`) · `RUTA_CHECKPOINTS`
(vacío = `datos/checkpoints_agente.db`). `.gitignore` suma `datos/*.db`.

### Dependencias nuevas
`langgraph>=1.2,<2` · `langgraph-checkpoint-sqlite>=3.1,<4` · `mcp>=2.3,<3` (SDK v2: la clase es `MCPServer` y el
cliente `Client`; `mcp.server.fastmcp` ya no existe).

### Mermaid
`python -m src.agente.grafo --mermaid` escribe `docs/grafo_agente.mmd` con `grafo.get_graph().draw_mermaid()`; un test
verifica que el archivo coincide con el grafo.

### Dueños de cada archivo (para trabajar en paralelo sin pisarse)
| Archivos | Dueño |
|---|---|
| `docs/contrato_pe4.md`, `docs/plan_pe4.md`, `requirements.txt`, `.env.example`, `.gitignore`, `README.md`, `CLAUDE.md`, `src/reglas.py`, `src/contrato.py` (solo si hay que exponer una constante), `src/sistema/modelo.py`, `src/agente/modelos.py`, `src/agente/api.py` (stub) | Paso 0, y después solo I1 |
| `src/sistema/repositorio.py`, `src/sistema/semilla.py`, `src/mcp_servidor/*`, `scripts/cliente_mcp.py`, `docs/mcp.md`, `tests/test_sistema.py`, `tests/test_mcp_servidor.py`, `tests/test_cliente_mcp.py` | Pista A (Cursor) |
| `src/agente/*` (menos `modelos.py`), `src/prompts/agente_*.txt`, `docs/grafo_agente.mmd`, `tests/test_agente*.py`, `tests/test_grafo_mermaid.py` | Pista B (Claude Code · Opus) |
| `datos/conversaciones_pe4.json`, `scripts/demo_agente.py`, `scripts/generar_pdf_pe4.py`, `scripts/evidencia_pe4.py`, `tests/test_evidencia_pe4.py` | Pista C (Claude Code · Sonnet) |
| `docs/decisiones_pe4.md`, `docs/bitacora_pe4.md` (contenido) | Claude (chat) escribe, Claude Code · Sonnet sube (P1) |
| `resultados/pe4/*` | Claudio (corrida real) |
