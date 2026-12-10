## Contrato (va tal cual a `docs/contrato_pe4.md`)

Versión 2 (10/12/2026, 13:25): incorpora la revisión del contrato de Gemini (G0-a) y la prueba en frío (G0-b).

### Nodos y flujo
Identificadores exactos (se usan en `PasoTraza.nodo` y en el Mermaid): `decidir`, `ejecutar_herramienta`,
`pedir_aprobacion`, `responder`.
- **`decidir`**: si `pasos == max_pasos`, no llama al modelo: `fin = "limite_pasos"` → `responder`. Si no, llama al
  modelo (con un reintento si la decisión no valida) y suma 1 a `pasos`. Decisión `responder` → `responder`.
  Herramienta de solo lectura → `ejecutar_herramienta`. Cualquier otra (escritura, o sin la marca de solo lectura)
  → arma `PendienteAprobacion`, **la guarda en el estado** → `pedir_aprobacion`. Así la pendiente queda en el
  checkpointer durante la pausa y `estado(thread_id)` la muestra.
- **`pedir_aprobacion`**: la primera instrucción es `respuesta = interrupt(estado["pendiente_aprobacion"])`; antes no
  hay nada (al retomar, LangGraph vuelve a correr el nodo entero). Después valida la `DecisionHumana`: aprobador del
  directorio, con rol suficiente (`puede_aprobar`) y distinto de quien pidió la acción; motivo obligatorio si
  rechaza. Aprobada → guarda `aprobacion` → `ejecutar_herramienta`. Rechazada o aprobador inválido → `fin =
  "rechazada"`, `pendiente_aprobacion = None` → `responder`.
- **`ejecutar_herramienta`**: una herramienta de solo lectura corre con los argumentos de la decisión más
  `usuario_id` → `decidir`. Una escritura corre **solo** si hay `pendiente_aprobacion` y `aprobacion` aprobada, con
  exactamente `pendiente_aprobacion.argumentos` más `aprobado_por`; después limpia las dos → `responder` directo (no
  vuelve a `decidir`: el límite de pasos nunca tapa una escritura ya hecha ni habilita una segunda). Una escritura
  sin aprobación no se ejecuta: `fin = "error"` (barrera dura, con test).
- **Errores de herramienta**: en una lectura, el error va a `resultados` y se vuelve a `decidir` (el modelo puede
  reaccionar, por ejemplo pidiendo un dato); en una escritura aprobada, `fin = "error"` → `responder`.
- **`responder`** no llama al modelo (`fuente_tokens = "sin_modelo"`). Arma el texto según el caso:
  · decisión `responder`: `decision.respuesta` + "Fuentes: …" con las citas;
  · escritura hecha: "Listo: registré {resumen} (id {id}), aprobada por {aprobador}.";
  · rechazada: "No registré {resumen}: {aprobador} la rechazó. Motivo: {motivo}." o "{aprobador} no puede
    aprobarla: hace falta {rol}.";
  · `limite_pasos`: "Llegué al máximo de {N} pasos sin resolver la consulta; la derivo a RRHH." + qué herramientas
    alcanzó a usar;
  · `error`: "No pude completar la consulta ({motivo}); la derivo a RRHH."
  `requiere_humano` es true con `limite_pasos` y `error`, y cuando se usó `buscar_documentos` y la respuesta no
  tiene citas válidas (misma regla que la PE3).

Aristas: `START → decidir`; `decidir → ejecutar_herramienta | pedir_aprobacion | responder`;
`ejecutar_herramienta → decidir | responder`; `pedir_aprobacion → ejecutar_herramienta | responder`; `responder → END`.

### Estado del grafo (`src/agente/estado.py`)
```python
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
```
Un **paso** es una decisión del modelo (con su posible reintento). Como mucho hay `max_pasos` decisiones por turno.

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
válidos para el modelo de esa herramienta; con `responder` hace falta `respuesta`; `citas` ⊆ fragmentos vistos en el
hilo (también los de turnos anteriores); si aparece `usuario_id`, `aprobado_por` o `thread_id` en `argumentos`, es
error de validación. Reintento único con los errores por campo; si falla otra vez, `fin = "error"`.
El prompt de `decidir` incluye la fecha de hoy (la pone el código desde un reloj inyectable, zona
America/Buenos_Aires) y pide convertir las fechas relativas ("ayer", "el sábado 5/12") a `AAAA-MM-DD`. Si falta un
dato obligatorio para registrar (por ejemplo, la fecha), el modelo lo pide en la respuesta en vez de inventarlo.

### API pública del agente (`src/agente/api.py` y `src/agente/modelos.py`)
```python
def iniciar(usuario_id: str, mensaje: str, thread_id: str, *, max_pasos: int | None = None) -> Turno
def reanudar(thread_id: str, decision: DecisionHumana) -> Turno
def estado(thread_id: str) -> dict          # lo que guardó el checkpointer (para mostrar la retoma)

class ErrorAgente(Exception): ...

class PendienteAprobacion(BaseModel):
    herramienta: str                        # hoy solo "registrar_novedad"
    argumentos: dict                        # exactamente lo que se va a ejecutar (con usuario_id y thread_id; aprobado_por se suma al ejecutar)
    pedido_por: str                         # usuario_id de quien pidió la acción
    aprobador_requerido: Aprobador          # analista_rrhh | jefe_rrhh, de src/reglas.aprobador_requerido()
    resumen: str                            # "Registrar 4 HS extras al 50 % al legajo 1091 el 2026-12-05"

class DecisionHumana(BaseModel):
    aprobar: bool
    aprobador_id: str                       # del directorio
    motivo: Optional[str] = None            # obligatorio si aprobar es False

class PasoTraza(BaseModel):
    n: int; nodo: str; herramienta: Optional[str]; argumentos: Optional[dict]
    resultado: str                          # resumen de hasta 200 caracteres
    intentos: int                           # 1 o 2 en decidir (tokens, costo y ms suman los dos); 0 en nodos sin modelo
    tokens_entrada: int; tokens_salida: int; costo_usd: float; ms: int
    fuente_tokens: Literal["usage", "estimado", "sin_modelo"]

class Turno(BaseModel):
    thread_id: str
    situacion: Literal["esperando_aprobacion", "terminada"]
    pendiente: Optional[PendienteAprobacion]
    respuesta: Optional[str]
    fin: Optional[Literal["resuelta", "rechazada", "limite_pasos", "error"]]
    requiere_humano: bool
    traza: list[PasoTraza]                  # solo el turno actual: traza[inicio_traza:], también al reanudar
    proveedor: str                          # xai | simulado | ...
```
- `iniciar` valida el usuario en el directorio. Si el `thread_id` ya existe: `ErrorAgente` si el usuario es otro
  ("el hilo es de otro usuario") o si hay una aprobación pendiente ("hay una aprobación pendiente: usá reanudar").
  En cada turno nuevo pone `pasos = 0`, `max_pasos`, `inicio_traza = len(traza)` y `fin`, `decision`,
  `pendiente_aprobacion` y `aprobacion` en None. Mensajes y resultados anteriores se conservan (memoria del hilo).
- `reanudar`: `ErrorAgente` si no hay aprobación pendiente. Continúa el mismo turno (mismo `max_pasos`).

### Permisos (los decide el servidor MCP)
| Rol | consultar_empleado | consultar_novedades | registrar_novedad | Puede aprobar |
|---|---|---|---|---|
| empleado (`EMP-XXXX`) | solo el legajo `XXXX` | solo el legajo `XXXX` | no | nada |
| supervisor | su sector | su sector | su sector | nada |
| analista_rrhh | todos | todos | todos | lo que pide `analista_rrhh` |
| jefe_rrhh | todos | todos | todos | lo que pide `analista_rrhh` o `jefe_rrhh` |

- Nadie aprueba su propio pedido (`aprobado_por ≠ usuario_id`).
- El alcance se aplica **en la consulta al sistema, no después**: el servidor fuerza `sector` (supervisor) o
  `legajo` (empleado) en `FiltrosNovedades`, y el sistema filtra antes de limitar a 20 (como el `where` de ChromaDB
  en la PE3). Así la PE5 no necesita una consulta por fila contra el legacy.

### Interfaz entre el agente y el servidor MCP
- `src/mcp_servidor/servidor.py`: `crear_servidor(sistema: SistemaLiquidacion | None = None, fecha_referencia:
  date | None = None) -> MCPServer`. Por defecto `SistemaSQLite(RUTA_SISTEMA_DB)` y la fecha de hoy.
  `python -m src.mcp_servidor` lo levanta por stdio. En los tests: cliente en memoria del SDK sobre
  `crear_servidor(SistemaSQLite(tmp), fecha_referencia=date(2026, 12, 10))`.
- Parámetros de contexto: van como parámetros comunes de la herramienta (`usuario_id` en las tres; `aprobado_por` y
  `thread_id` en `registrar_novedad`). `ClienteHerramientas.listar()` los saca de lo que ve el modelo y `llamar()`
  los agrega desde el código.
- Éxito: la herramienta devuelve un modelo Pydantic (sale como contenido estructurado). Error: error de herramienta
  (`isError`) con el texto `"<campo o permiso>: <motivo>"` en castellano. Del lado del agente, `llamar()` devuelve un
  dict o levanta `ErrorHerramienta(mensaje)`.
- Idempotencia: el servidor calcula `clave_idempotencia = sha256(thread_id + argumentos normalizados)` y se la pasa al
  sistema. El sistema no sabe nada de LangGraph.

### Herramientas
Todo parámetro de fecha lleva en su descripción "fecha en formato AAAA-MM-DD" (`Field(description=...)`, así aparece
en el inputSchema).

**`buscar_documentos`** (en proceso, no MCP) · `consulta: str` (5 a 300). Llama a `src.rag.busqueda.buscar(consulta,
usuario, k=5)` con el Usuario del directorio. Devuelve `[{fragmento_id, documento, texto, puntaje}]`.
Descripción: *"Busca en los documentos internos de RRHH: política de licencias y vacaciones, procedimiento para
informar novedades y sus códigos, criterio de aprobación, escala salarial y adicionales, convenio y ley, guía del
recibo y protocolo de licencias con causa sensible. Usala para preguntas sobre reglas, plazos, códigos, montos o
derechos. No sirve para datos de un empleado puntual. Devuelve fragmentos con su id para citar; solo ve lo que el
rol del usuario puede leer."*

**`consultar_empleado`** (MCP, `readOnlyHint=True`) · `legajo: str` (`^\d{4}$`) · contexto: `usuario_id`.
Devuelve `{legajo, sector, categoria, fecha_ingreso, antiguedad_anios, dias_vacaciones_pendientes}` (antigüedad
calculada a `fecha_referencia`). Errores: legajo inexistente; sin permiso.
Descripción: *"Devuelve los datos de un empleado por su legajo de 4 dígitos: sector, categoría, fecha de ingreso,
antigüedad y saldo de días de vacaciones pendientes. Usala para verificar que un legajo existe y a qué sector
pertenece antes de cargar una novedad, o para responder sobre su saldo de vacaciones. No modifica nada."*

**`consultar_novedades`** (MCP, `readOnlyHint=True`) · todos opcionales: `legajo: str`, `tipos: list[TipoNovedad]`,
`estado: EstadoSistema`, `solo_pendientes: bool` (vacío = false; true = pendiente_analista o pendiente_jefe),
`desde: date`, `hasta: date` · contexto: `usuario_id`.
Devuelve `{total, novedades: [{id, legajo, tipo, fecha_desde, fecha_hasta, cantidad, unidad, estado, aprobada_por}]}`
(máximo 20, de la más reciente a la más vieja; `total` es lo que cumple el filtro aunque se devuelvan 20).
Descripción: *"Lista las novedades ya cargadas en el sistema de liquidación, con filtros opcionales: legajo; tipos
(uno o varios de horas_extras_50, horas_extras_100, ausencia_justificada, ausencia_injustificada,
licencia_enfermedad, licencia_particular, vacaciones, franco_compensatorio, adelanto; si preguntan por horas extras
en general, pasá los dos tipos de horas extras, y si preguntan por todo, no filtres por tipo); estado o solo las
pendientes de aprobación; y rango de fechas. Devuelve como máximo 20 y el total que cumple el filtro. Para el saldo
de días de vacaciones de alguien, usá consultar_empleado. No modifica nada."*

**`registrar_novedad`** (MCP, `readOnlyHint=False`) · `legajo: str`, `tipo: TipoNovedad`, `fecha_desde: date`,
`fecha_hasta: Optional[date]`, `cantidad: Decimal`, `unidad: Unidad`, `tiene_adjunto: bool` (vacío = false),
`observacion: Optional[str]` (hasta 200) · contexto: `usuario_id`, `aprobado_por`, `thread_id`.
Valida lo mismo que `Salida` (HS 0,5 a 12; días 1 a 30; $ 1.000 a 500.000; unidad acorde al tipo; certificado
obligatorio según `REQUIEREN_ADJUNTO`; hasta 60 días antes de `fecha_referencia`), que el legajo exista y esté
dentro del alcance del usuario, y que `aprobado_por` pueda aprobar (`puede_aprobar`) y no sea quien pidió.
Idempotente por `clave_idempotencia`.
Devuelve `{id, estado: "cargada", aprobada_por, creada_en}`. El `id` es un texto opaco (el SQLite usa
`NOV-2026-NNNN`; el legacy de la PE5 tendrá el suyo).
Errores: validación por campo, sin permiso, aprobador sin rol suficiente o que se aprueba a sí mismo, legajo
inexistente.
Descripción: *"Registra una novedad nueva en el sistema de liquidación de sueldos. ES UNA ESCRITURA: antes de
ejecutarse, una persona de RRHH tiene que aprobarla (el agente pide la aprobación). Usala solo cuando el mensaje
pide cargar una novedad y ya tenés legajo, tipo, fecha, cantidad y unidad; si falta alguno, pedilo en la respuesta
en vez de inventarlo. Las licencias por enfermedad y las ausencias justificadas necesitan certificado
(tiene_adjunto = true)."*

### Quién aprueba (`src/reglas.py`)
- `aprobador_requerido(tipo, cantidad) -> Aprobador`: HS extras > 8 o adelanto > $100.000 → `jefe_rrhh`; el resto →
  `analista_rrhh`. Usa `UMBRAL_HS_EXTRAS` y `UMBRAL_ADELANTO` (los mismos de `decidir_estado`).
- `puede_aprobar(rol, requerido) -> bool`: `jefe_rrhh` aprueba todo; `analista_rrhh` solo lo que pide
  `analista_rrhh`; supervisor y empleado, nada.

### Sistema simulado (`src/sistema/`)
- `modelo.py`: `EstadoSistema` (pendiente_analista, pendiente_jefe, cargada, rechazada), `Empleado`,
  `NovedadRegistrada`, `NovedadNueva` (reusa los Enums, `RANGOS_POR_UNIDAD`, la relación tipo→unidad y
  `REQUIEREN_ADJUNTO` de `src/contrato.py`; la ventana de 60 días se valida contra una `fecha_referencia` que se
  pasa por contexto, nunca `date.today()` adentro) y `FiltrosNovedades` (`legajo`, `sector`, `tipos`, `estados`,
  `desde`, `hasta`, `limite = 20`).
- `repositorio.py`: `SistemaLiquidacion` (Protocol):
  `obtener_empleado(legajo) -> Empleado | None` ·
  `listar_novedades(filtros) -> tuple[int, list[NovedadRegistrada]]` (total y hasta `limite`, con todos los filtros
  aplicados en la consulta) ·
  `registrar_novedad(nueva, cargada_por, aprobada_por, clave_idempotencia) -> NovedadRegistrada`.
  Implementación `SistemaSQLite(ruta)`. Quién ve qué lo decide el servidor; el sistema aplica el filtro que recibe.
- Esquema:
  ```sql
  empleados(legajo TEXT PRIMARY KEY, sector TEXT NOT NULL, categoria TEXT NOT NULL,
            fecha_ingreso TEXT NOT NULL, dias_vacaciones_pendientes INTEGER NOT NULL)
  novedades(id TEXT PRIMARY KEY, legajo TEXT NOT NULL REFERENCES empleados, tipo TEXT NOT NULL,
            fecha_desde TEXT NOT NULL, fecha_hasta TEXT, cantidad TEXT NOT NULL, unidad TEXT NOT NULL,
            tiene_adjunto INTEGER NOT NULL DEFAULT 0, estado TEXT NOT NULL, cargada_por TEXT NOT NULL,
            aprobada_por TEXT, observacion TEXT, origen TEXT NOT NULL, clave_idempotencia TEXT UNIQUE,
            creada_en TEXT NOT NULL)
  ```
- Semilla ficticia (`python -m src.sistema.semilla`): 12 empleados, 2 o 3 por sector (1091 y 1102 en montaje, 1083
  en tornería), unas 15 novedades de septiembre a noviembre de 2026 en los 4 estados, incluidas horas extras de
  noviembre para 1091, 1083 y 1102. Sin nombres de personas. Son registros existentes: la ventana de 60 días solo se
  aplica a las novedades nuevas.

### Conversaciones (`datos/conversaciones_pe4.json`)
```json
{"id": "c3", "tipo": "aprobada_retomada", "usuario": "SUP-003", "thread_id": "pe4-c3",
 "mensaje": "…", "max_pasos": null, "retomar_en_otro_proceso": true,
 "guion_aprobacion": {"aprobar": true, "aprobador_id": "ANA-001", "motivo": null},
 "esperado": "consultar_empleado → registrar_novedad → interrupt → retoma → registrada"}
```
`tipo`: `consulta` | `aprobada_retomada` | `rechazada` | `limite`. `guion_aprobacion` se usa solo con
`--sin-modelo`; en la corrida real aprueba o rechaza una persona en la terminal. La demo guarda, además, la salida
de `estado(thread_id)` antes de retomar c3.

### Bitácora (`docs/bitacora_pe4.md`)
Los 3 prompts son A1, A2 y A3 tal como se pegaron en Cursor. Claudio guarda la respuesta de Cursor en cada paso. El
error lo anota quien lo detecta (Claude al revisar la pista A, un test o la corrida en Windows), con el commit que lo
corrige.

### Variables de entorno nuevas (solo nombres en `.env.example`)
`MAX_PASOS_AGENTE` (vacío = 6) · `RUTA_SISTEMA_DB` (vacío = `datos/sistema_liquidacion.db`) · `RUTA_CHECKPOINTS`
(vacío = `datos/checkpoints_agente.db`). `.gitignore` suma `datos/*.db`. Ningún otro `getenv` nuevo.

### Dependencias nuevas
`langgraph>=1.2,<2` · `langgraph-checkpoint-sqlite>=3.1,<4` · `mcp>=2.3,<3` (SDK v2: la clase es `MCPServer` y el
cliente `Client`; `mcp.server.fastmcp` ya no existe).

### Mermaid
`python -m src.agente.grafo --mermaid` escribe `docs/grafo_agente.mmd` con `grafo.get_graph().draw_mermaid()`; un test
verifica que el archivo coincide con el grafo y que tiene los 4 nodos con sus identificadores.

### Dueños de cada archivo (para trabajar en paralelo sin pisarse)
| Archivos | Dueño |
|---|---|
| `docs/contrato_pe4.md`, `docs/plan_pe4.md`, `requirements.txt`, `.env.example`, `.gitignore`, `README.md`, `CLAUDE.md`, `src/reglas.py`, `src/contrato.py` (solo si hay que exponer una constante), `src/sistema/modelo.py`, `src/agente/modelos.py`, `src/agente/api.py` (stub) | Paso 0 y 0b, y después solo I1 |
| `src/sistema/repositorio.py`, `src/sistema/semilla.py`, `src/mcp_servidor/*`, `scripts/cliente_mcp.py`, `docs/mcp.md`, `tests/test_sistema.py`, `tests/test_mcp_servidor.py`, `tests/test_cliente_mcp.py` | Pista A (Cursor) |
| `src/agente/*` (menos `modelos.py`), `src/prompts/agente_*.txt`, `docs/grafo_agente.mmd`, `tests/test_agente*.py`, `tests/test_grafo_mermaid.py` | Pista B (Claude Code · Opus) |
| `datos/conversaciones_pe4.json`, `scripts/demo_agente.py`, `scripts/generar_pdf_pe4.py`, `scripts/evidencia_pe4.py`, `docs/ajustes_pe3.md`, `tests/test_evidencia_pe4.py` | Pista C (Claude Code · Sonnet) |
| `docs/decisiones_pe4.md`, `docs/bitacora_pe4.md` (contenido) | Claude (chat) escribe, Claude Code · Sonnet sube (P1) |
| `resultados/pe4/*` | Claudio (corrida real) |
