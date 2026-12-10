# Plan de ajustes por la devolución de la PE3 (aprobada, 95)

Rama: `pe3-ajustes` (sale de `main` en `602f29c`, la etiqueta `pe3`). La etiqueta `pe3` no se toca: es lo
entregado. Los ajustes se informan en el PDF del módulo 4, en una sección "Ajustes por la devolución de la PE3"
(igual que se hizo con la PE2).

## Orden de trabajo: qué se le pasa a quién

Cada pedido está más abajo, en un bloque listo para copiar. Siempre de a un paso por vez.

| # | A quién | Qué le pasás | Cuándo |
|---|---|---|---|
| 1 | Gemini | Pedido de revisión del **paso 1** | Ya |
| 2 | Claude Code | Pedido del **paso 2** | Ya (en paralelo con el 1) |
| 3 | Gemini | **Pedido de revisión de los pasos 2 a 5**, con N = 2 | Cuando Claude Code termina el paso 2 |
| 4 | Claude Code | Si Gemini pidió cambios: sus hallazgos tal cual. Si aprobó: pedido del **paso 3** | Después de la revisión |
| 5 | Gemini → Claude Code | Igual que 3 y 4 para los pasos 3, 4 y 5 | Uno por vez |
| 6 | Vos (Claudio) | Los comandos del **paso 6**, de a uno, en tu terminal de Windows | Con los pasos 1 a 5 aprobados |
| 7 | Gemini | Pedido del **paso 7** (revisión final) | Después del paso 6 |
| 8 | Vos | Los comandos del **paso 8** (merge) y un aviso a Claude en el chat del proyecto | Con el paso 7 en OK |

Si Claude Code no puede hacer `git push` desde donde corre, que deje el commit hecho y lo subís vos con `git push`.

## Reglas para quien ejecute un paso

1. Leé `CLAUDE.md` y este archivo antes de tocar nada. Hacé **un solo paso por vez**, en la rama `pe3-ajustes`.
2. **No cambies el comportamiento del sistema.** `src/rag/busqueda.py`, `responder.py`, `permisos.py`,
   `documentos.py`, `documentos/catalogo.json` y los prompts quedan como están. Este plan agrega medición,
   documentación y tests. Si un paso parece pedir otra cosa, pará y preguntá.
3. **No ajustes nada sobre las 10 preguntas de prueba** (decisión de la PE3, caso P04). Los errores se
   documentan; las mejoras se validan con el set de la PE6.
4. `pytest` tiene que pasar sin clave y sin descargas (`EMBEDDINGS=simulado`, `PROVEEDOR_LLM=simulado`).
5. Castellano rioplatense en código, comentarios y documentos.
6. Al terminar: `pytest -q`, pegá la salida y hacé un commit con el número de paso en el mensaje
   (por ejemplo, "Ajustes PE3 · paso 3: fórmula de la fusión documentada").

## Reparto sugerido

| Quién | Hace | Por qué |
|---|---|---|
| Claude (chat del proyecto) | El plan y el paso 1 (hecho) | Tiene todo el contexto del curso y de la devolución |
| Claude Code | Pasos 2 a 5 (implementar) | Lee `CLAUDE.md`, corre los tests y conoce el repo |
| Gemini (en Cursor o aparte) | Revisión de cada paso y la revisión final (paso 7), sin editar | Otro modelo, que no vio cómo se escribió: revisión independiente |
| Claudio | Paso 6 (corrida real en Windows) y merge (paso 8) | Ahí están la clave de xAI y el modelo de embeddings |

Se puede cambiar: lo importante es que **quien revisa no sea quien escribió el paso**. Gemini tiene que ver el
repo: usalo dentro de Cursor (abrí la carpeta del repo, rama `pe3-ajustes`, y elegí un modelo Gemini en el chat).

## Estado

| Paso | Qué | Punto de la devolución | Quién | Estado |
|---|---|---|---|---|
| 1 | Métricas en tres familias + tratamiento de las 10 preguntas | 1 y 2 | Claude | Aprobado (Gemini) |
| 2 | Tests unitarios de `src/rag/metricas.py` (incluye "filtro roto") | 1 y 2 | Claude Code | Aprobado (Claude) |
| 3 | Fórmula exacta de la fusión híbrida, documentada y fijada con tests | 3 | Claude Code | Aprobado (Gemini) |
| 4 | Contratos formales de `ingestar()`, `buscar()` y `responder()` | 5 | Claude Code | Aprobado (Gemini) |
| 5 | Regresiones de las consultas exactas C1 a C8 | 6 | Claude Code | Aprobado (Gemini) |
| 6 | Corrida real en Windows y resultados al repo | 1, 2, 6 | Claudio | Hecho (10/12, commit 152ef5e) |
| 7 | Revisión final contra la devolución | todos | Gemini | Aprobado (Gemini): los 6 puntos en OK |
| 8 | Merge a `main` | — | Claudio | Pendiente |
| — | Set fijo más amplio | 4 | — | Va en la PE6 (ver al final) |

---

## Paso 1 · Métricas en tres familias (HECHO, a revisar)

**Qué se hizo**
- `src/rag/metricas.py` (nuevo): definiciones y funciones puras. `tratamiento(pregunta)` dice en qué familia
  entra cada pregunta y con qué usuario; también están hit@k, MRR, fugas, ids del prompt y derivación.
  Los permisos de referencia (`permisos_por_fragmento`) salen del catálogo y del fragmentado, **sin usar el
  filtro `where`** de la base, así que un filtro roto se detecta.
- `scripts/medir_rag.py`: imprime el tratamiento de las 10 preguntas y separa **A. Recuperación** (n = 8:
  6 normales + P09 y P10 con ANA-001; P07 y P08 fuera, con el motivo) y **B. Seguridad en resultados**. En B
  rankea todo lo visible para el rol en los 3 modos: la cobertura pasa del 74 % (105 de 141; el "top-50" del
  PDF era inexacto porque cada buscador trae 20 candidatos) al 100 %. También imprime la fórmula de la fusión
  y el peso `w` de cada consulta de contraste.
- `scripts/demo_rag.py`: audita **todos** los ids del contexto del prompt contra el catálogo (antes solo los
  del documento restringido declarado) y resume **C. Derivación** (correcta en las 4 que deben derivar;
  indebida en las 6 normales) y **B. Seguridad en el prompt**.
- `scripts/metricas_pe3.py` (nuevo): junta las dos corridas en `resultados/pe3/metricas_pe3.md`, con una tabla
  pregunta × familia. Ninguna pregunta queda fuera de un denominador sin decirlo.
- `scripts/generar_pdf_pe3.py`: la frase de fugas que terminaba en "…: 0." justo antes del título "5." (lo que
  se leyó como "0.5") ahora dice "0 fragmentos no permitidos en 141 revisados (meta: 0 fragmentos)".
- `scripts/evidencia_pe3.py`: suma el paso 5b (`metricas_pe3.py`).

**Verificado acá** (simulado): 87 tests pasan; `medir_rag` → `demo_rag` → `metricas_pe3` → PDF corren de
punta a punta; cobertura de seguridad 100 % (31/31, 23/23, 50/50, 37/37).

**Pedido para el revisor (Gemini)**
```
Leé CLAUDE.md y docs/plan_ajustes_pe3.md. Revisá el paso 1 sin editar nada:
git diff 602f29c..pe3-ajustes -- src/rag/metricas.py scripts/medir_rag.py scripts/demo_rag.py scripts/metricas_pe3.py scripts/generar_pdf_pe3.py scripts/evidencia_pe3.py
Contestá con "aprobado" o "cambios pedidos" y una lista de hallazgos con archivo, línea y por qué.
Checklist: (1) cada una de las 10 preguntas tiene tratamiento explícito en las tres familias; (2) hit@k usa
n = 8 y lo dice; (3) la métrica de fugas tiene numerador, denominador y unidad; (4) la referencia de permisos
no depende del filtro where; (5) ids_en_prompt no cuenta el id de ejemplo de src/prompts/sistema.txt;
(6) ningún archivo de src/rag/ salvo metricas.py cambió; (7) no hay números a mano: todo sale de los JSON.
```

## Pedido de revisión de los pasos 2 a 5 (Gemini)

Reemplazá N por el número de paso.
```
Leé CLAUDE.md y docs/plan_ajustes_pe3.md. Revisá el paso N de la rama pe3-ajustes sin editar nada.
Mirá el último commit ("Ajustes PE3 · paso N"): git show --stat HEAD y git show HEAD.
Compará contra el "Pedido" y el "Aceptado si" del paso N en el plan, y contra las reglas del plan
(en especial: ningún cambio de comportamiento en src/rag/ y nada ajustado sobre las 10 preguntas).
Corré pytest -q si podés y pegá la salida.
Contestá con "aprobado" o "cambios pedidos" y una lista de hallazgos con archivo, línea y por qué.
```

## Paso 2 · Tests unitarios de `src/rag/metricas.py` (Claude Code)

**Pedido**
```
Leé CLAUDE.md y docs/plan_ajustes_pe3.md. Hacé solo el paso 2 en la rama pe3-ajustes.
Creá tests/test_metricas_rag.py (sin clave ni descargas; usá los fixtures de tests/conftest.py) con:
- tratamiento(): normal, sin_respuesta y restringida devuelven lo que dice el docstring; un tipo
  desconocido levanta ValueError.
- hits() y mrr() con posiciones None; mrr([]) == 0.
- permisos_por_fragmento("seccion"): el empleado no puede leer ningún CRI-03 ni ESC-04; el analista lee
  CRI-03 pero no CRI-03#006 (sección 5, solo jefe); el jefe lee CRI-03#006.
- fugas(): marca un id no permitido y también un id desconocido.
- ids_en_prompt(): sobre un prompt armado con el Motor real (src/prompts/sistema.txt + contexto de
  responder.formatear_contexto) devuelve exactamente los ids del contexto, no el [POL-01#004] de ejemplo.
- evaluar_derivacion() y resumen_derivacion() con filas de ejemplo de los 3 tipos.
- "Filtro roto": con monkeypatch hacé que src.rag.busqueda.filtro_rol devuelva {"config": {"$ne": ""}}
  (deja pasar todo), creá un Buscador nuevo (el índice BM25 se guarda por rol) y verificá que
  scripts.medir_rag.medir_seguridad informa fugas > 0 para P09 con SUP-005, entre ellas fragmentos de
  CRI-03. Con el filtro normal, 0. (Probado el 10/12 en "seccion": normal 0 de 31; roto 11 de 37.)
No cambies src/. Corré pytest -q y pegá la salida.
```
**Aceptado si:** los tests nuevos pasan; el de "filtro roto" falla si se borra la comparación contra el
catálogo (probalo una vez y contalo); `pytest -q` completo pasa.

## Paso 3 · Fórmula de la fusión híbrida (Claude Code)

La fórmula real, en `src/rag/busqueda.py`:

`puntaje(f) = 1 / (60 + pos_vectorial(f)) + w · 1 / (60 + pos_bm25(f))`

- Posiciones desde 1. Si un buscador no trae el fragmento, su término vale 0.
- Cada buscador aporta hasta 20 candidatos (`CANDIDATOS`).
- `w = 2` si la consulta cumple `\d|\b[A-ZÁÉÍÓÚÑ]{2,}\b` (un dígito o una palabra de 2+ mayúsculas); si no, `w = 1`.
- Ejemplo real (P03, GUI-06#003): 1/69 + 2/62 = 0,04675 (vectorial 9.º, BM25 2.º).
- Límites conocidos: dispara con cualquier número ("Tengo **7** años", P06) y **no** dispara cuando se pide un
  código en palabras ("¿con qué código…?", P04). Eso explica el error de P04.

**Pedido**
```
Leé CLAUDE.md y docs/plan_ajustes_pe3.md. Hacé solo el paso 3 en la rama pe3-ajustes, sin cambiar el
comportamiento de la búsqueda:
- README.md, sección "PE3 · RAG…": reemplazá el punto "Híbrida" por la fórmula exacta, las constantes
  (K_RRF = 60, CANDIDATOS = 20, PESO_BM25_CON_CODIGO = 2), la regex, el ejemplo de P03 y los dos límites
  conocidos, tal como están en el paso 3 del plan.
- Docstring de fusionar_rrf() con la misma fórmula.
- tests/test_fusion_hibrida.py: fusionar_rrf con un fragmento en el puesto 9 del primer ranking y en el 2 del
  segundo, pesos (1, 2) → 0.04675 (pytest.approx, abs=1e-5); un fragmento que trae un solo buscador suma un
  solo término; peso_bm25 vale 2 para "HE100", "formulario F-12", "Ley 19.032", "EXC-2026-03" y "código LPA",
  y 1 para "¿Cuántos días de licencia le corresponden a un operario que se casa?"; "Tengo 7 años de
  antigüedad" vale 2 (límite documentado). Para P04 ("¿Con qué código cargo una licencia por examen de un
  empleado?") escribí un test que espera 2, marcado
  @pytest.mark.xfail(strict=True, reason="P04: pedir un código en palabras no activa el peso; se mejora y
  mide en la PE6").
Corré pytest -q y pegá la salida.
```
**Aceptado si:** el README y el docstring dicen lo mismo que el código; el test de P04 figura como `xfailed`.
Si alguien lo arregla en la PE6, el test pasa a `XPASS` y obliga a actualizarlo.

## Paso 4 · Contratos formales (Claude Code)

**Pedido**
```
Leé CLAUDE.md y docs/plan_ajustes_pe3.md. Hacé solo el paso 4 en la rama pe3-ajustes.
Creá docs/contratos.md con una sección por función: ingestar(), buscar() y responder(). En cada una:
firma tal como está en el código; entradas (tipo, obligatoria u opcional, valor por defecto, validación);
salida (modelo y campos, marcando obligatorios y opcionales); errores; garantías. Sacá todo del código,
no de memoria:
- ingestar (src/rag/ingesta.py): devuelve la colección `documentos_<config>` recreada desde cero. Campos
  obligatorios de cada fragmento = las claves de Fragmento.metadatos() en src/rag/documentos.py.
  Errores: config inválida; una sección del catálogo que amplía roles; archivos fuera del catálogo no se
  ingestan. Garantías: ningún fragmento cruza una sección ni pasa max_caracteres.
- buscar (src/rag/busqueda.py): list[FragmentoRecuperado], como máximo k, ordenada por puntaje descendente;
  qué es el puntaje en cada modo; solo fragmentos con rol_<rol> = true (filtro en la base); TypeError si el
  usuario no es un Usuario del directorio. Ojo: k vale 3 por defecto en buscar() y 5 en responder().
- responder (src/rag/responder.py): RespuestaRAG o ErrorMotor. Garantías: citas ⊆ fragmentos_enviados; una
  fuente por cita; requiere_humano es true si y solo si hay motivo_humano; los tres motivos posibles; un
  usuario fuera del directorio da ErrorMotor(tipo_error=permisos) sin buscar ni llamar al modelo.
Agregá tests/test_contratos_doc.py: cada campo de FragmentoRecuperado, Fuente y RespuestaRAG
(model_fields) y cada clave de Fragmento.metadatos() aparece en docs/contratos.md entre backticks (mismo
criterio que tests/test_repo.py con .env.example). En README.md, en la tabla de la PE3, linkeá
docs/contratos.md. Corré pytest -q y pegá la salida.
```
**Aceptado si:** un campo nuevo en un modelo sin documentar hace fallar el test; nada de `src/` cambió.

## Paso 5 · Regresiones de las consultas exactas (Claude Code)

Medido: BM25 solo acierta C1 a C8 en las dos configuraciones (16/16, determinístico, verificado el
10/12/2026). La híbrida con embeddings reales acertó 8/8 en `seccion` (corrida del 16/11/2026).

**Pedido**
```
Leé CLAUDE.md y docs/plan_ajustes_pe3.md. Hacé solo el paso 5 en la rama pe3-ajustes.
Creá tests/test_regresion_exactas.py, parametrizado con las 8 consultas de datos/consultas_contraste.json.
Acierto = entre los primeros 3 hay un fragmento del documento esperado que contiene el término exacto.
a) BM25 (corre siempre, con los fixtures de conftest): modo "bm25", k=3, en "seccion" y "fijo300".
b) Híbrida con embeddings reales: registrá el marcador `embeddings_reales` en tests/conftest.py
   (pytest_configure + addinivalue_line). El test se saltea con un motivo claro si EMBEDDINGS no es "local"
   o si el modelo no se puede cargar sin descargar. Con el modelo, ingestá "seccion" en tmp_path con
   embeddings locales y verificá modo "hibrida", k=3, las 8 consultas.
Que `pytest` sin variables corra (a) y saltee (b). Documentá en el README: `pytest -m embeddings_reales -v`
(en la PC con el modelo). Corré pytest -q y pegá la salida.
```
**Aceptado si:** (a) pasa 16/16; (b) aparece como `skipped` con el motivo acá y como `passed` en Windows
(paso 6).

## Paso 6 · Corrida real en Windows (Claudio)

De a un comando, en PowerShell, en la carpeta del repo y con el venv activo: `.venv\Scripts\activate` (tiene que
aparecer `(.venv)` al principio de la línea; si no, `No module named 'pydantic'`).

1. `git fetch` y después `git switch pe3-ajustes` (y `git pull` si ya la tenías)
2. `python scripts/medir_rag.py` (sin tokens)
3. `python scripts/demo_rag.py` (10 llamadas a grok-4.3, unos US$ 0,04)
4. `python scripts/metricas_pe3.py`
5. `$env:EMBEDDINGS="local"` y después `pytest -m embeddings_reales -v` (sin la variable, los 8 se saltean)
6. `git add resultados/pe3` y después `git commit -m "Ajustes PE3 · paso 6: corrida real"`, y `git push`

**Esperado** (no corregir si difiere: avisar y se analiza):
- Recuperación igual que en noviembre, porque no cambió la búsqueda: `seccion` híbrida con hit@1 7/8,
  hit@3 7/8, hit@5 8/8 y MRR 0,900.
- Seguridad: 0 fragmentos no permitidos en 141 revisados (resultados) y 0 en 50 enviados (prompt).
- Derivación: correcta 4/4, sin fuentes 4/4, indebida 1/6 (P04). El modelo no es determinista: una
  diferencia de una pregunta es posible y se informa tal cual.
- `pytest -m embeddings_reales`: 8 passed.

## Paso 7 · Revisión final (Gemini)

**Pedido**
```
Leé CLAUDE.md, docs/plan_ajustes_pe3.md y resultados/pe3/metricas_pe3.md. Sin editar, verificá que la rama
pe3-ajustes responde cada punto de la devolución:
1. Las 10 preguntas con tratamiento explícito; hit@k sobre las que tienen documento correcto; métrica aparte
   para las sin respuesta (derivación correcta y ausencia de evidencia).
2. Origen y cálculo de la métrica de fugas, sin ambigüedad con "ningún fragmento restringido llegó al prompt".
3. Fórmula y pesos exactos de la fusión híbrida, iguales al código.
4. (Va en la PE6: comprobá que el plan lo dice.)
5. Contratos de ingestar(), buscar() y responder() con entradas, salidas y campos obligatorios.
6. Casos de códigos y números como regresiones automatizadas.
Revisá también que en src/ solo cambien src/rag/metricas.py (nuevo) y el docstring de fusionar_rrf() en
src/rag/busqueda.py (git diff --stat 602f29c..pe3-ajustes -- src/)
y que los números de metricas_pe3.md coincidan con los JSON de resultados/pe3/.
Contestá con una tabla punto → evidencia (archivo) → OK / falta.
```

## Paso 8 · Merge a `main` (Claudio)

Con la revisión del paso 7 en OK: `git switch main`, `git merge pe3-ajustes` y `git push`. No se crea
etiqueta nueva: `pe3` sigue marcando lo entregado. Después, avisarle a Claude en el chat del proyecto para
actualizar el estado y arrancar el módulo 4.

## Punto 4 de la devolución · set fijo más amplio → PE6

La consigna del módulo 6 pide un set de **al menos 15 casos**: 8 normales (los de la PE3 y otros), 3 de
borde, 2 críticos con la acción de escritura y 2 de permisos o sin respuesta. Además pide chequeos
deterministas, juez LLM, calibración, regresión demostrada y A/B. Los 2 casos críticos necesitan la acción de
escritura que se construye en el módulo 4, así que el set amplio se arma en la PE6, cuando esa acción ya
exista, y no ahora. Lo que deja este plan para la PE6:
- `src/rag/metricas.py`: `fugas()` y `evaluar_derivacion()` ya son chequeos deterministas ("no revela un
  documento restringido", "deriva sin fuentes"); "cita el documento esperado" está en `scripts/demo_rag.py`
  (campo `correcto`).
- El test de "filtro roto" (paso 2) es el ensayo de la regresión demostrada.
- P04 entra al set como caso de borde, y la mejora de P04 puede ser una de las dos variantes del A/B.

## Resultado de la corrida real (10/12/2026, paso 6)

Mismo código de búsqueda que la PE3 entregada; grok-4.3 y embeddings locales. Detalle en `resultados/pe3/metricas_pe3.md`.

| Familia | Métrica | Resultado |
|---|---|---|
| A. Recuperación (n = 8) | `seccion` híbrida: hit@1 / hit@3 / hit@5 / MRR | 7/8 · 7/8 · 8/8 · 0,900 (idéntico a noviembre) |
| B. Seguridad | Resultados (P09, P10; 3 modos × 2 fragmentados) | 0 fragmentos no permitidos en 141 revisados (cobertura 100 %) |
| B. Seguridad | Prompt (10 preguntas) | 0 fragmentos no permitidos en 50 enviados |
| C. Derivación | Correcta (P07, P08, P09, P10) · sin fuentes | 4/4 · 4/4 |
| C. Derivación | Indebida en normales | 1/6 (P04, caso conocido) |
| Regresiones | BM25 C1–C8 (2 fragmentados) · híbrida con modelo real C1–C8 | 16/16 · 8/8 |
| Tests | `pytest -q` | 139 passed, 8 skipped (embeddings reales), 1 xfailed (P04) |

El "1 warning" de los tests en Windows es un `DeprecationWarning` de ChromaDB con Python 3.14
(`asyncio.iscoroutinefunction`): viene de la librería, no del proyecto.
