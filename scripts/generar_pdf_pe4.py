"""
Genera el PDF de la PE4 (2-3 páginas) con la evidencia de resultados/pe4/ y docs/.

Antes correr (o todo junto con python scripts/evidencia_pe4.py):
    python scripts/cliente_mcp.py                       (resultados/pe4/cliente_mcp.txt)
    python scripts/demo_agente.py                       (resultados/pe4/trazas/)
    python scripts/demo_agente.py --solo c3 --retomar
    python -m src.agente.grafo --mermaid                (docs/grafo_agente.mmd)

Uso:  python scripts/generar_pdf_pe4.py      → entrega/FDE_PE4_Aparicio_Claudio.pdf

Los números salen de las trazas; cada uno va en una tabla con su unidad (devolución PE3), y los títulos no van
numerados para que ningún número quede pegado al de la sección siguiente al extraer el texto.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import textwrap
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from pypdf import PdfReader  # noqa: E402
from reportlab.lib import colors  # noqa: E402
from reportlab.lib.pagesizes import A4  # noqa: E402
from reportlab.lib.units import mm  # noqa: E402
from reportlab.pdfbase.pdfmetrics import stringWidth  # noqa: E402
from reportlab.platypus import CondPageBreak, SimpleDocTemplate, Spacer, Table, TableStyle  # noqa: E402

from scripts import demo_agente as demo  # noqa: E402
from scripts import generar_pdf as g  # noqa: E402  (estilos y utilidades del PDF de la PE2)

g.SUSTITUIR.update({"✔": "OK", "✘": "X", "←": "<-", "└": "'-", "▶": ">"})
AUTOR = g.AUTOR
P, esc, tabla, W = g.P, g.esc, g.tabla, g.W
chico, h1, h2 = g.chico, g.h1, g.h2
h3 = g.ParagraphStyle("h3", parent=g.base, fontName="Helvetica-Bold", fontSize=8, leading=10, textColor=g.AZUL,
                      spaceBefore=3, spaceAfter=1.5)
FONDO_CODIGO = colors.HexColor("#f1f3f5")
MAX_PAGINAS = 3

# Si no entra en 3 páginas se achica la letra, se juntan los renglones cortados a mano de los bloques de la bitácora
# y se recortan SOLO las salidas de terminal (siempre avisando). Nunca se recortan el Mermaid, los pasos de las
# trazas, la bitácora ni las decisiones.
NIVELES = [
    {"letra": 6.0, "texto": 7.4, "juntar": False, "envolver": True, "cliente": 90, "salida": 34, "respuesta": 420},
    {"letra": 5.8, "texto": 7.2, "juntar": True, "envolver": False, "cliente": 70, "salida": 26, "respuesta": 320},
    {"letra": 5.5, "texto": 6.8, "juntar": True, "envolver": False, "cliente": 48, "salida": 18, "respuesta": 260},
    {"letra": 5.2, "texto": 6.3, "juntar": True, "envolver": False, "cliente": 32, "salida": 12, "respuesta": 200},
]


# ---------------------------------------------------------------- piezas
def recortar(texto: str, ancho: float, fuente: str, tamano: float) -> str:
    texto = g.t(" ".join(str(texto).split()))
    if stringWidth(texto, fuente, tamano) <= ancho:
        return texto
    while texto and stringWidth(texto + "...", fuente, tamano) > ancho:
        texto = texto[:-1]
    return texto + "..."


def codigo(lineas: list[str], letra: float, max_lineas: int | None = None, envolver: bool = True,
           origen: str = "") -> Table:
    """Bloque de código: una fila por línea, así se puede partir entre páginas y el texto se extrae tal cual."""
    columnas = int((W - 10) / (0.6 * letra))
    salida: list[str] = []
    for ln in lineas:
        ln = g.t(ln.rstrip().expandtabs(4))     # una tabulación sale como un cuadro negro
        if len(ln) <= columnas:
            salida.append(ln)
        elif envolver:
            sangria = " " * (len(ln) - len(ln.lstrip()) + 2)
            salida += textwrap.wrap(ln, columnas, subsequent_indent=sangria, drop_whitespace=False)
        else:
            salida.append(ln[:columnas - 3] + "...")
    if max_lineas and len(salida) > max_lineas:     # se recorta el medio: quedan el principio y el final
        arriba = max_lineas * 2 // 3
        abajo = max_lineas - arriba - 1
        salida = (salida[:arriba] + [f"[... {len(salida) - arriba - abajo} líneas omitidas; completo en {origen} ...]"]
                  + salida[-abajo:])
    tb = Table([[x] for x in salida or [""]], colWidths=[W])
    tb.setStyle(TableStyle([("FONT", (0, 0), (-1, -1), "Courier", letra, letra * 1.12),
                            ("BACKGROUND", (0, 0), (-1, -1), FONDO_CODIGO),
                            ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                            ("TOPPADDING", (0, 0), (-1, 0), 3), ("BOTTOMPADDING", (0, -1), (-1, -1), 3),
                            ("LEFTPADDING", (0, 0), (-1, -1), 5)]))
    return tb


def _inline(texto: str) -> str:
    texto = esc(texto)
    texto = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", texto)
    return re.sub(r"`([^`]+)`", r"<font face='Courier'>\1</font>", texto)


def _celdas(fila: str) -> list[str]:
    return [c.strip() for c in fila.strip().strip("|").split("|")]


def juntar_renglones(lineas: list[str]) -> list[str]:
    """Une los renglones cortados a mano (el anterior ya era largo): mismas palabras, menos alto."""
    salida: list[str] = []
    largo_anterior = 0
    for ln in lineas:
        if salida and largo_anterior >= 90 and ln.strip() and not ln.lstrip().startswith("-"):
            salida[-1] = f"{salida[-1].rstrip()} {ln.strip()}"
        else:
            salida.append(ln)
        largo_anterior = len(ln)
    return salida


def markdown(texto: str, nivel: dict) -> list:
    """Lo justo para los documentos del repo: títulos, párrafos, listas, tablas y bloques de código."""
    flujo, parrafo, filas, cerco = [], [], [], None
    cuerpo = g.ParagraphStyle("md", parent=chico, fontSize=nivel["texto"], leading=nivel["texto"] * 1.2)
    celda = g.ParagraphStyle("mdc", parent=cuerpo)
    encabezado = g.ParagraphStyle("mdh", parent=celda, fontName="Helvetica-Bold", textColor=colors.white)

    def bloque_codigo(lineas):
        return codigo(juntar_renglones(lineas) if nivel["juntar"] else lineas, nivel["letra"])

    def cerrar_parrafo():
        if parrafo:
            flujo.append(P(_inline(" ".join(parrafo)), cuerpo))
            parrafo.clear()

    def cerrar_tabla():
        if filas:
            n = max(len(f) for f in filas)
            datos = [f + [""] * (n - len(f)) for f in filas]
            pesos = [max(9, min(60, max(len(f[i]) for f in datos))) for i in range(n)]
            flujo.append(tabla([[P(_inline(c), encabezado if i == 0 else celda) for c in f]
                                for i, f in enumerate(datos)], [W * p / sum(pesos) for p in pesos]))
            filas.clear()

    for ln in texto.splitlines():
        s = ln.strip()
        if cerco is not None:
            if s.startswith("```"):
                flujo.append(bloque_codigo(cerco))
                cerco = None
            else:
                cerco.append(ln)
            continue
        if s.startswith("|"):
            cerrar_parrafo()
            if not re.fullmatch(r"\|[\s:|-]+", s):
                filas.append(_celdas(s))
            continue
        cerrar_tabla()
        if s.startswith("```"):
            cerrar_parrafo()
            cerco = []
        elif not s:
            cerrar_parrafo()
        elif s.startswith("#"):
            cerrar_parrafo()
            if not s.startswith("# "):          # el título del documento ya está como título de sección
                flujo.append(P(_inline(s.lstrip("#").strip()), h3))
        elif re.match(r"([-*]|\d+\.)\s", s):
            cerrar_parrafo()
            marca, resto = s.split(None, 1)
            parrafo.append(("• " if marca in "-*" else f"{marca} ") + resto)
        else:
            parrafo.append(s)
    cerrar_parrafo()
    cerrar_tabla()
    if cerco:
        flujo.append(bloque_codigo(cerco))
    return flujo


def tiene_contenido(texto: str) -> bool:
    return any(ln.strip() and not ln.startswith("#") for ln in texto.splitlines())


def titulo(texto: str) -> list:
    return [CondPageBreak(24 * mm), P(esc(texto), h2)]


# ---------------------------------------------------------------- conversaciones
def argumentos_cortos(args: dict | None) -> str:
    if not args:
        return ""
    return ", ".join(f"{k}={v}" for k, v in args.items() if v not in (None, "", False) and k != "thread_id")


def tabla_pasos(traza: list[dict]) -> Table:
    anchos = [W * x for x in (0.025, 0.13, 0.125, 0.24, 0.33, 0.095, 0.055)]
    filas = [["#", "Nodo", "Herramienta", "Argumentos", "Resultado", "Tokens in/out", "ms"]]
    for p in traza:
        filas.append([p["n"], p["nodo"], p["herramienta"] or "-", argumentos_cortos(p["argumentos"]) or "-",
                      p["resultado"], f"{p['tokens_entrada']}/{p['tokens_salida']}", p["ms"]])
    cortas = [[recortar(c, anchos[i] - 4, "Helvetica-Bold" if f == 0 else "Helvetica", 5.8)
               for i, c in enumerate(fila)] for f, fila in enumerate(filas)]
    tb = Table(cortas, colWidths=anchos, repeatRows=1)
    tb.setStyle(TableStyle([("FONT", (0, 0), (-1, -1), "Helvetica", 5.8, 6.8),
                            ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 5.8, 6.8),
                            ("BACKGROUND", (0, 0), (-1, 0), g.AZUL_C), ("LINEBELOW", (0, 0), (-1, -1), 0.25, g.LINEA),
                            ("TOPPADDING", (0, 0), (-1, -1), 0.8), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.2),
                            ("LEFTPADDING", (0, 0), (-1, -1), 2), ("RIGHTPADDING", (0, 0), (-1, -1), 2)]))
    return tb


def tabla_resumen(trazas: list[dict]) -> Table:
    filas = [["Id", "Tipo", "Usuario", "Pasos (usados de máx.)", "Herramientas", "Aprobación", "Fin",
              "Tokens in / out", "US$", "ms"]]
    for r in trazas:
        s = demo.resumen_de(r)
        filas.append([r["id"], esc(r["tipo"].replace("_", " ")), r["usuario"], f"{s['pasos']} de {s['max_pasos']}",
                      esc(", ".join(s["herramientas"]) or "-"), esc(s["aprobacion"]), esc(s["fin"]),
                      f"{s['tokens_entrada']} / {s['tokens_salida']}", f"{s['costo_usd']:.6f}", str(s["ms"])])
    return tabla(filas, [W * x for x in (0.035, 0.085, 0.095, 0.1, 0.19, 0.145, 0.095, 0.11, 0.085, 0.06)])


def tabla_controles(trazas: list[dict]) -> Table:
    esperados = sum(1 for r in trazas if r["turno"]["fin"] == demo.FIN_ESPERADO[r["tipo"]])
    pedidas = sum(1 for r in trazas if r.get("pendiente_mostrada"))
    ejecutadas, sin_aprobar = 0, 0
    for r in trazas:
        n = sum(1 for p in r["turno"]["traza"]
                if p["nodo"] == "ejecutar_herramienta" and p["herramienta"] == demo.ESCRITURA)
        ejecutadas += n
        if not (r.get("decision_humana") or {}).get("aprobar"):
            sin_aprobar += n
    filas = [["Control", "Numerador", "Denominador", "Unidad"],
             ["Conversaciones que terminaron como se esperaba", str(esperados), str(len(trazas)), "conversaciones"],
             ["Escrituras ejecutadas, sobre las que se pidió aprobar", str(ejecutadas), str(pedidas), "escrituras"],
             ["Escrituras ejecutadas sin aprobación, sobre las ejecutadas", str(sin_aprobar), str(ejecutadas),
              "escrituras"]]
    for r in trazas:
        n = r.get("novedades_legajo")
        if n:
            filas.append([f"Novedades del legajo {n['legajo']} después del rechazo, sobre las de antes ({r['id']})",
                          str(n["despues"]), str(n["antes"]), "novedades"])
    return tabla([[esc(c) for c in f] for f in filas], [W * 0.55, W * 0.14, W * 0.14, W * 0.17])


def detalle_conversacion(r: dict, nivel: dict) -> list:
    turno = r["turno"]
    flujo = [CondPageBreak(22 * mm),
             P(f"{esc(r['id'])} · {esc(r['tipo'].replace('_', ' '))} · {esc(r['usuario'])} · thread_id "
               f"{esc(r['thread_id'])} <font name='Helvetica' color='black' size='7.2'>· «{esc(r['mensaje'])}»</font>",
               h3),
             tabla_pasos(turno["traza"])]
    pendiente, decision = r.get("pendiente_mostrada"), r.get("decision_humana")
    if pendiente:
        linea = f"Se mostró para aprobar: «{pendiente['resumen']}» (aprueba {pendiente['aprobador_requerido']})."
        if decision:
            quien = ("según el guion, no una persona" if decision["origen"] == "guion"
                     else "decidió una persona en la terminal")
            linea += (f" {'Aprobó' if decision['aprobar'] else 'Rechazó'} {decision['aprobador_id']}, {quien}"
                      + (f"; motivo: {decision['motivo']}" if decision.get("motivo") else "") + ".")
        flujo.append(P(esc(linea), chico))
    respuesta = textwrap.shorten(" ".join((turno["respuesta"] or "").split()), nivel["respuesta"],
                                 placeholder=" [...]")
    flujo.append(P(f"<b>Respuesta:</b> {esc(respuesta)}", chico))
    return flujo


# ---------------------------------------------------------------- conversación retomada
def resumir_estado(guardado: dict) -> dict:
    """Del estado en pausa, lo que muestra la retoma; las listas largas quedan como cantidad de elementos."""
    valores = guardado.get("values") if isinstance(guardado.get("values"), dict) else guardado
    claves = ("usuario", "pasos", "max_pasos", "inicio_traza", "pendiente_aprobacion", "aprobacion", "fin")
    resumen = {k: valores[k] for k in claves if k in valores}
    for k in ("mensajes", "resultados", "traza"):
        if isinstance(valores.get(k), list):
            resumen[k] = f"{len(valores[k])} elementos"
    return resumen or guardado


def lineas_estado(resumen: dict) -> list[str]:
    """El estado como JSON, un renglón por dato (los argumentos pendientes quedan enteros en el suyo)."""
    def j(v):
        return json.dumps(v, ensure_ascii=False, default=str)

    lineas = ["{"]
    for k, v in resumen.items():
        if isinstance(v, dict):
            lineas += [f" {j(k)}: {{", *[f"   {j(kk)}: {j(vv)}," for kk, vv in v.items()], " },"]
        else:
            lineas.append(f" {j(k)}: {j(v)},")
    return lineas + ["}"]


def seccion_retoma(res: Path, r: dict, nivel: dict) -> list:
    base = demo.dir_trazas(res)
    pausa, estado, retoma = (base / f"{r['id']}_{x}" for x in
                             ("terminal_pausa.txt", "estado_en_pausa.json", "terminal_retoma.txt"))
    flujo = titulo(f"Conversación retomada (thread_id {r['thread_id']}, en dos procesos)")
    if not (pausa.exists() and estado.exists() and retoma.exists()):
        return flujo + [P(esc(f"Sin evidencia de retoma: {r['id']} no quedó esperando aprobación."), chico)]
    procesos = r["procesos"]
    flujo.append(tabla([["Momento", "Proceso (PID)", "thread_id"],
                        ["Pide la acción y queda en pausa", str(procesos["inicio"]), esc(r["thread_id"])],
                        ["Se retoma con la decisión", str(procesos.get("retoma", "-")), esc(r["thread_id"])]],
                       [W * 0.4, W * 0.2, W * 0.4]))

    def terminal(ruta: Path) -> Table:
        lineas = [x for x in ruta.read_text(encoding="utf-8").splitlines() if x.strip()]
        return codigo(lineas, nivel["letra"], nivel["salida"], nivel["envolver"], f"resultados/pe4/trazas/{ruta.name}")

    guardado = resumir_estado(json.loads(estado.read_text(encoding="utf-8")))
    flujo += [P("Primer proceso: comando y salida", h3), terminal(pausa),
              P(esc(f"Estado guardado en pausa, estado(\"{r['thread_id']}\")"), h3),
              codigo(lineas_estado(guardado), nivel["letra"]),
              P("Segundo proceso: comando y salida", h3), terminal(retoma)]
    return flujo


# ---------------------------------------------------------------- documento
def armar(nivel: dict, trazas: list[dict], res: Path, docs: Path, a: argparse.Namespace) -> list:
    proveedores = ", ".join(sorted({r["turno"]["proveedor"] for r in trazas}))
    fecha = max(r["fecha"] for r in trazas).replace("T", " ")[:16]
    story = [
        P("Agente con herramientas MCP y aprobación humana", h1),
        P(esc(f"Pre-Entrega 4 · Asistente de novedades de personal (RRHH, pyme metalúrgica) · {AUTOR}"), chico),
        P(esc(f"Repositorio: {a.repo} (etiqueta {a.etiqueta}) · Proveedor: {proveedores} · Corrida: {fecha}"), chico),
    ]
    story += titulo("Qué se construyó")
    story.append(P(esc(
        "Un agente en LangGraph (src/agente) que en cada paso decide si busca en los documentos de RRHH, consulta el "
        "sistema o ejecuta una acción; un servidor MCP propio (src/mcp_servidor) con herramientas de lectura y de "
        "escritura sobre un sistema de liquidación simulado en SQLite; aprobación de una persona (interrupt) antes de "
        "cualquier escritura; y un checkpointer SQLite que permite retomar por thread_id en otro proceso. El modelo "
        "elige la herramienta; el código valida los argumentos, pone el usuario y decide quién aprueba."), chico))

    story += titulo("El grafo (docs/grafo_agente.mmd, en Mermaid)")
    story.append(codigo(Path(a.mermaid).read_text(encoding="utf-8").splitlines(), nivel["letra"]))

    story += titulo("Las 5 conversaciones")
    story += [tabla_resumen(trazas), Spacer(1, 3), tabla_controles(trazas)]
    for r in trazas:
        story += detalle_conversacion(r, nivel)

    story += titulo("Script cliente: lista y llama herramientas del servidor (resultados/pe4/cliente_mcp.txt)")
    story.append(codigo((res / "cliente_mcp.txt").read_text(encoding="utf-8").splitlines(), nivel["letra"],
                        nivel["cliente"], nivel["envolver"], "resultados/pe4/cliente_mcp.txt"))

    for r in trazas:
        if r["tipo"] == "aprobada_retomada":
            story += seccion_retoma(res, r, nivel)

    for encabezado, archivo in (("Bitácora del asistente de código", "bitacora_pe4.md"),
                                ("Decisiones y trade-offs", "decisiones_pe4.md"),
                                ("Ajustes por la devolución de la PE3", "ajustes_pe3.md")):
        texto = (docs / archivo).read_text(encoding="utf-8")
        story += titulo(encabezado)
        story += (markdown(texto, nivel) if tiene_contenido(texto)
                  else [P(esc(f"(sin contenido todavía en docs/{archivo})"), chico)])
    return story


def construir(story: list, salida: Path, borrador: bool) -> int:
    def pie(c, doc):
        c.saveState()
        c.setFont("Helvetica", 6.8)
        c.setFillColor(g.GRIS)
        c.drawString(14 * mm, 8 * mm, f"FDE - Pre-Entrega 4 - Agente con aprobación humana - {AUTOR}")
        c.drawRightString(A4[0] - 14 * mm, 8 * mm, f"Página {doc.page}")
        c.setStrokeColor(g.AZUL)
        c.setLineWidth(1.5)
        c.line(14 * mm, A4[1] - 9 * mm, A4[0] - 14 * mm, A4[1] - 9 * mm)
        if borrador:
            c.setFillColor(g.ROJO)
            c.setFont("Helvetica-Bold", 11)
            c.drawCentredString(A4[0] / 2, A4[1] - 7 * mm, demo.MARCA_BORRADOR)
        c.restoreState()

    SimpleDocTemplate(str(salida), pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=12 * mm,
                      bottomMargin=13 * mm, title="FDE PE4 - Agente con aprobación humana",
                      author=AUTOR).build(story, onFirstPage=pie, onLaterPages=pie)
    return len(PdfReader(str(salida)).pages)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default="https://github.com/claudio-apparicio/fde-novedades-rrhh")
    ap.add_argument("--etiqueta", default="pe4")
    ap.add_argument("--salida", default=str(RAIZ / "entrega" / "FDE_PE4_Aparicio_Claudio.pdf"))
    ap.add_argument("--resultados", default=str(demo.RES))
    ap.add_argument("--docs", default=str(RAIZ / "docs"))
    ap.add_argument("--mermaid", default=str(RAIZ / "docs" / "grafo_agente.mmd"))
    a = ap.parse_args(argv)
    for flujo in (sys.stdout, sys.stderr):
        if hasattr(flujo, "reconfigure"):
            flujo.reconfigure(encoding="utf-8", errors="replace")
    res, docs = Path(a.resultados), Path(a.docs)

    conversaciones = demo.cargar_conversaciones()
    por_id = demo.leer_trazas(res, conversaciones)
    faltan = [f"la traza de {c['id']} (python scripts/demo_agente.py --solo {c['id']})"
              for c in conversaciones if c["id"] not in por_id]
    faltan += [f"retomar {i} (python scripts/demo_agente.py --solo {i} --retomar)"
               for i, r in por_id.items() if r["turno"]["situacion"] != "terminada"]
    necesarios = [res / "cliente_mcp.txt", Path(a.mermaid), docs / "bitacora_pe4.md", docs / "decisiones_pe4.md",
                  docs / "ajustes_pe3.md"]
    faltan += [f"el archivo {p}" for p in necesarios if not p.exists()]
    if faltan:
        print("No se genera el PDF. Falta:\n  - " + "\n  - ".join(faltan))
        return 1

    trazas = [por_id[c["id"]] for c in conversaciones]
    borrador = any(demo.es_simulada(r) for r in trazas)
    salida = Path(a.salida)
    salida.parent.mkdir(parents=True, exist_ok=True)
    for nivel in NIVELES:
        paginas = construir(armar(nivel, trazas, res, docs, a), salida, borrador)
        if paginas <= MAX_PAGINAS:
            break

    print(f"PDF generado: {salida} ({paginas} páginas)")
    for archivo in ("bitacora_pe4.md", "decisiones_pe4.md"):
        if not tiene_contenido((docs / archivo).read_text(encoding="utf-8")):
            print(f"AVISO: docs/{archivo} todavía no tiene contenido")
    if borrador:
        print(f"AVISO: {demo.MARCA_BORRADOR}. Hay trazas del proveedor simulado: este PDF no se entrega.")
    if paginas > MAX_PAGINAS:
        print(f"AVISO: la consigna pide 2 a 3 páginas y quedaron {paginas}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
