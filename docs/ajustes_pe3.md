# Ajustes por la devolución de la PE3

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
