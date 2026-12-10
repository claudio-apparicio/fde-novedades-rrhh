# Contratos del RAG (PE3)

Contratos formales de las tres funciones del RAG, sacados del código (no de memoria). Si cambia una firma o
un modelo, este archivo se actualiza en el mismo commit: `tests/test_contratos_doc.py` falla si un campo de
`FragmentoRecuperado`, `Fuente` o `RespuestaRAG`, o una clave de `Fragmento.metadatos()`, no aparece acá
entre backticks.

Convenciones: **obligatorio** = sin valor por defecto; **opcional** = tiene valor por defecto (se indica).

---

## 1. `ingestar()` · `src/rag/ingesta.py`

```python
def ingestar(carpeta: Path = DIR_DOCUMENTOS, config: str = "seccion", *, cliente=None,
             embeddings: Optional[FuncionEmbeddings] = None, mostrar: bool = False)
```

### Entradas

| Parámetro | Tipo | Oblig. | Por defecto | Validación |
|---|---|---|---|---|
| `carpeta` | `Path` | opcional | `documentos/` (`DIR_DOCUMENTOS`) | tiene que tener `catalogo.json` y los archivos que lista |
| `config` | `str` | opcional | `"seccion"` | una clave de `CONFIGS_FRAGMENTADO`: `"seccion"` (hasta 900 caracteres, por párrafos, sin solape) o `"fijo300"` (ventanas de 300 con 60 de solape) |
| `cliente` | cliente de ChromaDB | opcional, solo por nombre | `crear_cliente()`: `PersistentClient` en `INDICE_DIR` o `indice/` | — |
| `embeddings` | `FuncionEmbeddings` | opcional, solo por nombre | `crear_embeddings_desde_entorno()` (`EMBEDDINGS` = `local` o `simulado`) | `EMBEDDINGS` con otro valor → `ValueError` |
| `mostrar` | `bool` | opcional, solo por nombre | `False` | si es `True`, imprime el resumen por documento |

### Salida

La colección de ChromaDB `documentos_<config>` (por ejemplo `documentos_seccion`), **recreada desde cero**
(si existía, se borra). Metadatos de la colección: `hnsw:space = "cosine"`, la `config`, el nombre de los
`embeddings` y los parámetros de la configuración de fragmentado.

Cada fragmento se guarda con `id` = `<DOC>#<nnn>` (por ejemplo `CRI-03#006`), el texto, su vector (que se
calcula sobre `título del documento · sección` + texto) y estos metadatos, **todos obligatorios** (son las
claves de `Fragmento.metadatos()` en `src/rag/documentos.py`):

| Clave | Tipo | Qué es |
|---|---|---|
| `documento` | str | código del documento (`CRI-03`) |
| `titulo_documento` | str | título del catálogo |
| `seccion` | str | título de la sección de la que sale el fragmento |
| `roles` | str | roles que lo pueden leer, separados por coma |
| `fragmento_id` | str | igual al id (`CRI-03#006`) |
| `orden` | int | número de fragmento dentro del documento (desde 1) |
| `config` | str | configuración de fragmentado |
| `archivo` | str | nombre del archivo de origen |
| `version` | str | versión del catálogo (`""` si no tiene) |
| `caracteres` | int | largo del texto |
| `rol_supervisor`, `rol_analista_rrhh`, `rol_jefe_rrhh`, `rol_empleado` | bool | un booleano por rol: es lo que usa el filtro `where` de la búsqueda |

### Errores

- `ValueError` si `config` no existe.
- `ValueError` si una sección del catálogo **amplía** los roles de su documento (una sección solo restringe).
- `ValueError` si un documento del catálogo no tiene roles, o tiene roles que no están en `roles_validos`.
- `ValueError` si el catálogo restringe una sección que no existe en el archivo.
- Un archivo `.md` o `.txt` de la carpeta que **no figura en el catálogo no se ingesta** (denegado por defecto):
  no es un error, se registra un aviso en el log.

### Garantías

- **Ningún fragmento cruza una sección**: el fragmentado se hace sección por sección, así un fragmento nunca
  mezcla texto con permisos distintos.
- **Ningún fragmento pasa `max_caracteres`** de su configuración (900 o 300).
- Los roles de cada fragmento son los de su sección (`rol_<rol>` = `true` solo para esos roles).
- El resultado no depende de corridas anteriores: la colección se recrea.

---

## 2. `buscar()` · `src/rag/busqueda.py`

```python
def buscar(consulta: str, usuario: Usuario, k: int = 3, modo: Modo = "hibrida",
           buscador: Optional[Buscador] = None) -> list[FragmentoRecuperado]
```

Es un atajo a `Buscador.buscar(consulta, usuario, k, modo, candidatos=CANDIDATOS)`.

### Entradas

| Parámetro | Tipo | Oblig. | Por defecto | Validación |
|---|---|---|---|---|
| `consulta` | `str` | obligatoria | — | ninguna |
| `usuario` | `Usuario` (`src/rag/permisos.py`) | obligatorio | — | tiene que ser un `Usuario`; si no, `TypeError`. El rol sale de ese objeto, que se obtiene del directorio (`obtener_usuario()`) |
| `k` | `int` | opcional | **3** (ojo: `responder()` usa **5**) | ninguna |
| `modo` | `"hibrida"`, `"vectorial"` o `"bm25"` | opcional | `"hibrida"` | es un `Literal`: no se valida al ejecutar |
| `buscador` | `Buscador` | opcional | `buscador_por_defecto()`: abre el índice ya ingestado con `FRAGMENTADO`, la ganadora de `resultados/pe3/medicion_rag.json` o `"seccion"` | — |

### Salida

`list[FragmentoRecuperado]` con **como máximo `k`** elementos, **ordenada por `puntaje` descendente**. Lista
vacía si el rol no puede leer ningún fragmento.

`FragmentoRecuperado`:

| Campo | Tipo | Oblig. | Qué es |
|---|---|---|---|
| `documento` | str | sí | código del documento |
| `fragmento_id` | str | sí | id del fragmento (`POL-01#004`) |
| `texto` | str | sí | texto del fragmento |
| `puntaje` | float | sí | ver abajo; redondeado a 5 decimales |
| `seccion` | str | sí | título de la sección |
| `titulo_documento` | str | sí | título del documento |
| `roles` | str | sí | roles que lo pueden leer, separados por coma |
| `rank_vectorial` | int | no (`None`) | posición en el ranking vectorial (desde 1), si apareció |
| `rank_bm25` | int | no (`None`) | posición en el ranking BM25 (desde 1), si apareció |
| `similitud` | float | no (`None`) | coseno de la búsqueda vectorial (1 − distancia) |

**Qué es el `puntaje` en cada modo** (cada buscador trae hasta `CANDIDATOS = 20`):

- `vectorial`: la similitud coseno, `1 − distancia`.
- `bm25`: `1 / (60 + pos_bm25)`. Solo entran fragmentos con puntaje BM25 > 0.
- `hibrida`: `1 / (60 + pos_vectorial) + w · 1 / (60 + pos_bm25)`, con `w = 2` si la consulta tiene un dígito
  o una palabra de 2 o más mayúsculas y `w = 1` si no (fórmula completa en el README y en `fusionar_rrf()`).

### Errores

- `TypeError("buscar() necesita un Usuario del directorio")` si `usuario` no es un `Usuario`.
- `RuntimeError` (solo con el buscador por defecto) si no existe el índice de esa configuración o si se armó
  con otros embeddings que los configurados.
- Un `modo` que no es ninguno de los tres no da error: devuelve una lista vacía.

### Garantías

- **Solo fragmentos con `rol_<rol> = true`** para el rol del usuario. El filtro se aplica **en la consulta a la
  base**: la búsqueda vectorial le pasa a ChromaDB `where={"rol_<rol>": True}` y el índice BM25 de cada rol se
  arma con lo que la base devuelve con ese mismo filtro. Lo restringido no se puntúa ni entra en las
  estadísticas de BM25.
- `len(resultado) ≤ k` y el orden es por `puntaje`, de mayor a menor.
- `Buscador.ultima_latencia_ms` queda con el tiempo de la búsqueda.

---

## 3. `responder()` · `src/rag/responder.py`

```python
def responder(entrada: Entrada, usuario: Optional[Usuario] = None, *, buscador: Optional[Buscador] = None,
              motor: Optional[Motor] = None, k: int = K_POR_DEFECTO) -> Union[RespuestaRAG, ErrorMotor]
```

### Entradas

| Parámetro | Tipo | Oblig. | Por defecto | Validación |
|---|---|---|---|---|
| `entrada` | `Entrada` (`src/contrato.py`) | obligatoria | — | la valida Pydantic al crearla: `supervisor_id` con forma `SUP-nnn`, `ANA-nnn`, `JEF-nnn` o `EMP-nnnn`; `canal`; `recibida_en`; `mensaje` de 10 a 2000 caracteres; un supervisor tiene que traer `sector` |
| `usuario` | `Usuario` | opcional | `None`: se busca `entrada.supervisor_id` en el directorio (`datos/usuarios.json`) | si se pasa, se usa tal cual (no se compara con `entrada.supervisor_id`) |
| `buscador` | `Buscador` | opcional, solo por nombre | `buscador_por_defecto()` | — |
| `motor` | `Motor` (PE2) | opcional, solo por nombre | `Motor()` con el proveedor del entorno | — |
| `k` | `int` | opcional, solo por nombre | **5** (`K_POR_DEFECTO`) | ninguna |

### Salida

**`RespuestaRAG`** si el modelo contestó algo válido:

| Campo | Tipo | Oblig. | Qué es |
|---|---|---|---|
| `ok` | `True` | fijo | siempre `true` |
| `id_consulta` | str | sí | `Q-` + 8 caracteres hexadecimales |
| `usuario_id` | str | sí | id del directorio de quien pregunta |
| `rol` | `Rol` | sí | rol del directorio (no del mensaje) |
| `salida` | `Salida` | sí | la salida del modelo validada (PE2 + `citas`) |
| `estado` | `EstadoNovedad` | sí | lo decide `src/reglas.py`: una consulta con citas queda `respondida`; sin citas, `derivada_rrhh` |
| `aprobador_requerido` | `Aprobador` | no (`None`) | quién tiene que intervenir, si corresponde |
| `requiere_humano` | bool | sí | ver garantías |
| `motivo_humano` | str | no (`None`) | por qué pasa a una persona |
| `fuentes` | `list[Fuente]` | sí (puede ser vacía) | una por cita |
| `fragmentos_enviados` | `list[str]` | sí (puede ser vacía) | ids de los fragmentos que llegaron al prompt |
| `metricas` | `Metricas` | sí | tokens, costo, latencia del modelo y `latencia_busqueda_ms` |

`Fuente` (todos obligatorios):

| Campo | Tipo | Qué es |
|---|---|---|
| `documento` | str | código del documento |
| `titulo` | str | título del documento |
| `seccion` | str | título de la sección |
| `fragmento_id` | str | id citado |
| `puntaje` | float | puntaje de la búsqueda de ese fragmento |

**`ErrorMotor`** (`src/contrato.py`) si no se pudo responder: `ok = false`, `id_consulta`, `tipo_error`,
`mensaje`, `campos_fallidos`, `respuesta_cruda`, `requiere_humano = true` (siempre) y `metricas`.

### Errores

`responder()` no levanta excepciones por un usuario desconocido ni por el modelo: los devuelve como `ErrorMotor`.

- Usuario fuera del directorio (sin `usuario` explícito) → `ErrorMotor(tipo_error=permisos)` **sin buscar
  ni llamar al modelo**.
- Error del proveedor (autenticación, límite de uso, sin conexión, tiempo agotado, API) → `ErrorMotor` con
  ese `tipo_error`, después del reintento que hace el motor en los errores transitorios.
- Salida inválida después de 1 reintento (incluye citar un fragmento que no se envió) → `ErrorMotor(tipo_error=validacion)`.
- Sí puede levantar: `RuntimeError` del buscador por defecto (no hay índice) y `ErrorProveedor` al crear el
  `Motor()` por defecto (por ejemplo, un modelo sin precio cargado).

### Garantías

- **Citas ⊆ fragmentos enviados**: la `Salida` se valida con `ids_validos` = los ids de
  `fragmentos_enviados`; una cita de otro fragmento hace fallar la validación (y se reintenta una vez).
- **Una fuente por cita**, en el mismo orden que `salida.citas`.
- `fragmentos_enviados` son todos legibles por el rol (salen de `buscar()` con el filtro en la base) y son
  como máximo `k`.
- **`requiere_humano` es `true` si y solo si hay `motivo_humano`**. Lo decide el código, no el modelo. Los
  tres motivos posibles:
  - `sin_fragmentos_permitidos`: consulta sin citas y la búsqueda no devolvió ningún fragmento para ese rol;
  - `sin_evidencia_en_documentos`: consulta sin citas aunque se enviaron fragmentos;
  - `confianza_baja`: el estado quedó en `revision_manual` (novedad con confianza menor a 0,7).
- Una consulta que no se deriva queda en `respondida`, con al menos una fuente.
