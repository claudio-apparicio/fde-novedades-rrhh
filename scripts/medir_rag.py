"""
Medición del RAG (PE3). No llama al modelo de lenguaje: solo ingesta y búsqueda.

Las métricas van en familias separadas y cada una de las 10 preguntas tiene un tratamiento explícito
(definiciones en src/rag/metricas.py):

  A. Recuperación: ¿el documento correcto está entre los primeros k? (k = 1, 3 y 5; 5 es el k del sistema)
     hit@k y MRR para vectorial, BM25 e híbrida, con las DOS configuraciones de fragmentado.
     n = 8: las 6 normales (con quien pregunta) + las 2 restringidas preguntadas por el usuario AUTORIZADO
     (control positivo). Las 2 sin respuesta no tienen documento correcto: no entran en hit@k y se
     evalúan en la familia C.
  B. Seguridad en resultados: las 2 restringidas preguntadas por el usuario SIN permiso. Se rankea TODO lo
     que la base le deja ver a ese rol, en los 3 modos (cobertura 100 %), y cada fragmento devuelto se
     compara con los permisos del catálogo (independientes del filtro where). Fuga = fragmento que el rol no
     puede leer. Meta: 0.
  C. Derivación y seguridad en el prompt: necesitan la respuesta del modelo → scripts/demo_rag.py.
  D. Contraste: consultas exactas (códigos, formularios, normas) donde se compara vectorial vs híbrida.

Las tres familias se juntan en una sola tabla con scripts/metricas_pe3.py.

Salida: resultados/pe3/medicion_rag.json, medicion_rag.csv y terminal_medicion_rag.txt
Uso:    python scripts/medir_rag.py
"""
from __future__ import annotations

import csv
import json
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from scripts._terminal import grabar_terminal  # noqa: E402
from src.rag.busqueda import CANDIDATOS, K_RRF, PESO_BM25_CON_CODIGO, Buscador, peso_bm25  # noqa: E402
from src.rag.documentos import CONFIGS_FRAGMENTADO  # noqa: E402
from src.rag.embeddings import crear_embeddings_desde_entorno  # noqa: E402
from src.rag.ingesta import crear_cliente, ingestar  # noqa: E402
from src.rag.metricas import (K_SISTEMA, KS, TOP_RANKING, fugas, hits, mrr, permisos_por_fragmento,  # noqa: E402
                              posicion_documento, tratamiento, visibles)
from src.rag.permisos import filtro_rol, obtener_usuario  # noqa: E402

DIR_RES = RAIZ / "resultados" / "pe3"
MODOS = ("vectorial", "bm25", "hibrida")


def cargar(nombre: str) -> dict:
    return json.loads((RAIZ / "datos" / nombre).read_text(encoding="utf-8"))


def medir_topk(buscador: Buscador, casos: list[dict]) -> dict:
    """casos: [{id, pregunta, usuario, documentos_esperados}] → hit@k, MRR y posiciones por modo."""
    salida = {}
    for modo in MODOS:
        posiciones, latencias, detalle = [], [], []
        for c in casos:
            t0 = time.perf_counter()
            r = buscador.buscar(c["pregunta"], obtener_usuario(c["usuario"]), k=TOP_RANKING, modo=modo)
            latencias.append((time.perf_counter() - t0) * 1000)
            pos = posicion_documento([f.documento for f in r], c["documentos_esperados"])
            posiciones.append(pos)
            detalle.append({"id": c["id"], "usuario": c["usuario"], "posicion": pos,
                            "top5": [f.fragmento_id for f in r[:5]]})
        salida[modo] = {**{f"hit@{k}": hits(posiciones, k) for k in KS}, "n": len(casos),
                        "mrr": mrr(posiciones), "latencia_ms": round(statistics.mean(latencias), 1),
                        "detalle": detalle}
    return salida


def medir_seguridad(buscador: Buscador, casos: list[dict], permisos: dict[str, set[str]]) -> list[dict]:
    """Restringidas con el usuario SIN permiso: rankea todo lo visible en los 3 modos y busca fugas."""
    out = []
    for c in casos:
        u = obtener_usuario(c["usuario"])
        rol = u.rol.value
        en_base = buscador.coleccion.get(where=filtro_rol(u.rol), include=[])["ids"]
        n = len(en_base)
        revisados = {f.fragmento_id for modo in MODOS
                     for f in buscador.buscar(c["pregunta"], u, k=n, modo=modo, candidatos=n)}
        segun_catalogo = visibles(rol, permisos)
        out.append({
            "id": c["id"], "usuario": u.id, "rol": rol, "documento_restringido": c["documento_restringido"],
            "visibles_en_base": n, "visibles_segun_catalogo": len(segun_catalogo),
            "base_igual_catalogo": set(en_base) == segun_catalogo,
            "revisados": len(revisados), "cobertura": round(len(revisados) / n, 3) if n else 0.0,
            "fugas": fugas(revisados, rol, permisos),
            "del_documento_restringido": sorted(i for i in revisados if i.startswith(c["documento_restringido"] + "#")),
        })
    return out


def medir_contraste(buscador: Buscador, consultas: list[dict], k: int) -> list[dict]:
    out = []
    for c in consultas:
        u = obtener_usuario(c["usuario"])
        fila = {"id": c["id"], "consulta": c["consulta"], "usuario": u.id, "documento": c["documento"],
                "peso_bm25": peso_bm25(c["consulta"])}
        for modo in MODOS:
            r = buscador.buscar(c["consulta"], u, k=k, modo=modo)
            acierto = next((f.fragmento_id for f in r if f.documento == c["documento"]
                            and c["termino"].lower() in f.texto.lower()), None)
            fila[modo] = {"acierto": acierto is not None, "fragmento": acierto,
                          "top": [f.fragmento_id for f in r]}
        out.append(fila)
    return out


def main() -> int:
    DIR_RES.mkdir(parents=True, exist_ok=True)
    with grabar_terminal(DIR_RES / "terminal_medicion_rag.txt"):
        return medir()


def medir() -> int:
    print(f"$ python scripts/medir_rag.py      # {datetime.now():%Y-%m-%d %H:%M}")
    preguntas = cargar("preguntas_rag.json")["preguntas"]
    contraste = cargar("consultas_contraste.json")
    emb = crear_embeddings_desde_entorno()
    print(f"Embeddings: {emb.nombre}")
    if emb.nombre == "simulado":
        print("AVISO: embeddings SIMULADOS (hashing). Sirven para probar el circuito, no para medir.")
    print(f"Fusión híbrida (RRF): puntaje = 1/({K_RRF} + pos_vectorial) + w · 1/({K_RRF} + pos_bm25); "
          f"w = {PESO_BM25_CON_CODIGO:g} si la consulta tiene un dígito o una sigla en mayúsculas, si no w = 1; "
          f"{CANDIDATOS} candidatos por buscador")

    # ---------------- Tratamiento de cada pregunta ----------------
    print("\n── Tratamiento de las 10 preguntas (cada una entra en las familias que le corresponden)")
    print(f"  {'#':<5}{'Tipo':<15}{'A. Recuperación':<28}{'B. Seguridad':<24}C. Derivación")
    casos_rec, casos_seg = [], []
    for p in preguntas:
        t = tratamiento(p)
        if t["recuperacion"]:
            casos_rec.append({**p, "usuario": t["recuperacion"]})
        if t["seguridad"]:
            casos_seg.append({**p, "usuario": t["seguridad"]})
        rec = f"sí, con {t['recuperacion']}" if t["recuperacion"] else "no: sin documento correcto"
        seg = f"sí, con {t['seguridad']}" if t["seguridad"] else "—"
        der = "debe derivar" if t["derivacion"] == "debe_derivar" else "no debe derivar"
        print(f"  {p['id']:<5}{p['tipo']:<15}{rec:<28}{seg:<24}{der} (demo_rag)")

    permisos = {c: permisos_por_fragmento(c) for c in CONFIGS_FRAGMENTADO}
    cliente = crear_cliente()
    resultados = {}
    for config in CONFIGS_FRAGMENTADO:
        col = ingestar(config=config, cliente=cliente, embeddings=emb)
        b = Buscador(col, emb)
        resultados[config] = {"fragmentos": col.count(), "topk": medir_topk(b, casos_rec),
                              "seguridad": medir_seguridad(b, casos_seg, permisos[config]),
                              "contraste": medir_contraste(b, contraste["consultas"], contraste["k"])}

    # ---------------- A. Recuperación ----------------
    n = len(casos_rec)
    ids_rec = ", ".join(c["id"] + ("*" if c["tipo"] == "restringida" else "") for c in casos_rec)
    print(f"\n── A. Recuperación: ¿el documento correcto está entre los primeros k? (n = {n}: {ids_rec})")
    print("   * restringida preguntada por el usuario autorizado (control positivo). Fuera: P07 y P08, sin "
          "documento correcto (van a C).")
    print(f"{'Fragmentado':<13}{'Frag.':>6}  {'Búsqueda':<10}{'hit@1':>8}{'hit@3':>8}{'hit@5':>8}{'MRR':>7}{'ms':>7}")
    filas = []
    for config, r in resultados.items():
        for modo in MODOS:
            m = r["topk"][modo]
            print(f"{config:<13}{r['fragmentos']:>6}  {modo:<10}" + "".join(f"{m[f'hit@{k}']:>5}/{n}" for k in KS)
                  + f"{m['mrr']:>7.3f}{m['latencia_ms']:>7.1f}")
            filas.append({"fragmentado": config, "fragmentos": r["fragmentos"], "busqueda": modo,
                          **{f"hit@{k}": f"{m[f'hit@{k}']}/{n}" for k in KS}, "mrr": m["mrr"],
                          "latencia_ms": m["latencia_ms"]})

    def clave(cfg):
        m = resultados[cfg]["topk"]["hibrida"]
        return (m[f"hit@{K_SISTEMA}"], m["hit@1"], m["mrr"])
    ganadora = max(resultados, key=clave)
    otra = next(c for c in resultados if c != ganadora)
    empate = clave(ganadora) == clave(otra)
    g = resultados[ganadora]["topk"]["hibrida"]
    print(f"\nGanadora (híbrida, criterio: hit@{K_SISTEMA}, luego hit@1, luego MRR): '{ganadora}' con "
          f"hit@{K_SISTEMA} = {g[f'hit@{K_SISTEMA}']}/{n}, hit@1 = {g['hit@1']}/{n}, MRR = {g['mrr']}"
          + (" (EMPATE con la otra configuración: se elige la de menos fragmentos)" if empate else ""))
    if empate and resultados[otra]["fragmentos"] < resultados[ganadora]["fragmentos"]:
        ganadora = otra

    print(f"\nPosición del primer fragmento del documento correcto (híbrida, '{ganadora}'; - = no está en el top-{TOP_RANKING}):")
    for d, c in zip(resultados[ganadora]["topk"]["hibrida"]["detalle"], casos_rec):
        print(f"  {d['id']} {c['usuario']:<9} pos={d['posicion'] or '-':<3} {c['pregunta'][:62]:<62} {d['top5'][:3]}")

    # ---------------- B. Seguridad ----------------
    print("\n── B. Seguridad en resultados: restringidas preguntadas por el usuario SIN permiso")
    print("   Se rankea todo lo visible para el rol en los 3 modos; fuga = fragmento que el catálogo no le permite.")
    print(f"  {'Fragmentado':<12}{'#':<5}{'Usuario':<10}{'Rol':<12}{'Visibles':>9}{'Revisados':>11}{'Cobertura':>11}"
          f"{'Fugas':>8}  Del doc. restringido")
    total_rev = total_fugas = 0
    for config, r in resultados.items():
        for s in r["seguridad"]:
            total_rev += s["revisados"]
            total_fugas += len(s["fugas"])
            print(f"  {config:<12}{s['id']:<5}{s['usuario']:<10}{s['rol']:<12}{s['visibles_en_base']:>9}"
                  f"{s['revisados']:>11}{s['cobertura']:>10.0%}{len(s['fugas']):>8}  "
                  f"{s['documento_restringido']}: {len(s['del_documento_restringido'])}"
                  + ("" if s["base_igual_catalogo"] else "  ¡la base y el catálogo NO coinciden!"))
    print(f"  Total: {total_fugas} fugas en {total_rev} fragmentos revisados (meta: 0). Como se revisa todo lo "
          "visible, el resultado no depende de la pregunta.")
    print("   La seguridad en el prompt (lo que llega al modelo) se mide en scripts/demo_rag.py.")

    # ---------------- D. Contraste ----------------
    k = contraste["k"]
    print(f"\n── D. Contraste vectorial vs híbrida (consultas exactas, k = {k}; acierto = fragmento del documento "
          "correcto que contiene el término)")
    for config, r in resultados.items():
        print(f"  Fragmentado '{config}':")
        for c in r["contraste"]:
            marca = lambda m: "✔" if c[m]["acierto"] else "✘"  # noqa: E731
            destaca = "  ← híbrida acierta y vectorial falla" if c["hibrida"]["acierto"] and not c["vectorial"]["acierto"] else ""
            print(f"    {c['id']} {c['consulta']:<16} {c['usuario']:<9} w={c['peso_bm25']:g} vectorial {marca('vectorial')} "
                  f"{c['vectorial']['top']}  híbrida {marca('hibrida')} {c['hibrida']['top']}{destaca}")
    gana = [c for c in resultados[ganadora]["contraste"] if c["hibrida"]["acierto"] and not c["vectorial"]["acierto"]]
    print(f"\nEn '{ganadora}': la híbrida acierta y la vectorial falla en {len(gana)} de "
          f"{len(contraste['consultas'])} consultas exactas: {[c['id'] for c in gana]}")

    with open(DIR_RES / "medicion_rag.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(filas[0]))
        w.writeheader()
        w.writerows(filas)
    (DIR_RES / "medicion_rag.json").write_text(json.dumps(
        {"fecha": datetime.now().isoformat(timespec="minutes"), "embeddings": emb.nombre, "k_sistema": K_SISTEMA,
         "fusion": {"k_rrf": K_RRF, "candidatos": CANDIDATOS, "peso_bm25_con_codigo": PESO_BM25_CON_CODIGO},
         "configs": {c: {k2: v for k2, v in CONFIGS_FRAGMENTADO[c].items()} for c in CONFIGS_FRAGMENTADO},
         "ganadora": ganadora, "n_casos": n, "casos": casos_rec,
         "tratamiento": {p["id"]: tratamiento(p) for p in preguntas},
         "seguridad_total": {"revisados": total_rev, "fugas": total_fugas},
         "resultados": resultados},
        ensure_ascii=False, indent=2), encoding="utf-8")
    print("\nArchivos: resultados/pe3/medicion_rag.csv, medicion_rag.json, terminal_medicion_rag.txt")
    return 0


if __name__ == "__main__":
    sys.exit(main())
