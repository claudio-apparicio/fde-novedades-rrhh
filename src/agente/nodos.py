"""
Los 4 nodos del grafo (docs/contrato_pe4.md, "Nodos y flujo"): decidir, ejecutar_herramienta, pedir_aprobacion y
responder. Identificadores exactos: se usan en PasoTraza.nodo y en el Mermaid.

Cada nodo devuelve solo lo que cambia. mensajes, resultados y traza acumulan (operator.add): se devuelve la lista
con lo nuevo. Quién decide qué:
  - el modelo elige acción, herramienta y argumentos (decidir);
  - el código valida, agrega usuario_id / thread_id / aprobado_por, decide quién aprueba (src/reglas.py), frena
    toda escritura sin aprobación (ejecutar_herramienta) y redacta lo que se hizo (responder, sin modelo).
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from string import Template
from typing import Callable, Optional

from langchain_core.runnables import RunnableConfig
from langgraph.types import interrupt
from pydantic import ValidationError

from ..contrato import Aprobador, TipoError, TipoNovedad
from ..motor import DIAS
from ..precios import PRECIOS_USD_POR_MTOK
from ..proveedores import ErrorProveedor, Proveedor
from ..rag.busqueda import Buscador
from ..rag.permisos import PermisoDenegado, obtener_usuario
from ..reglas import aprobador_requerido, puede_aprobar
from . import decision as decision_modelo
from .estado import EstadoAgente
from .herramientas import (BUSCAR_DOCUMENTOS, ClienteHerramientas, DescripcionHerramienta, ErrorHerramienta,
                           buscar_documentos, descripcion_buscar_documentos)
from .modelos import DecisionHumana, PasoTraza, PendienteAprobacion

DECIDIR = "decidir"
EJECUTAR_HERRAMIENTA = "ejecutar_herramienta"
PEDIR_APROBACION = "pedir_aprobacion"
RESPONDER = "responder"

DIR_PROMPTS = Path(__file__).resolve().parents[1] / "prompts"
PLANTILLA_DECIDIR = Template((DIR_PROMPTS / "agente_decidir.txt").read_text(encoding="utf-8"))
PLANTILLA_CONTEXTO = Template((DIR_PROMPTS / "agente_contexto.txt").read_text(encoding="utf-8"))
PREFIJO_ERROR = "error: "

Reloj = Callable[[], datetime]


def _zona_buenos_aires():
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("America/Buenos_Aires")
    except Exception:  # pragma: no cover  (Windows sin tzdata: Argentina no tiene horario de verano)
        return timezone(timedelta(hours=-3), "America/Buenos_Aires")


ZONA = _zona_buenos_aires()


def reloj_por_defecto() -> datetime:
    return datetime.now(ZONA)


# ---------------------------------------------------------------------------
# Textos
# ---------------------------------------------------------------------------
def _numero(c: Decimal) -> str:
    """4 → '4'; 4.50 → '4,5'; 150000 → '150.000'."""
    texto = f"{Decimal(c).normalize():f}"
    entero, _, decimales = texto.partition(".")
    entero = f"{int(entero):,}".replace(",", ".")
    return entero + ("," + decimales if decimales else "")


LEGIBLE = {
    TipoNovedad.AUSENCIA_JUSTIFICADA: "ausencia justificada",
    TipoNovedad.AUSENCIA_INJUSTIFICADA: "ausencia injustificada",
    TipoNovedad.LICENCIA_ENFERMEDAD: "licencia por enfermedad",
    TipoNovedad.LICENCIA_PARTICULAR: "licencia particular",
    TipoNovedad.VACACIONES: "vacaciones",
    TipoNovedad.FRANCO_COMPENSATORIO: "franco compensatorio",
}


def describir_novedad(argumentos: dict) -> str:
    """'4 HS extras al 50 % al legajo 1091 el 2026-12-05' (sin verbo: sirve para 'Registrar …' y 'registré …')."""
    tipo = TipoNovedad(argumentos["tipo"])
    n = _numero(Decimal(str(argumentos["cantidad"])))
    if tipo == TipoNovedad.HORAS_EXTRAS_50:
        que = f"{n} HS extras al 50 %"
    elif tipo == TipoNovedad.HORAS_EXTRAS_100:
        que = f"{n} HS extras al 100 %"
    elif tipo == TipoNovedad.ADELANTO:
        que = f"un adelanto de ${n}"
    else:
        que = f"{n} {'día' if n == '1' else 'días'} de {LEGIBLE[tipo]}"
    desde, hasta = argumentos["fecha_desde"], argumentos.get("fecha_hasta")
    cuando = f"del {desde} al {hasta}" if hasta and hasta != desde else f"el {desde}"
    return f"{que} al legajo {argumentos['legajo']} {cuando}"


def _describir_accion(herramienta: str, argumentos: dict) -> str:
    if herramienta == "registrar_novedad":
        return describir_novedad(argumentos)
    return f"{herramienta} con {json.dumps(argumentos, ensure_ascii=False)}"


def _tipo_parametro(esquema: dict, defs: dict) -> str:
    if "$ref" in esquema:
        return _tipo_parametro(defs.get(esquema["$ref"].split("/")[-1], {}), defs)
    if "enum" in esquema:
        return "uno de " + " | ".join(str(v) for v in esquema["enum"])
    if "anyOf" in esquema:
        return " o ".join(_tipo_parametro(s, defs) for s in esquema["anyOf"] if s.get("type") != "null")
    tipo = esquema.get("type", "texto")
    if tipo == "array":
        return f"lista de ({_tipo_parametro(esquema.get('items', {}), defs)})"
    formato = {"date": "fecha AAAA-MM-DD", "decimal": "número"}.get(esquema.get("format", ""), "")
    patron = f", patrón {esquema['pattern']}" if "pattern" in esquema else ""
    return (formato or {"string": "texto", "number": "número", "integer": "entero",
                        "boolean": "true | false"}.get(tipo, tipo)) + patron


def catalogo_texto(herramientas: list[DescripcionHerramienta]) -> str:
    bloques = []
    for h in herramientas:
        marca = "solo lectura" if h.solo_lectura else "ESCRITURA: requiere aprobación de RRHH"
        defs = h.parametros.get("$defs", {})
        requeridos = set(h.parametros.get("required", []))
        lineas = [f"- {h.nombre} ({marca})", f"  {h.descripcion}", "  Parámetros:"]
        for nombre, esquema in h.parametros.get("properties", {}).items():
            obligatorio = "obligatorio" if nombre in requeridos else "opcional"
            detalle = f" · {esquema['description']}" if esquema.get("description") else ""
            lineas.append(f"    · {nombre} ({_tipo_parametro(esquema, defs)}; {obligatorio}){detalle}")
        bloques.append("\n".join(lineas))
    return "\n".join(bloques)


def _texto_resultado(r: dict) -> str:
    args = json.dumps(r.get("argumentos", {}), ensure_ascii=False)
    if r.get("tipo") == "rechazo":
        return f"{r['herramienta']}: NO se ejecutó ({r['detalle']})"
    if "error" in r:
        return f"{r['herramienta']}({args}) → ERROR: {r['error']}"
    return f"{r['herramienta']}({args}) → {json.dumps(r['salida'], ensure_ascii=False)}"


def fragmentos_vistos(resultados: list[dict]) -> list[str]:
    ids = []
    for r in resultados:
        if r.get("herramienta") == BUSCAR_DOCUMENTOS and isinstance(r.get("salida"), list):
            ids += [f["fragmento_id"] for f in r["salida"] if f["fragmento_id"] not in ids]
    return ids


def _sin_contexto(argumentos: dict) -> dict:
    return {k: v for k, v in argumentos.items() if k not in ("usuario_id", "aprobado_por", "thread_id")}


# ---------------------------------------------------------------------------
# Nodos
# ---------------------------------------------------------------------------
class Nodos:
    def __init__(self, cliente: ClienteHerramientas, proveedor: Proveedor, reloj: Optional[Reloj] = None,
                 buscador: Optional[Buscador] = None):
        if proveedor.modelo not in PRECIOS_USD_POR_MTOK:
            raise ErrorProveedor(TipoError.CONFIGURACION,
                                 f"No hay precio cargado para el modelo '{proveedor.modelo}': agregalo en "
                                 "src/precios.py con su precio publicado")
        self.cliente = cliente
        self.proveedor = proveedor
        self.reloj = reloj or reloj_por_defecto
        self.buscador = buscador
        self.fuente_tokens = "estimado" if proveedor.nombre == "simulado" else "usage"

    # -- utilidades -----------------------------------------------------------
    def herramientas(self) -> dict[str, DescripcionHerramienta]:
        catalogo = {h.nombre: h for h in self.cliente.listar()}
        catalogo[BUSCAR_DOCUMENTOS] = descripcion_buscar_documentos()
        return catalogo

    @staticmethod
    def _paso(estado: EstadoAgente, nodo: str, resultado: str, herramienta: Optional[str] = None,
              argumentos: Optional[dict] = None, **metricas) -> dict:
        datos = {"intentos": 0, "tokens_entrada": 0, "tokens_salida": 0, "costo_usd": 0.0, "ms": 0,
                 "fuente_tokens": "sin_modelo", **metricas}
        return PasoTraza(n=len(estado.get("traza") or []) + 1, nodo=nodo, herramienta=herramienta,
                         argumentos=argumentos, resultado=resultado[:200], **datos).model_dump()

    def _error(self, estado: EstadoAgente, nodo: str, motivo: str, **extra) -> dict:
        return {"fin": "error", "traza": [self._paso(estado, nodo, PREFIJO_ERROR + motivo, **extra)]}

    # -- decidir --------------------------------------------------------------
    def decidir(self, estado: EstadoAgente, config: RunnableConfig) -> dict:
        if estado["pasos"] >= estado["max_pasos"]:
            return {"fin": "limite_pasos",
                    "traza": [self._paso(estado, DECIDIR, f"límite de {estado['max_pasos']} pasos: no se llama "
                                                          "al modelo")]}
        usuario = obtener_usuario(estado["usuario"])
        ahora = self.reloj().astimezone(ZONA)
        catalogo = self.herramientas()
        resultados = estado.get("resultados") or []
        fragmentos = fragmentos_vistos(resultados)

        sistema = PLANTILLA_DECIDIR.substitute(
            dia_semana=DIAS[ahora.weekday()], fecha_hoy=ahora.date().isoformat(), rol=usuario.rol.value,
            sector=usuario.sector.value if usuario.sector else "(no aplica)",
            catalogo=catalogo_texto(list(catalogo.values())))
        conversacion = "\n".join(f"[{m['rol']}] {m['contenido']}" for m in estado.get("mensajes") or [])
        contexto_llm = PLANTILLA_CONTEXTO.substitute(
            conversacion=conversacion or "(vacía)",
            resultados="\n".join(f"{i}. {_texto_resultado(r)}" for i, r in enumerate(resultados, 1)) or "(ninguno)",
            fragmentos=", ".join(fragmentos) or "(ninguno)",
            paso=estado["pasos"] + 1, max_pasos=estado["max_pasos"])
        contexto = {"herramientas": set(catalogo), "fragmentos": fragmentos, "fecha_referencia": ahora.date()}

        r = decision_modelo.decidir(self.proveedor, sistema, [{"role": "user", "content": contexto_llm}], contexto)
        metricas = {"intentos": r.intentos, "tokens_entrada": r.tokens_entrada, "tokens_salida": r.tokens_salida,
                    "costo_usd": r.costo_usd, "ms": r.ms, "fuente_tokens": self.fuente_tokens}
        cambios: dict = {"pasos": estado["pasos"] + 1}
        if r.decision is None:
            return {**cambios, **self._error(estado, DECIDIR, r.error, **metricas)}

        d = r.decision
        cambios["decision"] = d.model_dump(mode="json")
        if d.accion == "responder":
            return {**cambios, "fin": "resuelta",
                    "traza": [self._paso(estado, DECIDIR, f"responder: {d.razon}", **metricas)]}

        if not catalogo[d.herramienta].solo_lectura:
            # Escritura, o sin la marca de solo lectura: denegado por defecto, pasa por la aprobación
            argumentos = {**d.argumentos, "usuario_id": estado["usuario"],
                          "thread_id": config["configurable"]["thread_id"]}
            if d.herramienta == "registrar_novedad":
                requerido = aprobador_requerido(TipoNovedad(d.argumentos["tipo"]),
                                                Decimal(str(d.argumentos["cantidad"])))
            else:
                requerido = Aprobador.ANALISTA_RRHH
            pendiente = PendienteAprobacion(
                herramienta=d.herramienta, argumentos=argumentos, pedido_por=estado["usuario"],
                aprobador_requerido=requerido,
                resumen=f"{'Registrar' if d.herramienta == 'registrar_novedad' else 'Ejecutar'} "
                        f"{_describir_accion(d.herramienta, d.argumentos)}")
            cambios["pendiente_aprobacion"] = pendiente.model_dump(mode="json")
            resultado = f"pide aprobación ({requerido.value}): {pendiente.resumen}"
        else:
            resultado = f"usar {d.herramienta}: {d.razon}"
        return {**cambios, "traza": [self._paso(estado, DECIDIR, resultado, d.herramienta, d.argumentos,
                                                **metricas)]}

    # -- pedir_aprobacion -----------------------------------------------------
    def pedir_aprobacion(self, estado: EstadoAgente) -> dict:
        # Primera instrucción: al retomar, LangGraph vuelve a correr el nodo entero desde acá.
        respuesta = interrupt(estado["pendiente_aprobacion"])

        pendiente = PendienteAprobacion.model_validate(estado["pendiente_aprobacion"])
        novedad = pendiente.resumen.split(" ", 1)[1]
        try:
            humana = DecisionHumana.model_validate(respuesta)
        except ValidationError as exc:
            detalle = "; ".join(e["msg"] for e in exc.errors())
            return {"pendiente_aprobacion": None,
                    **self._error(estado, PEDIR_APROBACION, f"la decisión de aprobación no es válida: {detalle}",
                                  herramienta=pendiente.herramienta)}

        rechazo = None
        try:
            aprobador = obtener_usuario(humana.aprobador_id)
        except PermisoDenegado:
            aprobador = None
        if aprobador is None:
            rechazo = ("directorio", f"{humana.aprobador_id} no puede aprobarla: no está en el directorio.")
        elif humana.aprobador_id == pendiente.pedido_por:
            rechazo = ("propio", f"{humana.aprobador_id} no puede aprobarla: nadie aprueba su propio pedido.")
        elif not puede_aprobar(aprobador.rol.value, pendiente.aprobador_requerido):
            rechazo = ("rol", f"{humana.aprobador_id} no puede aprobarla: hace falta "
                              f"{pendiente.aprobador_requerido.value}.")
        elif not humana.aprobar:
            rechazo = ("rechazo", f"{humana.aprobador_id} la rechazó. Motivo: {humana.motivo}.")

        if rechazo:
            causa, detalle = rechazo
            return {"fin": "rechazada", "pendiente_aprobacion": None, "aprobacion": None,
                    "mensajes": [{"rol": "aprobacion", "contenido": f"No se registró {novedad}: {detalle}"}],
                    "resultados": [{"tipo": "rechazo", "herramienta": pendiente.herramienta, "causa": causa,
                                    "argumentos": _sin_contexto(pendiente.argumentos), "novedad": novedad,
                                    "aprobador": humana.aprobador_id, "detalle": detalle}],
                    "traza": [self._paso(estado, PEDIR_APROBACION, f"rechazada: {detalle}", pendiente.herramienta,
                                         pendiente.argumentos)]}

        return {"aprobacion": humana.model_dump(mode="json"),
                "mensajes": [{"rol": "aprobacion", "contenido": f"{humana.aprobador_id} aprobó: {pendiente.resumen}"}],
                "traza": [self._paso(estado, PEDIR_APROBACION, f"aprobada por {humana.aprobador_id}",
                                     pendiente.herramienta, pendiente.argumentos)]}

    # -- ejecutar_herramienta -------------------------------------------------
    def ejecutar_herramienta(self, estado: EstadoAgente) -> dict:
        d = estado.get("decision") or {}
        herramienta = d.get("herramienta")
        catalogo = self.herramientas()
        if herramienta not in catalogo:
            return self._error(estado, EJECUTAR_HERRAMIENTA, f"herramienta desconocida: {herramienta}",
                               herramienta=herramienta)
        if catalogo[herramienta].solo_lectura:
            return self._leer(estado, herramienta, d.get("argumentos") or {})
        return self._escribir(estado, herramienta)

    def _leer(self, estado: EstadoAgente, herramienta: str, argumentos: dict) -> dict:
        args = {**argumentos, "usuario_id": estado["usuario"]}
        t0 = time.perf_counter()
        try:
            if herramienta == BUSCAR_DOCUMENTOS:
                salida = buscar_documentos(args, buscador=self.buscador)
            else:
                salida = self.cliente.llamar(herramienta, args)
        except ErrorHerramienta as exc:
            # El error va a resultados y se vuelve a decidir: el modelo puede reaccionar
            ms = round((time.perf_counter() - t0) * 1000)
            return {"resultados": [{"tipo": "lectura", "herramienta": herramienta, "argumentos": argumentos,
                                    "error": exc.mensaje}],
                    "mensajes": [{"rol": "herramienta", "contenido": f"{herramienta}: error: {exc.mensaje}"}],
                    "traza": [self._paso(estado, EJECUTAR_HERRAMIENTA, f"error de herramienta: {exc.mensaje}",
                                         herramienta, args, ms=ms)]}
        ms = round((time.perf_counter() - t0) * 1000)
        if herramienta == BUSCAR_DOCUMENTOS:
            resumen = "fragmentos: " + (", ".join(f["fragmento_id"] for f in salida) or "ninguno")
        else:
            resumen = json.dumps(salida, ensure_ascii=False)
        return {"resultados": [{"tipo": "lectura", "herramienta": herramienta, "argumentos": argumentos,
                                "salida": salida}],
                "mensajes": [{"rol": "herramienta", "contenido": f"{herramienta}: {resumen[:300]}"}],
                "traza": [self._paso(estado, EJECUTAR_HERRAMIENTA, resumen, herramienta, args, ms=ms)]}

    def _escribir(self, estado: EstadoAgente, herramienta: str) -> dict:
        pendiente = estado.get("pendiente_aprobacion")
        aprobacion = estado.get("aprobacion")
        # Barrera dura: sin pendiente de esa herramienta y sin aprobación afirmativa, no se escribe nada.
        if (not pendiente or pendiente.get("herramienta") != herramienta or not aprobacion
                or aprobacion.get("aprobar") is not True or not aprobacion.get("aprobador_id")):
            return {"pendiente_aprobacion": None, "aprobacion": None,
                    **self._error(estado, EJECUTAR_HERRAMIENTA, f"{herramienta} sin aprobación: no se ejecuta",
                                  herramienta=herramienta)}

        aprobador = aprobacion["aprobador_id"]
        args = {**pendiente["argumentos"], "aprobado_por": aprobador}
        novedad = pendiente["resumen"].split(" ", 1)[1]
        limpiar = {"pendiente_aprobacion": None, "aprobacion": None}
        t0 = time.perf_counter()
        try:
            salida = self.cliente.llamar(herramienta, args)
        except ErrorHerramienta as exc:
            ms = round((time.perf_counter() - t0) * 1000)
            return {**limpiar,
                    "resultados": [{"tipo": "escritura", "herramienta": herramienta,
                                    "argumentos": _sin_contexto(args), "error": exc.mensaje}],
                    **self._error(estado, EJECUTAR_HERRAMIENTA, f"{herramienta} falló: {exc.mensaje}",
                                  herramienta=herramienta, argumentos=args, ms=ms)}
        ms = round((time.perf_counter() - t0) * 1000)
        # Después de una escritura se va directo a responder: el límite de pasos nunca tapa una escritura ya
        # hecha ni habilita una segunda.
        return {**limpiar, "fin": "resuelta",
                "resultados": [{"tipo": "escritura", "herramienta": herramienta, "argumentos": _sin_contexto(args),
                                "salida": salida, "novedad": novedad, "aprobador": aprobador}],
                "mensajes": [{"rol": "herramienta",
                              "contenido": f"{herramienta}: {json.dumps(salida, ensure_ascii=False)}"}],
                "traza": [self._paso(estado, EJECUTAR_HERRAMIENTA, f"registrada: {json.dumps(salida)}",
                                     herramienta, args, ms=ms)]}

    # -- responder ------------------------------------------------------------
    def responder(self, estado: EstadoAgente) -> dict:
        """No llama al modelo: arma el texto según cómo terminó el turno."""
        texto = texto_respuesta(estado)
        return {"mensajes": [{"rol": "agente", "contenido": texto}],
                "traza": [self._paso(estado, RESPONDER, texto)]}


def herramientas_del_turno(estado: EstadoAgente) -> list[str]:
    usadas = []
    for p in (estado.get("traza") or [])[estado.get("inicio_traza", 0):]:
        if p["nodo"] == EJECUTAR_HERRAMIENTA and p["herramienta"] and p["herramienta"] not in usadas:
            usadas.append(p["herramienta"])
    return usadas


def texto_respuesta(estado: EstadoAgente) -> str:
    fin = estado.get("fin")
    if fin == "limite_pasos":
        usadas = herramientas_del_turno(estado)
        return (f"Llegué al máximo de {estado['max_pasos']} pasos sin resolver la consulta; la derivo a RRHH. "
                + (f"Alcancé a usar: {', '.join(usadas)}." if usadas else "No llegué a usar ninguna herramienta."))
    if fin == "error":
        ultimo = (estado.get("traza") or [{}])[-1].get("resultado", "")
        motivo = ultimo[len(PREFIJO_ERROR):] if ultimo.startswith(PREFIJO_ERROR) else "error inesperado"
        return f"No pude completar la consulta ({motivo}); la derivo a RRHH."
    ultimo = (estado.get("resultados") or [{}])[-1]
    if fin == "rechazada":
        return f"No registré {ultimo['novedad']}: {ultimo['detalle']}"
    d = estado.get("decision") or {}
    if d.get("accion") == "responder":
        citas = d.get("citas") or []
        return d["respuesta"] + (f"\n\nFuentes: {', '.join(citas)}" if citas else "")
    if ultimo.get("tipo") == "escritura" and "salida" in ultimo:
        return (f"Listo: registré {ultimo['novedad']} (id {ultimo['salida']['id']}), aprobada por "
                f"{ultimo['aprobador']}.")
    return "No pude completar la consulta (el turno terminó sin respuesta); la derivo a RRHH."


def requiere_humano(estado: EstadoAgente) -> bool:
    """true con limite_pasos y error, y si se usó buscar_documentos y la respuesta no tiene citas (regla de la PE3)."""
    if estado.get("fin") in ("limite_pasos", "error"):
        return True
    d = estado.get("decision") or {}
    if BUSCAR_DOCUMENTOS in herramientas_del_turno(estado) and d.get("accion") == "responder":
        return not d.get("citas")
    return False
