"""
Demo de la PE4: las 5 conversaciones de datos/conversaciones_pe4.json contra la API del agente (src/agente/api.py).

La aprobación la da una persona: cuando un turno queda esperando, se muestra la acción y se pregunta en la
terminal. Solo con --sin-modelo (todo simulado) la decisión sale de guion_aprobacion, y la traza lo dice.

Uso:
    python scripts/demo_agente.py                      # c1, c2, c4, c5, y c3 hasta la pausa
    python scripts/demo_agente.py --solo c3 --retomar  # segundo proceso: retoma c3 con el mismo thread_id
    python scripts/demo_agente.py --solo c3            # c3 de nuevo, hasta la pausa
    python scripts/demo_agente.py --sin-modelo         # proveedor y embeddings simulados

Sale en resultados/pe4/: trazas/<id>.json, conversaciones.md y, de c3, el estado en pausa y las dos terminales.
Un turno anterior de la misma conversación se borra del checkpointer antes de empezarla de nuevo.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from src.agente import api  # noqa: E402
from src.agente.modelos import DecisionHumana, ErrorAgente, Turno  # noqa: E402

RUTA_CONVERSACIONES = RAIZ / "datos" / "conversaciones_pe4.json"
RES = RAIZ / "resultados" / "pe4"
INDICE_SIMULADO = RAIZ / "indice" / "simulado"      # para no pisar el índice hecho con el modelo real
MAX_PASOS_POR_DEFECTO = 6
ESCRITURA = "registrar_novedad"
FIN_ESPERADO = {"consulta": "resuelta", "aprobada_retomada": "resuelta", "rechazada": "rechazada",
                "limite": "limite_pasos"}
MARCA_BORRADOR = "BORRADOR · DATOS SIMULADOS"


class SinPersona(Exception):
    """No hay quién responda en la terminal: nunca se aprueba ni se rechaza por defecto."""


# ---------------------------------------------------------------- archivos
def cargar_conversaciones(ruta: Path | None = None) -> list[dict]:
    return json.loads((ruta or RUTA_CONVERSACIONES).read_text(encoding="utf-8"))["conversaciones"]


def dir_trazas(res: Path) -> Path:
    return res / "trazas"


def _a_json(valor):
    if hasattr(valor, "model_dump"):
        return valor.model_dump(mode="json")
    return str(valor)


def guardar_json(ruta: Path, dato) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(dato, ensure_ascii=False, indent=1, default=_a_json) + "\n", encoding="utf-8")


def leer_trazas(res: Path, conversaciones: list[dict]) -> dict[str, dict]:
    trazas = {}
    for c in conversaciones:
        ruta = dir_trazas(res) / f"{c['id']}.json"
        if ruta.exists():
            trazas[c["id"]] = json.loads(ruta.read_text(encoding="utf-8"))
    return trazas


def es_simulada(registro: dict) -> bool:
    return bool(registro.get("sin_modelo")) or registro["turno"]["proveedor"] == "simulado"


def hay_trazas_reales(res: Path, conversaciones: list[dict]) -> bool:
    return any(not es_simulada(r) for r in leer_trazas(res, conversaciones).values())


# ---------------------------------------------------------------- sistema y checkpointer
def contar_novedades(legajo: str) -> int:
    """Cuántas novedades tiene el legajo en el sistema de liquidación (total, sin el límite de 20)."""
    from src.sistema.modelo import FiltrosNovedades
    from src.sistema.repositorio import SistemaSQLite

    ruta = Path(os.getenv("RUTA_SISTEMA_DB") or RAIZ / "datos" / "sistema_liquidacion.db")
    if not ruta.exists():
        raise FileNotFoundError(f"no existe {ruta}: corré python -m src.sistema.semilla")
    total, _ = SistemaSQLite(ruta).listar_novedades(FiltrosNovedades(legajo=legajo))
    return total


def olvidar_hilos(thread_ids: list[str]) -> None:
    """Borra del checkpointer solo los hilos de la demo, para que cada corrida arranque sin memoria anterior."""
    ruta = Path(os.getenv("RUTA_CHECKPOINTS") or RAIZ / "datos" / "checkpoints_agente.db")
    if not ruta.exists():
        return
    from langgraph.checkpoint.sqlite import SqliteSaver
    with SqliteSaver.from_conn_string(str(ruta)) as saver:
        for thread_id in thread_ids:
            saver.delete_thread(thread_id)


# ---------------------------------------------------------------- resumen de una traza
def resumen_de(registro: dict) -> dict:
    """Lo que se informa de una conversación; lo usan conversaciones.md y el PDF."""
    turno = registro["turno"]
    traza = turno["traza"]
    decisiones = sum(1 for p in traza if p["nodo"] == "decidir" and p["intentos"] >= 1)
    ejecutadas = [p["herramienta"] for p in traza if p["nodo"] == "ejecutar_herramienta" and p["herramienta"]]
    herramientas = list(dict.fromkeys(ejecutadas))
    pendiente = registro.get("pendiente_mostrada")
    if pendiente and pendiente["herramienta"] not in herramientas:
        herramientas.append(f"{pendiente['herramienta']} (pedida, no ejecutada)")

    decision = registro.get("decision_humana")
    if decision:
        verbo = "aprobada" if decision["aprobar"] else "rechazada"
        origen = "guion, no una persona" if decision["origen"] == "guion" else "persona"
        aprobacion = f"{verbo} por {decision['aprobador_id']} ({origen})"
    elif turno["situacion"] == "esperando_aprobacion":
        aprobacion = "esperando"
    else:
        aprobacion = "no requirió"
    return {"pasos": decisiones, "max_pasos": registro["max_pasos"], "herramientas": herramientas,
            "aprobacion": aprobacion, "fin": turno["fin"] or "en pausa",
            "tokens_entrada": sum(p["tokens_entrada"] for p in traza),
            "tokens_salida": sum(p["tokens_salida"] for p in traza),
            "costo_usd": sum(p["costo_usd"] for p in traza), "ms": sum(p["ms"] for p in traza)}


def escribir_resumen(res: Path, conversaciones: list[dict]) -> Path:
    trazas = leer_trazas(res, conversaciones)
    lineas = ["# PE4 · Las 5 conversaciones", ""]
    if any(es_simulada(r) for r in trazas.values()):
        lineas += [f"**{MARCA_BORRADOR}**", ""]
    lineas += ["| Conversación | Usuario | Pasos (decisiones / máximo) | Herramientas | Aprobación | Fin | "
               "Tokens in / out | US$ | ms |", "|---|---|---|---|---|---|---|---|---|"]
    for c in conversaciones:
        r = trazas.get(c["id"])
        if r is None:
            lineas.append(f"| {c['id']} | {c['usuario']} | sin correr | - | - | - | - | - | - |")
            continue
        s = resumen_de(r)
        lineas.append(f"| {c['id']} | {c['usuario']} | {s['pasos']} / {s['max_pasos']} | "
                      f"{', '.join(s['herramientas']) or '-'} | {s['aprobacion']} | {s['fin']} | "
                      f"{s['tokens_entrada']} / {s['tokens_salida']} | {s['costo_usd']:.6f} | {s['ms']} |")
    controles = [r for r in trazas.values() if r.get("novedades_legajo")]
    if controles:
        lineas += ["", "## La rechazada no escribe", "",
                   "| Conversación | Legajo | Novedades antes | Novedades después | Unidad |", "|---|---|---|---|---|"]
        for r in controles:
            n = r["novedades_legajo"]
            lineas.append(f"| {r['id']} | {n['legajo']} | {n['antes']} | {n['despues']} | novedades |")
    ruta = res / "conversaciones.md"
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text("\n".join(lineas) + "\n", encoding="utf-8")
    return ruta


# ---------------------------------------------------------------- terminal
class Terminal:
    """Muestra en pantalla y se queda con las líneas, para guardar la salida real como evidencia."""

    def __init__(self):
        self.lineas: list[str] = []

    def decir(self, texto: str = "") -> None:
        print(texto)
        self.lineas.extend(texto.split("\n"))

    def guardar(self, ruta: Path, comando: str) -> None:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        cabecera = f"$ {comando}      # {datetime.now():%Y-%m-%d %H:%M}"
        ruta.write_text("\n".join([cabecera, *self.lineas]) + "\n", encoding="utf-8")


def imprimir_turno(t: Terminal, turno: Turno) -> None:
    for p in turno.traza:
        args = f" {json.dumps(p.argumentos, ensure_ascii=False, default=str)}" if p.argumentos else ""
        t.decir(f"  {p.n}. {p.nodo}" + (f" · {p.herramienta}" if p.herramienta else "") + args)
        t.decir(f"     → {p.resultado}  [{p.tokens_entrada}/{p.tokens_salida} tokens, {p.ms} ms]")
    if turno.situacion == "terminada":
        t.decir(f"  fin = {turno.fin} · requiere_humano = {'sí' if turno.requiere_humano else 'no'}")
        t.decir(f"  Respuesta: {turno.respuesta}")


def mostrar_pendiente(t: Terminal, pendiente: dict) -> None:
    t.decir("")
    t.decir("  APROBACIÓN PENDIENTE")
    t.decir(f"  Acción:      {pendiente['resumen']}")
    t.decir(f"  Herramienta: {pendiente['herramienta']}")
    t.decir(f"  Parámetros:  {json.dumps(pendiente['argumentos'], ensure_ascii=False, default=str)}")
    t.decir(f"  La pidió:    {pendiente['pedido_por']} · tiene que aprobar: {pendiente['aprobador_requerido']}")


def _preguntar(texto: str) -> str:
    try:
        return input(texto).strip()
    except EOFError:
        raise SinPersona("no hay una terminal interactiva: la aprobación la da una persona y acá no se decide "
                         "nada por defecto") from None


def decidir(t: Terminal, conv: dict, sin_modelo: bool) -> tuple[DecisionHumana, str]:
    """La decisión sobre la acción pendiente: de una persona o, con --sin-modelo, del guion."""
    if sin_modelo:
        guion = conv.get("guion_aprobacion")
        if not guion:
            raise SinPersona(f"{conv['id']} quedó esperando aprobación y no tiene guion_aprobacion")
        decision = DecisionHumana(**guion)
        t.decir(f"  [--sin-modelo] decisión del GUION, no de una persona: aprobar={decision.aprobar}, "
                f"aprobador={decision.aprobador_id}")
        return decision, "guion"

    from src.rag.permisos import PermisoDenegado, obtener_usuario
    respuesta = ""
    while respuesta not in ("s", "n"):
        respuesta = _preguntar("  ¿Se aprueba? (s/n): ").lower()
    while True:
        aprobador = _preguntar("  Id del aprobador (por ejemplo, ANA-001 o JEF-001): ").upper()
        try:
            obtener_usuario(aprobador)
            break
        except PermisoDenegado:
            print(f"  '{aprobador}' no está en datos/usuarios.json")
    motivo = None
    while respuesta == "n" and not motivo:
        motivo = _preguntar("  Motivo del rechazo: ")
    decision = DecisionHumana(aprobar=respuesta == "s", aprobador_id=aprobador, motivo=motivo)
    t.decir(f"  Respondió una persona: {'aprueba' if decision.aprobar else 'rechaza'} · {decision.aprobador_id}"
            + (f" · motivo: {decision.motivo}" if decision.motivo else ""))
    return decision, "persona"


# ---------------------------------------------------------------- las conversaciones
def max_pasos_efectivo(conv: dict) -> int:
    return conv["max_pasos"] or int(os.getenv("MAX_PASOS_AGENTE") or MAX_PASOS_POR_DEFECTO)


def legajo_de(conv: dict) -> Optional[str]:
    m = re.search(r"legajo (\d{4})", conv["mensaje"])
    return m.group(1) if m else None


def _registro_nuevo(conv: dict, sin_modelo: bool) -> dict:
    return {"id": conv["id"], "tipo": conv["tipo"], "usuario": conv["usuario"], "thread_id": conv["thread_id"],
            "mensaje": conv["mensaje"], "max_pasos": max_pasos_efectivo(conv), "esperado": conv["esperado"],
            "fecha": datetime.now().isoformat(timespec="seconds"), "sin_modelo": sin_modelo,
            "turno": None, "pendiente_mostrada": None, "decision_humana": None, "novedades_legajo": None,
            "procesos": {"inicio": os.getpid()}}


def _cerrar(t: Terminal, res: Path, conv: dict, registro: dict, turno: Turno) -> bool:
    """Guarda la traza. Devuelve False si algo que tiene que cumplirse no se cumplió."""
    registro["turno"] = turno.model_dump(mode="json")
    bien = True
    control = registro.get("novedades_legajo")
    if control and turno.situacion == "terminada":
        control["despues"] = contar_novedades(control["legajo"])
        bien = control["antes"] == control["despues"]
        t.decir(f"  Novedades del legajo {control['legajo']}: antes {control['antes']}, después "
                f"{control['despues']}" + ("" if bien else "  ← ERROR: una rechazada no puede escribir"))
    if turno.situacion == "terminada" and turno.fin != FIN_ESPERADO[conv["tipo"]]:
        t.decir(f"  AVISO: se esperaba fin={FIN_ESPERADO[conv['tipo']]} y terminó fin={turno.fin} "
                f"(esperado: {conv['esperado']})")
    guardar_json(dir_trazas(res) / f"{conv['id']}.json", registro)
    return bien


def empezar(res: Path, conv: dict, sin_modelo: bool, comando: str) -> bool:
    t = Terminal()
    pausa = conv["retomar_en_otro_proceso"]
    tid = conv["thread_id"]
    t.decir(f"\n== {conv['id']} · {conv['tipo']} · {conv['usuario']} · thread_id {tid} · "
            f"máximo de pasos {max_pasos_efectivo(conv)} · proceso {os.getpid()}")
    t.decir(f"  Mensaje: {conv['mensaje']}")
    registro = _registro_nuevo(conv, sin_modelo)
    if conv["tipo"] == "rechazada":
        legajo = legajo_de(conv)
        registro["novedades_legajo"] = {"legajo": legajo, "antes": contar_novedades(legajo), "despues": None}

    turno = api.iniciar(conv["usuario"], conv["mensaje"], tid, max_pasos=conv["max_pasos"])
    imprimir_turno(t, turno)
    bien = True
    if turno.situacion == "esperando_aprobacion":
        registro["pendiente_mostrada"] = turno.pendiente.model_dump(mode="json")
        mostrar_pendiente(t, registro["pendiente_mostrada"])
        if pausa:
            guardar_json(dir_trazas(res) / f"{conv['id']}_estado_en_pausa.json", api.estado(tid))
            t.decir(f"  El proceso termina acá. Para retomarla en otro:\n"
                    f"    python scripts/demo_agente.py --solo {conv['id']} --retomar"
                    + (" --sin-modelo" if sin_modelo else ""))
        else:
            registro["turno"] = turno.model_dump(mode="json")
            guardar_json(dir_trazas(res) / f"{conv['id']}.json", registro)  # queda registrada aunque se corte acá
            decision, origen = decidir(t, conv, sin_modelo)
            registro["decision_humana"] = {"origen": origen, **decision.model_dump(mode="json")}
            turno = api.reanudar(tid, decision)
            imprimir_turno(t, turno)
    elif pausa:
        t.decir("  AVISO: se esperaba que quedara esperando aprobación para retomarla en otro proceso")
        bien = sin_modelo
    bien = _cerrar(t, res, conv, registro, turno) and bien
    if pausa:
        t.guardar(dir_trazas(res) / f"{conv['id']}_terminal_pausa.txt", comando)
    return bien


def pendiente_del_estado(guardado: dict) -> Optional[dict]:
    valores = guardado.get("values") if isinstance(guardado.get("values"), dict) else guardado
    pendiente = valores.get("pendiente_aprobacion")
    return pendiente.model_dump(mode="json") if hasattr(pendiente, "model_dump") else pendiente


def retomar(res: Path, conv: dict, sin_modelo: bool, comando: str) -> bool:
    t = Terminal()
    tid = conv["thread_id"]
    ruta = dir_trazas(res) / f"{conv['id']}.json"
    if not ruta.exists():
        print(f"No hay traza de {conv['id']}: corré primero python scripts/demo_agente.py --solo {conv['id']}")
        return False
    registro = json.loads(ruta.read_text(encoding="utf-8"))
    t.decir(f"\n== {conv['id']} · se retoma el thread_id {tid} · proceso {os.getpid()}")
    pendiente = pendiente_del_estado(api.estado(tid))
    if not pendiente:
        t.decir("  No hay ninguna aprobación pendiente en ese hilo: no hay nada para retomar.")
        return sin_modelo
    mostrar_pendiente(t, pendiente)
    decision, origen = decidir(t, conv, sin_modelo)
    turno = api.reanudar(tid, decision)
    imprimir_turno(t, turno)
    registro.update(sin_modelo=sin_modelo or registro["sin_modelo"], pendiente_mostrada=pendiente,
                    decision_humana={"origen": origen, **decision.model_dump(mode="json")})
    registro["procesos"]["retoma"] = os.getpid()
    bien = _cerrar(t, res, conv, registro, turno)
    t.guardar(dir_trazas(res) / f"{conv['id']}_terminal_retoma.txt", comando)
    return bien


def borrar_salidas(res: Path, conv: dict) -> None:
    cid = conv["id"]
    for nombre in (f"{cid}.json", f"{cid}_estado_en_pausa.json", f"{cid}_terminal_pausa.txt",
                   f"{cid}_terminal_retoma.txt"):
        (dir_trazas(res) / nombre).unlink(missing_ok=True)


def preparar_entorno(sin_modelo: bool) -> None:
    if sin_modelo:      # antes que el .env: load_dotenv no pisa lo que ya está definido
        os.environ.update(PROVEEDOR_LLM="simulado", EMBEDDINGS="simulado", SIMULAR="",
                          INDICE_DIR=str(INDICE_SIMULADO))
    try:
        from dotenv import load_dotenv
        load_dotenv(RAIZ / ".env")
    except ImportError:  # pragma: no cover
        pass


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Las 5 conversaciones de la PE4")
    ap.add_argument("--solo", help="id de una sola conversación (c1 a c5)")
    ap.add_argument("--retomar", action="store_true", help="retoma la conversación de --solo que quedó en pausa")
    ap.add_argument("--sin-modelo", action="store_true",
                    help="proveedor y embeddings simulados; las aprobaciones salen de guion_aprobacion")
    ap.add_argument("--pisar", action="store_true", help="con --sin-modelo, permite reemplazar trazas reales")
    a = ap.parse_args(argv)
    argv = sys.argv[1:] if argv is None else argv
    comando = " ".join(["python scripts/demo_agente.py", *argv])

    for flujo in (sys.stdout, sys.stderr):
        if hasattr(flujo, "reconfigure"):
            flujo.reconfigure(encoding="utf-8", errors="replace")
    conversaciones = cargar_conversaciones()
    por_id = {c["id"]: c for c in conversaciones}
    if a.retomar and not a.solo:
        ap.error("--retomar va con --solo <id>")
    if a.solo and a.solo not in por_id:
        ap.error(f"no existe la conversación '{a.solo}' (hay: {', '.join(por_id)})")
    preparar_entorno(a.sin_modelo)
    if a.sin_modelo and not a.pisar and hay_trazas_reales(RES, conversaciones):
        print(f"Hay trazas de una corrida real en {dir_trazas(RES)}: --sin-modelo las reemplazaría por datos "
              "simulados. Agregá --pisar si es lo que querés.")
        return 1

    if a.solo:
        elegidas = [por_id[a.solo]]
    else:       # las que se retoman van al final: lo último que se ve es cómo seguirlas
        elegidas = sorted(conversaciones, key=lambda c: c["retomar_en_otro_proceso"])
    if not a.retomar:
        for conv in elegidas:
            borrar_salidas(RES, conv)
        olvidar_hilos([c["thread_id"] for c in elegidas])

    fallas = []
    for conv in elegidas:
        try:
            paso = retomar if a.retomar else empezar
            if not paso(RES, conv, a.sin_modelo, comando):
                fallas.append(conv["id"])
        except NotImplementedError as exc:
            print(f"El agente todavía no está integrado en esta rama ({exc}).")
            return 1
        except (ErrorAgente, SinPersona) as exc:
            print(f"  ERROR en {conv['id']}: {exc}")
            fallas.append(conv["id"])
        except Exception as exc:  # una conversación que falla no frena a las demás
            print(f"  ERROR en {conv['id']}: {type(exc).__name__}: {exc}")
            fallas.append(conv["id"])

    print(f"\nResumen: {escribir_resumen(RES, conversaciones)}")
    if fallas:
        print(f"Con problemas: {', '.join(fallas)}")
    return 1 if fallas else 0


if __name__ == "__main__":
    sys.exit(main())
