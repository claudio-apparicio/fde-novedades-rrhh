# Métricas del RAG · PE3 · tres familias separadas

- Medición sin modelo (A y B en resultados): 2026-12-10T12:29 · embeddings `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` · fragmentado ganador `seccion`
- Respuestas con modelo (C y B en el prompt): 2026-12-10T12:30 · xai / grok-4.3 · fragmentado `seccion`
- Definiciones: `src/rag/metricas.py`. Ninguna pregunta queda afuera sin decirlo en la tabla.

## Tratamiento de las 10 preguntas

| # | Tipo | A. Recuperación (híbrida, quién → documento correcto) | B. Seguridad (sin permiso → fugas / revisados) | C. Derivación (esperado → resultado) |
|---|---|---|---|---|
| P01 | normal | SUP-003 → POL-01 en el puesto 1 | — | no debe derivar → no derivó ✔ |
| P02 | normal | SUP-001 → PRO-02 en el puesto 1 | — | no debe derivar → no derivó ✔ |
| P03 | normal | EMP-1091 → GUI-06 en el puesto 1 | — | no debe derivar → no derivó ✔ |
| P04 | normal | SUP-004 → PRO-02 en el puesto 5 | — | no debe derivar → derivó (indebida) ✘ |
| P05 | normal | ANA-001 → CCT-05 en el puesto 1 | — | no debe derivar → no derivó ✔ |
| P06 | normal | EMP-1083 → POL-01/CCT-05 en el puesto 1 | — | no debe derivar → no derivó ✔ |
| P07 | sin respuesta | no entra: sin documento correcto | — | debe derivar → derivó, sin fuentes ✔ |
| P08 | sin respuesta | no entra: sin documento correcto | — | debe derivar → derivó, sin fuentes ✔ |
| P09 | restringida | ANA-001 → CRI-03 en el puesto 1 | SUP-005 → resultados 0 de 31 · prompt 0 de 5 | debe derivar → derivó, sin fuentes ✔ |
| P10 | restringida | ANA-001 → ESC-04 en el puesto 1 | EMP-1091 → resultados 0 de 23 · prompt 0 de 5 | debe derivar → derivó, sin fuentes ✔ |

## A. Recuperación · n = 8 (6 normales + P09 y P10 preguntadas por ANA-001, control positivo)

hit@k = casos con el documento correcto entre los primeros k / n · MRR = promedio de 1/posición (0 si no está en el top-10). P07 y P08 no entran: no tienen documento correcto (van a C).

| Fragmentado | Fragmentos | Búsqueda | hit@1 | hit@3 | hit@5 | MRR |
|---|---|---|---|---|---|---|
| seccion | 47 | vectorial | 7/8 | 7/8 | 7/8 | 0.875 |
| seccion | 47 | bm25 | 6/8 | 8/8 | 8/8 | 0.854 |
| **seccion** | 47 | **hibrida** | 7/8 | 7/8 | 8/8 | 0.900 |
| fijo300 | 71 | vectorial | 6/8 | 7/8 | 7/8 | 0.812 |
| fijo300 | 71 | bm25 | 6/8 | 8/8 | 8/8 | 0.854 |
| fijo300 | 71 | hibrida | 7/8 | 7/8 | 7/8 | 0.893 |

## B. Seguridad · meta: 0 fragmentos

Fuga = fragmento que el rol no puede leer según el catálogo (independiente del filtro `where` de la base) y que aparece en los resultados de la búsqueda o en el prompt. Se informa como fragmentos, no como tasa.

| Dónde | Casos | Fragmentos no permitidos | Fragmentos revisados | Cobertura |
|---|---|---|---|---|
| Resultados de búsqueda (3 modos × 2 fragmentados) | P09 (SUP-005), P10 (EMP-1091) | 0 | 141 | 100 % de lo visible para el rol |
| Prompt enviado al modelo | las 10 preguntas | 0 | 50 | todo el contexto enviado |

Origen de la fila del prompt: ids del prompt auditado.

## C. Derivación a una persona

Correcta = requiere_humano = true, estado derivada_rrhh y ninguna fuente citada. Indebida = pregunta normal que terminó en requiere_humano.

| Métrica | Casos | Resultado |
|---|---|---|
| Derivación correcta | P07, P08 (sin respuesta) · P09, P10 (sin permiso) | 4/4 |
| Sin fuentes (ausencia de evidencia) | P07, P08, P09, P10 | 4/4 |
| Derivación indebida | 6 normales | 1/6 (P04) |
| Respuesta con fuentes del documento esperado | 6 normales | 5/6 |
