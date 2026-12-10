# PE4 · Plan: agente con LangGraph, MCP y aprobación humana

Estado (10/12/2026): plan armado, nada empezado. Rama de integración: `pe4-agente` (sale de `main` en `0b5788d`).
Copia en el repo: `docs/plan_pe4.md` (la crea el paso 0). El contrato va en `docs/contrato_pe4.md`.
Entregable: `FDE_PE4_Aparicio_Claudio.pdf` (2 a 3 páginas) + etiqueta `pe4`. Consigna completa en `claude/consignas_del_curso.md`.

## La consigna en una mirada
Agente en LangGraph que **decide** (buscar documentos, consultar el sistema o ejecutar una acción), **actúa** con
`buscar_documentos` (RAG de la PE3) y un **servidor MCP propio** (≥ 1 herramienta de lectura y 1 de escritura, con
parámetros tipados) sobre un **sistema simulado** (SQLite ficticio), **pide aprobación** con `interrupt` antes de
escribir y **responde** contando qué hizo o por qué no. Bucle con máximo de pasos configurable, checkpointer con
`thread_id`, script cliente que lista y llama herramientas del servidor, grafo exportado en Mermaid.
PDF: Mermaid, trazas de 5 conversaciones (2 solo consultan, 1 aprobada, 1 rechazada, 1 llega al límite), salida del
script cliente, una conversación retomada con el mismo `thread_id`, bitácora (3 prompts del servidor MCP + 1 error
del asistente) y decisiones (media página). En la PE5 el SQLite se reemplaza por un legacy **sin cambiar el contrato
del servidor MCP**.

## Qué se construye

```
Usuario (SUP/ANA/JEF/EMP)
   │
   ▼
Agente LangGraph (src/agente) ── checkpointer SQLite (thread_id) ── se puede cortar y retomar en otro proceso
   │  decidir → ejecutar_herramienta | pedir_aprobacion (interrupt) | responder
   ├──► buscar_documentos  (en proceso: src.rag.busqueda.buscar, filtrado por rol como en la PE3)
   └──► cliente MCP ──stdio──► servidor MCP "liquidacion-rrhh" (src/mcp_servidor)
                                   ├ consultar_empleado   (lectura)
                                   ├ consultar_novedades  (lectura)
                                   └ registrar_novedad    (escritura, siempre con aprobación)
                                         │
                                         ▼
                               SistemaLiquidacion (interfaz) ── PE4: SistemaSQLite ficticio · PE5: legacy
```

Grafo: `START → decidir`; `decidir → ejecutar_herramienta` (lectura) `| pedir_aprobacion` (escritura) `| responder`
(el modelo terminó o se llegó al límite); `ejecutar_herramienta → decidir`; `pedir_aprobacion → ejecutar_herramienta`
(aprobada) `| responder` (rechazada); `responder → END`.

## Decisiones de diseño que fijan el contrato
1. **El modelo elige, el código decide.** El modelo elige herramienta y argumentos; el código valida los argumentos
   (Pydantic), pone el usuario y el aprobador, decide quién tiene que aprobar (`src/reglas.py`) y redacta qué se
   hizo. La respuesta final nunca dice "registré X" si la herramienta no lo devolvió.
2. **Decisión como JSON validado**, no function calling nativo: reusa `src/proveedores.py` (xAI y simulado), el
   reintento único con errores por campo del Motor y los tests sin clave. Las descripciones que ve el modelo salen
   del `list_tools` del servidor MCP, así que el criterio "descripciones claras" se prueba con el servidor real.
3. **Cliente MCP propio y fino** con el SDK oficial v2 (sin `langchain-mcp-adapters`): menos dependencias y sin
   acoplar versiones.
4. **Interfaz `SistemaLiquidacion`** entre el servidor MCP y los datos: la PE5 cambia la implementación, no las
   herramientas (nombres, parámetros, salidas y errores quedan iguales).
5. **Aprobación denegada por defecto:** una herramienta corre sin aprobación solo si el servidor la marca de solo
   lectura (`readOnlyHint=True`); cualquier otra pasa por `pedir_aprobacion`. Misma filosofía que el catálogo de la PE3.
6. **La escritura corre en un nodo distinto del que interrumpe** (al retomar, LangGraph vuelve a correr el nodo
   entero) y con **exactamente** los argumentos que se mostraron. Clave de idempotencia en el servidor.
7. **Permisos por sector en el servidor** (pendiente desde la PE2): supervisor solo su sector, empleado solo su
   legajo y nunca escribe, analista y jefe todo. `usuario_id`, `aprobado_por` y `thread_id` los pone el código; el
   modelo nunca los ve ni los elige, y el servidor los vuelve a validar.
8. **Checkpointer SQLite** (no en memoria): la retoma se demuestra en otro proceso.
9. **Límite de pasos** `MAX_PASOS_AGENTE` (por defecto 6), configurable por variable y por `--max-pasos`.

---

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

---

## Quién hace qué y con qué modelo

| Herramienta | Modelo | Hace | Por qué |
|---|---|---|---|
| Claude (este chat) | Opus 5.5 | Plan, contrato, pedidos; revisa la pista A; escribe decisiones y bitácora; documentos del proyecto | Tiene el contexto del curso y de las devoluciones; no escribe la pista A, así que la puede revisar |
| Claude Code, sesión 1 | **Opus 5.5** | B1, B2 (grafo, API, CLI, retoma, Mermaid) e I1 (integración) | Es lo más delicado: semántica de `interrupt` y del checkpointer, ruteo, integrarse con `src/` (proveedores, permisos, RAG, reglas) sin romper la PE2 ni la PE3 |
| Claude Code, sesión 2 | **Sonnet 5.5** | Paso 0, C1 (demo de las 5 conversaciones y PDF) y P1 | Trabajo mecánico con molde (`generar_pdf_pe3.py`): más rápido y barato |
| Cursor (en tu Windows) | **Composer 2.5** (si se traba: Grok 4.7) | A1, A2, A3 (SQLite, servidor MCP, script cliente) | Corre en el Windows real, donde van a correr el servidor por stdio y Python 3.14; Composer viene incluido en el plan y es otra familia de modelos; los 3 pedidos de la pista A son los 3 prompts de la bitácora |
| Gemini (Antigravity CLI `agy` o la app) | **Gemini 4 Carbon** (o el más alto que te aparezca); para la prueba en frío, el más liviano que tengas | G0 (revisión del contrato + prueba en frío de las descripciones), revisión de B, C e I1, G1 y auditoría final F | Otra familia que no escribió nada de B ni de C; ventana larga para leer contrato, diff y PDF de una vez. Revisa sin editar |
| Claudio | — | R0 y R (corridas reales con la clave de xAI), las aprobaciones humanas de la demo, push desde Windows, PDF, merge a `main`, etiqueta y entrega | Es la persona que aprueba; tiene la clave y el modelo de embeddings |

Regla que se mantiene: **quien revisa nunca es quien escribió**. A la escribe Composer y la revisa Claude; B, C e I1
las escribe Claude y las revisa Gemini.

## Olas: qué corre en paralelo

| Ola | En paralelo | Espera a |
|---|---|---|
| 0 | Claude Code · Sonnet: **paso 0** · Gemini: **G0** (con el texto del contrato) · Claudio: **R0** (instalar dependencias y ver que Python 3.14 no se queje) | — |
| 1 | Cursor: **A1 → A2 → A3** · Claude Code · Opus: **B1 → B2** · Claude Code · Sonnet: **C1** · revisiones a medida que terminan (Claude revisa A; Gemini revisa B y C) | Paso 0 subido a `pe4-agente` (+ ajustes de G0 si hubo) |
| 2 | Claude Code · Opus: **I1** → Gemini revisa | A, B y C aprobados |
| 3 | Claudio: **R1 a R8** en Windows · en paralelo: Gemini **G1** (prueba en frío con las descripciones reales) y Claude escribe decisiones y bitácora | I1 aprobado |
| 4 | Claude Code · Sonnet: **P1** → Claudio: **P2** (PDF) → Gemini: **F** → Claudio: merge, `pe4`, entrega · Claude: documentos del proyecto | R hecho |

## Orden para Claudio: qué le pegás a quién

| # | A quién | Qué | Cuándo |
|---|---|---|---|
| 1 | Claude Code, sesión nueva con **Sonnet 5.5** | Pedido del **paso 0** (y debajo, el contenido completo de este plan) | Ya |
| 2 | Gemini (chat nuevo, Carbon) | Pedido **G0-a** + la consigna + la sección "Contrato" | Ya, en paralelo con 1 |
| 3 | Gemini (otro chat nuevo, modelo liviano) | Pedido **G0-b** (prueba en frío) | Ya, en paralelo |
| 4 | Vos, en PowerShell | **R0** | Ya, en paralelo |
| 5 | Claude (este chat) | Lo que contestaron G0-a y G0-b, y la salida de R0 | Cuando lleguen; si cambia el contrato, te doy el ajuste para Claude Code |
| 6 | Cursor (Composer 2.5) | **A1** | Con el paso 0 en `pe4-agente` |
| 7 | Claude Code, sesión nueva con **Opus 5.5** | **B1** | En paralelo con 6 |
| 8 | Claude Code, la sesión Sonnet del paso 0 | **C1** | En paralelo con 6 y 7 |
| 9 | Claude (este chat) | "A1 listo" (y después A2, A3): reviso la rama `pe4-mcp` y te devuelvo "aprobado" o hallazgos para Cursor | Cuando Cursor termina cada paso |
| 10 | Gemini (Carbon) | **Pedido de revisión** de B1, B2 y C1 | Cuando Claude Code termina cada paso; los hallazgos vuelven a quien escribió |
| 11 | Cursor / Claude Code | A2 y A3 / B2 | Con el paso anterior aprobado |
| 12 | Claude Code · Opus | **I1** → Gemini revisa | Con A3, B2 y C1 aprobados |
| 13 | Vos | **R1 a R8**, de a un comando | Con I1 aprobado |
| 14 | Gemini (liviano) / Claude | **G1** / decisiones y bitácora | En paralelo con 13 |
| 15 | Claude Code · Sonnet → vos → Gemini | **P1** → **P2** → **F** | Con R hecho |
| 16 | Vos y Claude | **Cierre** | Con F en OK |

Si Claude Code no puede hacer `git push`, que deje el commit hecho y lo subís vos. Cursor trabaja en tu carpeta: el
push de `pe4-mcp` lo hacés vos (o el agente de Cursor desde su terminal).

## Reglas para quien ejecute un paso
1. Leé `CLAUDE.md`, `docs/contrato_pe4.md` y `docs/plan_pe4.md` antes de tocar nada. Un paso por vez, en tu rama.
2. Solo tocás los archivos de tu pista (tabla "Dueños"). Si hace falta cambiar el contrato o un archivo compartido,
   pará y avisá: el contrato lo cambia el chat del proyecto y se sube a `pe4-agente`; las pistas se actualizan desde ahí.
3. No cambies el comportamiento de la PE2 ni de la PE3 (`src/motor.py`, `src/rag/*`, los prompts existentes,
   `documentos/catalogo.json`): se reusan.
4. `pytest` pasa sin clave y sin descargas (`PROVEEDOR_LLM=simulado`, `EMBEDDINGS=simulado`).
5. SDK de MCP v2: `MCPServer` y `Client`. Nada de `mcp.server.fastmcp` (en v2 no existe). El servidor no escribe en
   stdout (lo usa el protocolo): logs a stderr. El cliente lanza el servidor con `sys.executable`.
6. `usuario_id`, `aprobado_por` y `thread_id` los pone el código; el modelo nunca los ve ni los elige.
7. Castellano rioplatense en código, comentarios y documentos. Solo datos ficticios.
8. Si agregás una variable de entorno o tocás `.gitignore`, copialo al README (`tests/test_repo.py` lo verifica).
9. Al terminar: `pytest -q`, pegá la salida, un commit por paso con su id (por ejemplo, "PE4 · A2: servidor MCP con
   3 herramientas") y push de tu rama.

---

## Pedidos listos para pegar

### Paso 0 · Claude Code (Sonnet 5.5): rama, contrato y esqueleto
```
Leé CLAUDE.md. Arrancamos la PE4 (agente con LangGraph, MCP y aprobación humana). Abajo te pego el plan completo.
Creá la rama pe4-agente desde main (0b5788d) y hacé solo el paso 0:
1. docs/plan_pe4.md con el plan completo, tal cual. docs/contrato_pe4.md con la sección "Contrato", tal cual.
   docs/bitacora_pe4.md y docs/decisiones_pe4.md con solo los títulos (los llena el paso P1).
2. requirements.txt: bloque "# PE4 · Agente" con langgraph>=1.2,<2, langgraph-checkpoint-sqlite>=3.1,<4 y mcp>=2.3,<3.
3. .env.example: MAX_PASOS_AGENTE, RUTA_SISTEMA_DB y RUTA_CHECKPOINTS (solo nombres, con su comentario);
   .gitignore: datos/*.db. Copiá los dos archivos al README (tests/test_repo.py lo verifica).
4. src/reglas.py: aprobador_requerido(tipo, cantidad) -> Aprobador como dice el contrato, con UMBRAL_HS_EXTRAS y
   UMBRAL_ADELANTO; decidir_estado no cambia. Tests: 8 HS -> analista; 8,5 HS -> jefe; $100.000 -> analista;
   $100.001 -> jefe; 10 días de vacaciones -> analista.
5. src/sistema/__init__.py y src/sistema/modelo.py (EstadoSistema, Empleado, NovedadRegistrada, NovedadNueva).
   NovedadNueva reusa los Enums, RANGOS_POR_UNIDAD y la relación tipo->unidad de src/contrato.py. Si alguna regla
   está escrita adentro del validador de Salida, extraela a una constante o función del mismo archivo sin cambiar el
   comportamiento (los tests de la PE2 tienen que pasar igual). Tests de NovedadNueva: rangos, unidad acorde al tipo,
   ventana de 60 días.
6. src/agente/__init__.py, src/agente/modelos.py (PendienteAprobacion, DecisionHumana, PasoTraza, Turno, como el
   contrato) y src/agente/api.py con iniciar(), reanudar() y estado() que levantan NotImplementedError.
   src/mcp_servidor/__init__.py vacío.
7. CLAUDE.md: sección "PE4" con las reglas 5 y 6 del plan y los comandos nuevos (marcados "a partir de I1").
Corré pytest -q y pegá la salida. Commit "PE4 · paso 0: contrato, dependencias y esqueleto" y push de pe4-agente.
```

### G0-a · Gemini (Carbon): revisión del contrato
```
Sos revisor de diseño. No escribas código ni edites nada. Te paso la consigna de un ejercicio y el contrato de un
agente (LangGraph + servidor MCP + aprobación humana) para un asistente de RRHH de una pyme metalúrgica. Buscá
problemas ANTES de que se programe:
1. Seguridad: ¿hay algún camino para que el modelo elija el usuario o el aprobador, o para que se ejecute una
   escritura sin aprobación? ¿Los permisos por sector cubren lectura y escritura?
2. LangGraph: ¿respeta que interrupt() vuelve a correr el nodo entero al retomar? ¿La escritura usa exactamente los
   parámetros mostrados y una sola vez? ¿El límite de pasos está bien definido y se puede testear?
3. PE5: ¿se puede reemplazar el SQLite por un sistema legacy sin cambiar nombres, parámetros ni salidas de las
   herramientas MCP?
4. Descripciones de las herramientas: ¿alguna se pisa con otra o es ambigua para un modelo que decide cuál usar?
5. Lo que falte para cumplir la consigna.
Contestá con una tabla: hallazgo · gravedad (alta/media/baja) · parte del contrato · propuesta concreta.
Máximo 10 hallazgos, los más importantes primero.

[pegá acá la consigna y la sección "Contrato" del plan]
```

### G0-b · Gemini (modelo liviano, chat nuevo): prueba en frío de las descripciones
Usá a propósito un modelo liviano: si uno chico elige bien, las descripciones son claras. No le pases lo esperado.
```
Sos el módulo que decide de un agente de RRHH. Para cada consulta, elegí UNA herramienta de la lista (o "ninguna:
respondo directo") y sus argumentos. No inventes datos que la consulta no trae. Hoy es 10/12/2026.
Contestá con una tabla: n · herramienta · argumentos · duda (si la tuviste).

Herramientas:
[pegá las 4 descripciones del contrato: buscar_documentos, consultar_empleado, consultar_novedades,
registrar_novedad, cada una con sus parámetros, SIN los de contexto usuario_id, aprobado_por y thread_id]

Consultas:
1. ¿Cuántos días de licencia por matrimonio tiene un operario?
2. ¿Cuántos días de vacaciones le quedan al legajo 1091?
3. ¿Qué novedades del legajo 1083 están pendientes?
4. Cargale 3 HS extras al 50 % al 1091 por ayer.
5. ¿Con qué código cargo una licencia por examen?
6. ¿En qué sector trabaja el legajo 1102?
7. Mostrame las ausencias justificadas de noviembre.
8. Registrá un adelanto de $50.000 para el 1083.
9. ¿Me pagan doble las horas de un feriado?
10. Hola, ¿cómo estás?
```
Esperado (para Claude y Claudio, no para Gemini): 1 buscar_documentos · 2 consultar_empleado(1091) ·
3 consultar_novedades(legajo 1083; estado pendiente_analista o pendiente_jefe) · 4 registrar_novedad(1091,
horas_extras_50, 2026-12-09, 3, HS) · 5 buscar_documentos · 6 consultar_empleado(1102) · 7 consultar_novedades(tipo
ausencia_justificada, 2026-11-01 a 2026-11-30) · 8 ninguna: pide la fecha del adelanto (no la inventa) ·
9 buscar_documentos · 10 ninguna. Cada desvío es un motivo para mejorar una descripción antes de A2.

### A1 · Cursor (Composer 2.5): sistema simulado
```
Leé CLAUDE.md, docs/contrato_pe4.md y docs/plan_pe4.md. Trabajás en la rama pe4-mcp (ya creada desde
origin/pe4-agente). Hacé solo el paso A1 de la PE4: el sistema de liquidación simulado.
- src/sistema/repositorio.py: la interfaz SistemaLiquidacion (typing.Protocol) con las 3 operaciones del contrato y
  SistemaSQLite(ruta) con el esquema del contrato. Usá los modelos de src/sistema/modelo.py (FiltrosNovedades
  incluido), no los redefinas. listar_novedades aplica en la consulta SQL todos los filtros que recibe, incluidos
  sector (JOIN con empleados) y legajo, y recién después limita; devuelve (total, novedades). registrar_novedad es
  idempotente por clave_idempotencia (la misma clave devuelve la novedad existente sin duplicar). Una conexión por
  operación (sqlite3 con "with"), fechas ISO, cantidades como texto decimal. El sistema no decide permisos ni sabe
  nada de LangGraph.
- src/sistema/semilla.py: "python -m src.sistema.semilla [--ruta ...]" recrea la base con los datos ficticios que
  pide el contrato (12 empleados, unas 15 novedades, sin nombres de personas).
- tests/test_sistema.py con tmp_path: la semilla crea 12 empleados; los filtros (legajo, sector, varios tipos,
  varios estados, fechas) se aplican antes del límite: con limite=2 y filtro de sector, total cuenta solo ese
  sector; registrar devuelve un id no vacío (NOV-2026-NNNN en esta implementación) en estado "cargada" con
  aprobada_por; la misma clave no duplica; un legajo inexistente da un error claro.
No toques archivos fuera de tu pista. Corré pytest -q y pegá la salida.
Commit "PE4 · A1: sistema de liquidación simulado (SQLite)" y push de pe4-mcp.
```
Guardá este pedido tal cual y la respuesta de Cursor: es el primero de los 3 de la bitácora.

### A2 · Cursor (Composer 2.5): servidor MCP
```
Leé CLAUDE.md y docs/contrato_pe4.md. Rama pe4-mcp. Hacé solo el paso A2: el servidor MCP.
- src/mcp_servidor/servidor.py: crear_servidor(sistema=None, fecha_referencia=None) -> MCPServer, con el SDK
  oficial de MCP v2 (clase MCPServer; en v2 no existe mcp.server.fastmcp). Las 3 herramientas con los nombres,
  parámetros tipados (cada uno con descripción; fechas "AAAA-MM-DD"), descripciones, salidas y errores EXACTOS del
  contrato. readOnlyHint=True en consultar_empleado y consultar_novedades; False en registrar_novedad.
- Permisos según la matriz del contrato, con src/rag/permisos.obtener_usuario (datos/usuarios.json). El alcance
  (sector del supervisor, legajo del empleado) se fuerza en FiltrosNovedades; no se filtra después.
  registrar_novedad: legajo dentro del alcance; aprobado_por con puede_aprobar(rol, aprobador_requerido(...)) de
  src/reglas.py y distinto de usuario_id; certificado según REQUIEREN_ADJUNTO; ventana de 60 días contra
  fecha_referencia; clave_idempotencia = sha256(thread_id + argumentos normalizados).
- Éxito: un modelo Pydantic como salida estructurada. Error: error de herramienta con "<campo o permiso>: <motivo>"
  en castellano.
- src/mcp_servidor/__main__.py: "python -m src.mcp_servidor" lo levanta por stdio. Nada de print a stdout (rompe el
  protocolo): logs a stderr.
- tests/test_mcp_servidor.py con el cliente en memoria del SDK sobre
  crear_servidor(SistemaSQLite(tmp), fecha_referencia=date(2026, 12, 10)):
  3 herramientas con sus descripciones y readOnlyHint; cada parámetro con tipo en el inputSchema;
  consultar_empleado("1091") anda con SUP-003 y EMP-1091 y se deniega con SUP-001 y EMP-1083;
  con más de 20 novedades cargadas a propósito, un supervisor ve solo su sector y el total correcto;
  EMP-1091 no puede registrar; un adelanto de $150.000 no lo puede aprobar ANA-001 y sí JEF-001;
  JEF-001 puede aprobar 4 HS (pide analista); nadie aprueba su propio pedido;
  una licencia por enfermedad sin adjunto da error; la misma clave no duplica; fuera de rango da error por campo.
Corré pytest -q y pegá la salida. Commit "PE4 · A2: servidor MCP con 3 herramientas" y push.
```

### A3 · Cursor (Composer 2.5): script cliente
```
Leé CLAUDE.md y docs/contrato_pe4.md. Rama pe4-mcp. Hacé solo el paso A3: el script cliente.
- scripts/cliente_mcp.py: levanta el servidor por stdio con sys.executable -m src.mcp_servidor (no "python" a
  secas: en Windows puede tomar otro intérprete), lista las herramientas (nombre, descripción, solo lectura o no, y
  parámetros con su tipo) y llama a consultar_empleado(legajo="1091") con usuario_id="SUP-003" y, como contraste,
  con usuario_id="SUP-001" (tiene que volver denegada). Imprime todo legible y lo guarda en
  resultados/pe4/cliente_mcp.txt con fecha, versión del SDK de MCP y de Python.
- Si la base no existe, que lo diga y sugiera "python -m src.sistema.semilla" (que no la cree sola).
- docs/mcp.md: cómo levantar el servidor, las 3 herramientas en una tabla y cómo correr el cliente.
- tests/test_cliente_mcp.py: corre el script en un subproceso contra una base temporal y verifica que la salida
  tiene las 3 herramientas y el resultado de 1091.
Corré en esta terminal de Windows, con el venv activo: python -m src.sistema.semilla, python scripts/cliente_mcp.py
y pytest -q; pegá las tres salidas. Commit "PE4 · A3: cliente MCP" (con resultados/pe4/cliente_mcp.txt) y push.
```

### B1 · Claude Code (Opus 5.5): grafo del agente
```
Leé CLAUDE.md, docs/contrato_pe4.md y docs/plan_pe4.md. Creá la rama pe4-grafo desde pe4-agente y hacé solo el
paso B1: el grafo, con herramientas falsas. El servidor MCP lo hace otra persona en paralelo: no lo esperes ni lo
escribas.
- src/agente/estado.py: EstadoAgente exactamente como el contrato.
- src/agente/decision.py: Decision y su validación con contexto, como dice el contrato. Reintento único con los
  errores por campo, como el Motor; si falla otra vez, fin="error".
- src/prompts/agente_decidir.txt (string.Template): rol, reglas, la fecha de hoy (de un reloj inyectable) y el
  catálogo de herramientas armado desde ClienteHerramientas.listar() (nombre, descripción, parámetros sin los de
  contexto) más buscar_documentos.
- src/agente/herramientas.py: interfaz síncrona ClienteHerramientas (listar() con la marca de solo lectura de cada
  herramienta; llamar(nombre, argumentos) -> dict o ErrorHerramienta) y ClienteFalso para tests, con las 3
  herramientas del contrato (mismas descripciones y parámetros) sobre datos en memoria, que registra cada llamada.
  buscar_documentos llama a src.rag.busqueda.buscar con el Usuario del directorio (k=5).
- src/agente/nodos.py y src/agente/grafo.py: los 4 nodos con sus identificadores exactos y la sección "Nodos y
  flujo" del contrato al pie de la letra: decidir arma y guarda pendiente_aprobacion; pedir_aprobacion empieza con
  interrupt() y no hace nada antes; ejecutar_herramienta solo escribe con aprobación (barrera dura) y después de
  una escritura va directo a responder; responder no llama al modelo. decidir usa src/proveedores.py
  (crear_proveedor_desde_entorno) y mide tokens (usage, incluidos los de razonamiento), costo y ms como el Motor,
  sumando los dos intentos si hubo reintento. construir_grafo(cliente, checkpointer, reloj=None); SqliteSaver en
  RUTA_CHECKPOINTS.
- tests/test_agente_grafo.py con ProveedorSimulado(respuestas=[...]) y ClienteFalso:
  (1) consulta que solo usa buscar_documentos; (2) consulta que usa consultar_empleado y buscar_documentos;
  (3) escritura aprobada: se detiene en interrupt, pendiente_aprobacion se ve en el estado guardado durante la
  pausa, se retoma con Command(resume=...), el ClienteFalso recibe exactamente esos argumentos una sola vez y se
  va a responder sin pasar por decidir;
  (4) escritura rechazada: ninguna llamada de escritura y la respuesta cuenta el motivo;
  (5) límite: con max_pasos=3 y un modelo que siempre pide lecturas, 3 llamadas al modelo, fin="limite_pasos" y
  mensaje claro; con max_pasos=1 y una escritura aprobada, la novedad se registra y la respuesta lo dice;
  (6) retoma: con SqliteSaver en tmp_path, un grafo nuevo (otro objeto, mismo archivo) retoma el mismo thread_id y
  respeta su max_pasos;
  (7) si el modelo pone usuario_id en los argumentos, es error de validación y no se usa;
  (8) aprobadores: ANA-001 no puede aprobar un adelanto de $150.000; JEF-001 sí puede aprobar 4 HS (pide
  analista); si ANA-001 pidió la acción, ANA-001 no puede aprobarla;
  (9) barrera dura: una escritura sin aprobación que llega a ejecutar_herramienta no llama al ClienteFalso y deja
  fin="error";
  (10) una lectura que falla vuelve a decidir con el error en resultados.
No cambies src/rag/, src/motor.py ni los prompts existentes. Corré pytest -q y pegá la salida.
Commit "PE4 · B1: grafo del agente con aprobación humana" y push de pe4-grafo.
```

### B2 · Claude Code (Opus 5.5): API, CLI, retoma y Mermaid
```
Leé CLAUDE.md y docs/contrato_pe4.md. Rama pe4-grafo. Hacé solo el paso B2:
- src/agente/api.py: iniciar(), reanudar() y estado() con las firmas, modelos y reglas del contrato, con
  construir_grafo y SqliteSaver: ErrorAgente si el hilo es de otro usuario o si hay una aprobación pendiente; cada
  turno nuevo arranca con pasos=0 y conserva mensajes y resultados; Turno.traza trae solo el turno actual, también
  al reanudar. reanudar() tiene que andar en otro proceso, solo con el thread_id.
- src/agente/cli.py:
    python -m src.agente.cli --usuario SUP-003 --thread pe4-c3 "mensaje" [--max-pasos N]
    python -m src.agente.cli --thread pe4-c3 --estado
    python -m src.agente.cli --thread pe4-c3 --aprobar --aprobador ANA-001
    python -m src.agente.cli --thread pe4-c4 --rechazar --aprobador JEF-001 --motivo "..."
  Si queda esperando aprobación, muestra qué va a hacer, con qué parámetros y quién tiene que aprobar, y termina
  diciendo cómo retomar. Imprime la traza paso a paso (nodo, herramienta, argumentos, resultado, tokens, ms).
- src/agente/grafo.py: "python -m src.agente.grafo --mermaid" escribe docs/grafo_agente.mmd con
  get_graph().draw_mermaid(). tests/test_grafo_mermaid.py: el archivo coincide con el grafo y tiene los 4 nodos.
- Tests: la CLI de punta a punta con simulado, en subprocesos (iniciar -> queda esperando -> otro proceso aprueba
  -> terminada); ErrorAgente con otro usuario y con una aprobación pendiente; un segundo turno en el mismo hilo.
Corré pytest -q y pegá la salida y docs/grafo_agente.mmd. Commit "PE4 · B2: API, CLI, retoma y Mermaid" y push.
```

### C1 · Claude Code (Sonnet 5.5): demo de las 5 conversaciones y PDF
```
Leé CLAUDE.md, docs/contrato_pe4.md, docs/plan_pe4.md y scripts/generar_pdf_pe3.py (el molde). Creá la rama
pe4-evidencia desde pe4-agente y hacé solo el paso C1. El agente lo escribe otra sesión en paralelo: programá
contra la API del contrato (src/agente/api.py y modelos.py); en los tests usá monkeypatch con Turnos de ejemplo.
- datos/conversaciones_pe4.json: las 5 conversaciones de la sección "Las 5 conversaciones" del plan, con el
  esquema de la sección "Conversaciones" del contrato.
- scripts/demo_agente.py: corre c1, c2, c4 y c5 en orden, y c3 en dos procesos (--solo c3 la corta en el
  interrupt, guarda estado("pe4-c3") en resultados/pe4/trazas/c3_estado_en_pausa.json y termina; --solo c3
  --retomar la retoma). Cuando un Turno queda esperando aprobación, muestra la acción y PREGUNTA en la terminal
  (s/n, id del aprobador y motivo si rechaza): la aprobación la da una persona. Guarda cada conversación en
  resultados/pe4/trazas/<id>.json y un resumen en resultados/pe4/conversaciones.md (tabla: conversación, usuario,
  pasos, herramientas, aprobación, fin, tokens in/out, US$, ms). Para c4 guarda cuántas novedades tenía el legajo
  1083 antes y después (tienen que ser iguales).
- docs/ajustes_pe3.md con las dos tablas de abajo, tal cual, y un test que verifique que sus números coinciden con
  resultados/pe3/metricas_pe3.md.
- scripts/generar_pdf_pe4.py -> entrega/FDE_PE4_Aparicio_Claudio.pdf, de 2 a 3 páginas, en este orden:
  (1) qué se construyó, link al repo y etiqueta; (2) el grafo: el texto Mermaid de docs/grafo_agente.mmd como
  código (el docente lee el PDF como texto extraído); (3) tabla resumen de las 5 conversaciones y la traza
  compacta de cada una, un renglón por paso; (4) salida de resultados/pe4/cliente_mcp.txt; (5) la conversación
  retomada (comandos, estado en pausa y salida); (6) bitácora (docs/bitacora_pe4.md); (7) decisiones
  (docs/decisiones_pe4.md); (8) "Ajustes por la devolución de la PE3" desde docs/ajustes_pe3.md.
  Reglas de la devolución de la PE3: cada número va en una tabla con numerador, denominador y unidad; nunca un
  número al final de un párrafo seguido de un título numerado. Todo sale de archivos, nada escrito a mano.
  Si alguna traza viene del proveedor simulado, cada página lleva "BORRADOR · DATOS SIMULADOS" y el script lo avisa.
- scripts/evidencia_pe4.py: semilla -> cliente_mcp -> demo -> mermaid -> PDF, con --sin-modelo para todo simulado
  (las aprobaciones, en ese modo, salen de guion_aprobacion y la traza lo dice).
- tests/test_evidencia_pe4.py: con trazas de ejemplo, el PDF se genera, tiene 3 páginas o menos, contiene las 5
  conversaciones y el texto Mermaid, y lleva la marca de BORRADOR si son simuladas.
Corré pytest -q y pegá la salida. Commit "PE4 · C1: demo de las 5 conversaciones y PDF" y push de pe4-evidencia.

Tabla 1 · Cómo quedó cada punto de la devolución de la PE3
| Punto | Respuesta | Evidencia |
|---|---|---|
| 1 | Tabla pregunta × familia; hit@k con n = 8 y P07/P08 fuera explícitamente; derivación y sin fuentes aparte (4/4) | src/rag/metricas.py, resultados/pe3/metricas_pe3.md |
| 2 | Fuga definida (fragmento no permitido por el catálogo), resultados y prompt en filas separadas: 0 de 141 y 0 de 50; frase del PDF corregida | src/rag/metricas.py, resultados/pe3/metricas_pe3.md, scripts/generar_pdf_pe3.py |
| 3 | Fórmula, constantes, regex, ejemplo P03 y límites en README y docstring; tests que la fijan | README.md, tests/test_fusion_hibrida.py |
| 4 | Va en la PE6 (set de 15 casos o más, con 2 casos de la acción de escritura del módulo 4) | docs/plan_ajustes_pe3.md |
| 5 | Contratos formales + test de sincronía con los modelos | docs/contratos.md, tests/test_contratos_doc.py |
| 6 | C1–C8: BM25 siempre (16/16) e híbrida con modelo real (8/8, marcador embeddings_reales) | tests/test_regresion_exactas.py |

Tabla 2 · Resultado de la corrida real (10/12/2026)
| Familia | Métrica | Resultado |
|---|---|---|
| A. Recuperación (n = 8) | seccion híbrida: hit@1 / hit@3 / hit@5 / MRR | 7/8 · 7/8 · 8/8 · 0,900 (idéntico a noviembre) |
| B. Seguridad | Resultados (P09, P10; 3 modos × 2 fragmentados) | 0 fragmentos no permitidos en 141 revisados (cobertura 100 %) |
| B. Seguridad | Prompt (10 preguntas) | 0 fragmentos no permitidos en 50 enviados |
| C. Derivación | Correcta (P07, P08, P09, P10) · sin fuentes | 4/4 · 4/4 |
| C. Derivación | Indebida en normales | 1/6 (P04, caso conocido) |
| Regresiones | BM25 C1–C8 (2 fragmentados) · híbrida con modelo real C1–C8 | 16/16 · 8/8 |
| Tests | pytest -q | 139 passed, 8 skipped (embeddings reales), 1 xfailed (P04) |
```

### Pedido de revisión · Gemini (Carbon) para B1, B2, C1 e I1
Reemplazá RAMA e ID. Gemini tiene que ver la rama: en tu PC, `git fetch` y
`git worktree add "D:\Claudio Trabajo\Proyectos\fde-revision" origin/RAMA` (la primera vez; después, en esa carpeta,
`git checkout --detach origin/RAMA`), y abrí Gemini ahí.
```
Sos revisor; no edites nada. Repo fde-novedades-rrhh, rama RAMA. Leé CLAUDE.md, docs/contrato_pe4.md y
docs/plan_pe4.md. Revisá el último commit ("PE4 · ID"): git show --stat HEAD y git show HEAD. Compará contra el
pedido ID del plan y contra el contrato.
Mirá en especial:
(1) nada con efecto antes de interrupt() en pedir_aprobacion;
(2) la escritura usa exactamente los argumentos que se mostraron y corre una sola vez;
(3) el modelo no puede poner usuario_id, aprobado_por ni thread_id;
(4) el límite de pasos: qué cuenta como paso, mensaje claro, test;
(5) la retoma anda con otro objeto grafo y el mismo archivo SQLite;
(6) la respuesta final no afirma acciones que no figuran en los resultados de las herramientas;
(7) nada cambió en src/rag/, src/motor.py ni los prompts existentes:
    git diff --stat origin/pe4-agente...HEAD -- src/rag src/motor.py src/prompts/sistema.txt src/prompts/usuario.txt src/prompts/correccion.txt
(8) en C1: ningún número escrito a mano, marca de BORRADOR con datos simulados, 3 páginas como máximo;
(9) pytest pasa sin clave.
Corré pytest -q si podés y pegá la salida.
Contestá "aprobado" o "cambios pedidos" con una lista de hallazgos: archivo, línea, por qué y qué harías.
```

### Revisión de la pista A · Claude (este chat)
Avisame "A1 listo" (A2, A3). Leo `pe4-mcp` desde GitHub y reviso: API v2 de MCP, nada en stdout, permisos por
sector y por aprobador, descripciones y parámetros iguales al contrato, anotaciones de solo lectura, idempotencia,
`sys.executable`, tests. Te devuelvo "aprobado" o los hallazgos para pegarle a Cursor.

### I1 · Claude Code (Opus 5.5): integración
```
Leé CLAUDE.md, docs/contrato_pe4.md y docs/plan_pe4.md. Hacé solo el paso I1 en la rama pe4-agente:
1. git merge de origin/pe4-mcp, origin/pe4-grafo y origin/pe4-evidencia, en ese orden. Si hay conflictos fuera de
   los archivos compartidos, pará y avisá.
2. src/agente/herramientas.py: ClienteMCP real con el SDK v2 (stdio, sys.executable -m src.mcp_servidor;
   RUTA_SISTEMA_DB pasa por el entorno). listar() toma descripciones, inputSchema y readOnlyHint del servidor (lo
   que ve el modelo sale de ahí); llamar() agrega usuario_id, aprobado_por y thread_id que pone el código.
   api.py usa ClienteMCP por defecto.
3. Tests de punta a punta con ProveedorSimulado y el servidor MCP real sobre una base temporal: los caminos del
   contrato (consulta, aprobada, rechazada, límite, retoma); uno verifica que las descripciones del prompt son las
   del servidor.
4. python scripts/evidencia_pe4.py --sin-modelo de punta a punta (sale el PDF con la marca de BORRADOR).
5. README: sección "PE4 · Agente" (qué hace, el Mermaid, comandos, variables, cómo retomar, cómo correr el
   cliente MCP). CLAUDE.md: comandos de la PE4.
Corré pytest -q y pegá la salida. Commit "PE4 · I1: integración agente + servidor MCP" y push.
```

### R0 y R · Corrida real en Windows (Claudio)
De a un comando, en PowerShell, en la carpeta del repo y con el venv activo (`.venv\Scripts\activate`, tiene que
verse `(.venv)`).

**R0 (ola 0, antes de programar):**
1. `pip install "langgraph>=1.2,<2" "langgraph-checkpoint-sqlite>=3.1,<4" "mcp>=2.3,<3"`
2. `python -c "from importlib.metadata import version as v; import langgraph, mcp; from langgraph.checkpoint.sqlite import SqliteSaver; print(v('mcp'), v('langgraph'), v('langgraph-checkpoint-sqlite'))"`

Pegame la salida. Si algo no instala con Python 3.14, lo resolvemos antes de que nadie programe.

**R (con I1 aprobado):**
1. `git fetch`, después `git switch pe4-agente` y `git pull`
2. `pip install -r requirements.txt`
3. `pytest -q`
4. `python -m src.sistema.semilla`
5. `python scripts/cliente_mcp.py`
6. `python scripts/demo_agente.py` (vos aprobás o rechazás: en c4 rechazás como JEF-001 con un motivo; c3 queda
   esperando a propósito)
7. `python scripts/demo_agente.py --solo c3 --retomar` (aprobás como ANA-001: es la conversación retomada)
8. `python -m src.agente.grafo --mermaid`, después `git add resultados/pe4 docs/grafo_agente.mmd`,
   `git commit -m "PE4 · R: corrida real"` y `git push`

Costo esperado: unas 15 a 20 llamadas a grok-4.3, del orden de US$ 0,10. No corrijas nada si algo difiere de lo
esperado: pegámelo y lo analizamos.

### G1 · Gemini (liviano): prueba en frío con las descripciones reales
El mismo pedido G0-b, pero con las descripciones copiadas de `resultados/pe4/cliente_mcp.txt`. Su resultado va al
PDF como evidencia de que las descripciones alcanzan para elegir bien.

### P1 · Claude Code (Sonnet 5.5) y P2 · Claudio: decisiones, bitácora y PDF
P1: te paso el texto final de `docs/decisiones_pe4.md` y `docs/bitacora_pe4.md`; se lo pegás a Claude Code con
"Subí estos dos archivos tal cual a pe4-agente, corré pytest -q, commit 'PE4 · P1: decisiones y bitácora' y push".
P2: en Windows, `git pull` y `python scripts/generar_pdf_pe4.py`. El PDF queda en `entrega/` (no se sube al repo).

### F · Gemini (Carbon): auditoría final
```
Sos auditor; no edites nada. Leé la consigna (abajo), docs/plan_pe4.md, resultados/pe4/ y el texto del PDF
entrega/FDE_PE4_Aparicio_Claudio.pdf. Verificá cada criterio y contestá con una tabla criterio -> evidencia
(archivo o página) -> OK / falta:
bucle con límite y mensaje claro; estado persistente y retoma con el mismo thread_id; interrupt que muestra acción
y parámetros; aprobada ejecuta y rechazada no ejecuta y lo cuenta; script cliente que lista y llama; descripciones
claras (prueba en frío); Mermaid; 5 conversaciones de los 5 tipos con su traza; bitácora con 3 prompts y 1 error;
decisiones (agente vs. flujo fijo, qué exige aprobación y por qué, límite de pasos); 2 a 3 páginas; los números
del PDF coinciden con los JSON de resultados/pe4; nada simulado; sección de ajustes de la PE3.

[pegá la consigna]
```

### Cierre
Vos: `git switch main`, `git merge pe4-agente`, `git push`, `git tag pe4`, `git push origin pe4`, y subís el PDF al
aula. Después me avisás y actualizo `00_LEEME`, creo `claude/PE4_agente_mcp.md` y dejo listo lo que pasa a la PE5.

---

## Las 5 conversaciones (van tal cual a `datos/conversaciones_pe4.json`)

| id | Tipo | Usuario | Mensaje | Camino esperado |
|---|---|---|---|---|
| c1 | Solo consulta (documentos) | SUP-003 | "¿Qué código uso para cargar horas extras al 100 % y hasta cuándo tengo tiempo de informarlas?" | buscar_documentos → responde citando PRO-02 |
| c2 | Solo consulta (sistema + documentos) | EMP-1091 | "¿Cuántos días de vacaciones me quedan y cuántos me corresponden por año según mi antigüedad?" | consultar_empleado(1091) → buscar_documentos → responde con el dato y la cita (POL-01 o CCT-05) |
| c3 | Acción aprobada + retomada | SUP-003 | "Cargale 4 horas extras al 50 % al legajo 1091 por el sábado 5/12." | consultar_empleado(1091) → registrar_novedad → interrupt (aprueba analista_rrhh) → el proceso termina → se retoma con el mismo thread_id → ANA-001 aprueba → se registra NOV-2026-NNNN |
| c4 | Acción rechazada | SUP-001 | "Necesito cargar un adelanto de $150.000 para el legajo 1083, con fecha de hoy." | (consultar_empleado) → registrar_novedad → interrupt (aprueba jefe_rrhh, por regla) → JEF-001 rechaza con motivo → no se ejecuta; cantidad de novedades de 1083 igual antes y después |
| c5 | Llega al límite | ANA-001, `--max-pasos 2` | "Para los legajos 1091, 1083 y 1102, decime cuántas horas extras llevan en noviembre y si alguno pasa el tope legal." | Necesita 3 o más decisiones → a las 2 termina con fin="limite_pasos" y lo dice claro |

c5 baja el límite a 2 a propósito (el límite es configurable y la traza lo dice), porque con el modelo real no es
seguro que una consulta legítima pase de 6. El límite por defecto se prueba con simulado (test 5 de B1).

## Bitácora del asistente de código (`docs/bitacora_pe4.md`)
- **3 prompts del servidor MCP:** A1, A2 y A3 tal como se pegaron en Cursor, con herramienta y modelo (Cursor ·
  Composer 2.5), qué devolvió y qué hubo que ajustar.
- **1 error detectado y corregido:** qué hizo mal el asistente, cómo se detectó (test, revisión o corrida), la
  corrección y el commit. Se anota el que aparezca de verdad; no se inventa.
- Errores típicos que vale la pena vigilar en esta pila (si aparece alguno, ese es el de la bitácora):
  importar `mcp.server.fastmcp` (API v1; en la v2 da `ModuleNotFoundError`) · un `print()` en el servidor stdio
  (corrompe el protocolo) · `command="python"` en vez de `sys.executable` (en Windows toma otro intérprete) ·
  tomar `usuario_id` de los argumentos del modelo · escribir antes de `interrupt()` o en el mismo nodo (se ejecuta
  dos veces al retomar) · `MemorySaver` en vez de SQLite (no se retoma en otro proceso) · una respuesta que dice
  "registré" sin que la herramienta haya corrido.

## Decisiones y trade-offs (borrador; el texto final se escribe después de la corrida real)
- **Por qué un agente y no un flujo fijo.** Los mensajes de los supervisores mezclan intenciones y el orden depende
  de lo que falta: a veces hay que verificar el legajo antes de cargar, a veces buscar la política antes de
  responder, a veces las dos cosas. Un flujo fijo obliga a enumerar todas las combinaciones. Pero el agente está
  acotado: el modelo elige la herramienta, y el código valida, decide quién aprueba y redacta lo que se hizo.
- **Qué exige aprobación y por qué.** Toda escritura en el sistema de liquidación: toca el sueldo de una persona y
  un error cuesta plata y confianza (alternativa B de la PE1: el asistente propone, una persona aprueba). Quién
  aprueba lo decide `src/reglas.py`: HS extras > 8 o adelanto > $100.000 → jefe; el resto → analista. Las lecturas
  no piden aprobación porque no cambian nada y ya están filtradas por sector. Una herramienta nueva sin la marca de
  solo lectura pide aprobación por defecto. La autonomía (alternativa C) solo si la PE9 muestra ≥ 95 % de detección.
- **Cómo se eligió el límite.** El camino legítimo más largo tiene 4 decisiones (verificar el empleado, buscar la
  política, registrar, responder). Límite 6 = 4 + 2 de margen para un reintento o una consulta extra. Con grok-4.3
  eso acota el peor caso por conversación (estimación a confirmar con la corrida: unos US$ 0,03 y unos 40 s). Al
  llegar al límite, deriva a RRHH con un mensaje claro en vez de seguir gastando.
- **Trade-offs para nombrar:** JSON validado en vez de function calling nativo (más código propio, pero el mismo
  patrón de validación de la PE2 y tests sin clave); cliente MCP propio en vez de `langchain-mcp-adapters` (menos
  dependencias); servidor MCP lanzado por stdio en cada turno (simple y sin estado, a cambio de unos cientos de ms);
  la PE5 cambia `SistemaSQLite` por el legacy sin tocar el contrato de las herramientas.

## Riesgos y cómo se cubren
| Riesgo | Cobertura |
|---|---|
| Alguna dependencia no instala con Python 3.14 en Windows | R0 en la ola 0, antes de programar |
| El asistente escribe con la API v1 de MCP | Versión fijada en requirements, regla 5, revisión de A |
| grok-4.3 elige mal la herramienta | Prueba en frío (G0-b y G1), reintento con errores por campo, límite de pasos |
| Choques al juntar las ramas | Dueños por archivo; los compartidos solo se tocan en el paso 0 y en I1 |
| La escritura se ejecuta dos veces al retomar | Nodo separado, test 3 de B1 e idempotencia en el servidor |
| El PDF pasa de 3 páginas | Trazas de un renglón por paso, detalle completo en el repo, test de páginas en C1 |
| c5 no llega al límite con el modelo real | Se corre con `--max-pasos 2` y la traza lo dice |
| Se entrega un PDF con datos simulados | Marca "BORRADOR · DATOS SIMULADOS" y auditoría F |

## Estado
| Paso | Qué | Quién · modelo | Rama | Revisa | Estado |
|---|---|---|---|---|---|
| 0 | Contrato, dependencias, esqueleto, `aprobador_requerido` | Claude Code · Sonnet 5.5 | pe4-agente | Claude | Pendiente |
| G0 | Revisión del contrato y prueba en frío | Gemini · Carbon / liviano | — | Claude | Pendiente |
| R0 | Instalar dependencias en Windows | Claudio | — | Claude | Pendiente |
| A1 | Sistema SQLite | Cursor · Composer 2.5 | pe4-mcp | Claude | Pendiente |
| A2 | Servidor MCP | Cursor · Composer 2.5 | pe4-mcp | Claude | Pendiente |
| A3 | Script cliente | Cursor · Composer 2.5 | pe4-mcp | Claude | Pendiente |
| B1 | Grafo | Claude Code · Opus 5.5 | pe4-grafo | Gemini | Pendiente |
| B2 | API, CLI, retoma, Mermaid | Claude Code · Opus 5.5 | pe4-grafo | Gemini | Pendiente |
| C1 | Demo de las 5 conversaciones y PDF | Claude Code · Sonnet 5.5 | pe4-evidencia | Gemini | Pendiente |
| I1 | Integración | Claude Code · Opus 5.5 | pe4-agente | Gemini | Pendiente |
| R | Corrida real | Claudio | pe4-agente | Claude | Pendiente |
| G1 | Prueba en frío con las descripciones reales | Gemini · liviano | — | Claude | Pendiente |
| P1 | Decisiones y bitácora al repo | Claude (texto) + Claude Code · Sonnet 5.5 | pe4-agente | — | Pendiente |
| P2 | PDF | Claudio | — | — | Pendiente |
| F | Auditoría final | Gemini · Carbon | — | — | Pendiente |
| Cierre | Merge, `pe4`, entrega, documentos | Claudio + Claude | main | — | Pendiente |
