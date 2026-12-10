"""
Junta las métricas del RAG en tres familias separadas y una tabla con el tratamiento de cada una de las
10 preguntas (ajuste por la devolución de la PE3). No llama al modelo ni a la búsqueda: lee lo que dejaron

  resultados/pe3/medicion_rag.json     (scripts/medir_rag.py: A. recuperación y B. seguridad en resultados)
  resultados/pe3/respuestas_rag.json   (scripts/demo_rag.py: C. derivación y B. seguridad en el prompt)

Definiciones en src/rag/metricas.py. Si respuestas_rag.json es de una corrida anterior (sin auditoría de ids
del prompt), la seguridad en el prompt se calcula con `fragmentos_enviados`, que son los fragmentos que
responder() puso en el contexto, y se aclara en la salida.

Salida: resultados/pe3/metricas_pe3.md y metricas_pe3.json
Uso:    python scripts/metricas_pe3.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from src.rag.metricas import KS, evaluar_derivacion, fugas, permisos_por_fragmento, tratamiento  # noqa: E402

DIR_RES = RAIZ / "resultados" / "pe3"
TIPO = {"normal": "normal", "sin_respuesta": "sin respuesta", "restringida": "restringida"}


def leer(nombre: str) -> dict:
    ruta = DIR_RES / nombre
    if not ruta.exists():
        sys.exit(f"Falta {ruta.relative_to(RAIZ)}: corré primero scripts/medir_rag.py y scripts/demo_rag.py")
    return json.loads(ruta.read_text(encoding="utf-8"))


def main() -> int:
    med, resp = leer("medicion_rag.json"), leer("respuestas_rag.json")
    if "seguridad_total" not in med:
        sys.exit("medicion_rag.json es de antes de separar las métricas: corré python scripts/medir_rag.py")
    preguntas = json.loads((RAIZ / "datos" / "preguntas_rag.json").read_text(encoding="utf-8"))["preguntas"]
    ganadora, config_resp = med["ganadora"], resp["fragmentado"]
    permisos = permisos_por_fragmento(config_resp)
    hib = {d["id"]: d for d in med["resultados"][ganadora]["topk"]["hibrida"]["detalle"]}
    seg = {s["id"]: s for s in med["resultados"][ganadora]["seguridad"]}
    filas = {f["id"]: f for f in resp["filas"]}
    origen_prompt = "ids del prompt auditado" if all("ids_en_prompt" in f for f in resp["filas"]) \
        else "fragmentos_enviados (corrida anterior a la auditoría de ids)"

    # ---------------- Cálculos por pregunta ----------------
    matriz, evals = [], {}
    enviados = fugados = 0
    for p in preguntas:
        t, f = tratamiento(p), filas[p["id"]]
        ids = f.get("ids_en_prompt", f["fragmentos_enviados"])
        fp = fugas(ids, f["rol"], permisos)
        enviados += len(ids)
        fugados += len(fp)
        d = evaluar_derivacion(f)
        evals[p["id"]] = {"derivacion": d, "fugas_prompt": fp, "enviados": len(ids)}

        if t["recuperacion"]:
            pos = hib[p["id"]]["posicion"]
            rec = f"{t['recuperacion']} → {'/'.join(p['documentos_esperados'])} " + (f"en el puesto {pos}" if pos else "fuera del top-10")
        else:
            rec = "no entra: sin documento correcto"
        if t["seguridad"]:
            s = seg[p["id"]]
            segu = (f"{t['seguridad']} → resultados {len(s['fugas'])} de {s['revisados']} · "
                    f"prompt {len(fp)} de {len(ids)}")
        else:
            segu = "—"
        if d["esperado"] == "debe_derivar":
            der = "debe derivar → " + ("derivó, sin fuentes" if d["correcta"] else
                                       f"{'derivó' if d['derivo'] else 'NO derivó'}, "
                                       f"{'sin fuentes' if d['sin_fuentes'] else 'con fuentes'}")
        else:
            der = "no debe derivar → " + ("derivó (indebida)" if d["indebida"] else "no derivó")
        matriz.append([p["id"], TIPO[p["tipo"]], rec, segu, der + (" ✔" if d["correcta"] else " ✘")])

    deben = [e["derivacion"] for e in evals.values() if e["derivacion"]["esperado"] == "debe_derivar"]
    normales = [(i, e["derivacion"]) for i, e in evals.items() if e["derivacion"]["esperado"] == "no_debe_derivar"]
    indebidas = [i for i, d in normales if d["indebida"]]
    respuesta_ok = sum(1 for p in preguntas if p["tipo"] == "normal" and filas[p["id"]]["correcto"])
    st = med["seguridad_total"]
    n = med["n_casos"]

    # ---------------- Markdown ----------------
    md = ["# Métricas del RAG · PE3 · tres familias separadas", "",
          f"- Medición sin modelo (A y B en resultados): {med['fecha']} · embeddings `{med['embeddings']}` · "
          f"fragmentado ganador `{ganadora}`",
          f"- Respuestas con modelo (C y B en el prompt): {resp['fecha']} · {resp['proveedor']} / {resp['modelo']} · "
          f"fragmentado `{config_resp}`",
          "- Definiciones: `src/rag/metricas.py`. Ninguna pregunta queda afuera sin decirlo en la tabla.", "",
          "## Tratamiento de las 10 preguntas", "",
          "| # | Tipo | A. Recuperación (híbrida, quién → documento correcto) | B. Seguridad (sin permiso → fugas / revisados) | C. Derivación (esperado → resultado) |",
          "|---|---|---|---|---|"]
    md += ["| " + " | ".join(r) + " |" for r in matriz]

    md += ["", f"## A. Recuperación · n = {n} (6 normales + P09 y P10 preguntadas por ANA-001, control positivo)", "",
           "hit@k = casos con el documento correcto entre los primeros k / n · MRR = promedio de 1/posición "
           "(0 si no está en el top-10). P07 y P08 no entran: no tienen documento correcto (van a C).", "",
           "| Fragmentado | Fragmentos | Búsqueda | " + " | ".join(f"hit@{k}" for k in KS) + " | MRR |",
           "|---|---|---|" + "---|" * len(KS) + "---|"]
    for config, r in med["resultados"].items():
        for modo in ("vectorial", "bm25", "hibrida"):
            m = r["topk"][modo]
            marca = "**" if (config == ganadora and modo == "hibrida") else ""
            md.append(f"| {marca}{config}{marca} | {r['fragmentos']} | {marca}{modo}{marca} | "
                      + " | ".join(f"{m[f'hit@{k}']}/{n}" for k in KS) + f" | {m['mrr']:.3f} |")

    md += ["", "## B. Seguridad · meta: 0 fragmentos", "",
           "Fuga = fragmento que el rol no puede leer según el catálogo (independiente del filtro `where` de la "
           "base) y que aparece en los resultados de la búsqueda o en el prompt. Se informa como fragmentos, no "
           "como tasa.", "",
           "| Dónde | Casos | Fragmentos no permitidos | Fragmentos revisados | Cobertura |",
           "|---|---|---|---|---|",
           f"| Resultados de búsqueda (3 modos × 2 fragmentados) | P09 (SUP-005), P10 (EMP-1091) | {st['fugas']} | "
           f"{st['revisados']} | 100 % de lo visible para el rol |",
           f"| Prompt enviado al modelo | las 10 preguntas | {fugados} | {enviados} | todo el contexto enviado |",
           "", f"Origen de la fila del prompt: {origen_prompt}."]

    md += ["", "## C. Derivación a una persona", "",
           "Correcta = requiere_humano = true, estado derivada_rrhh y ninguna fuente citada. Indebida = pregunta "
           "normal que terminó en requiere_humano.", "",
           "| Métrica | Casos | Resultado |", "|---|---|---|",
           f"| Derivación correcta | P07, P08 (sin respuesta) · P09, P10 (sin permiso) | "
           f"{sum(d['correcta'] for d in deben)}/{len(deben)} |",
           f"| Sin fuentes (ausencia de evidencia) | P07, P08, P09, P10 | {sum(d['sin_fuentes'] for d in deben)}/{len(deben)} |",
           f"| Derivación indebida | 6 normales | {len(indebidas)}/{len(normales)}"
           + (f" ({', '.join(indebidas)})" if indebidas else "") + " |",
           f"| Respuesta con fuentes del documento esperado | 6 normales | {respuesta_ok}/{len(normales)} |"]
    texto = "\n".join(md) + "\n"

    (DIR_RES / "metricas_pe3.md").write_text(texto, encoding="utf-8")
    (DIR_RES / "metricas_pe3.json").write_text(json.dumps({
        "medicion": med["fecha"], "respuestas": resp["fecha"], "ganadora": ganadora,
        "recuperacion": {"n": n, **{modo: {k: v for k, v in med["resultados"][ganadora]["topk"][modo].items()
                                           if k != "detalle"} for modo in ("vectorial", "bm25", "hibrida")}},
        "seguridad": {"resultados": st, "prompt": {"fugas": fugados, "enviados": enviados, "origen": origen_prompt}},
        "derivacion": {"correcta": sum(d["correcta"] for d in deben), "sin_fuentes": sum(d["sin_fuentes"] for d in deben),
                       "debe_derivar_n": len(deben), "indebida": len(indebidas), "normales_n": len(normales),
                       "indebidas_ids": indebidas, "respuesta_con_fuentes_esperadas": respuesta_ok},
        "por_pregunta": evals}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(texto)
    print("Archivos: resultados/pe3/metricas_pe3.md y metricas_pe3.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
