"""
Tests de src/rag/metricas.py (ajustes PE3 · paso 2). Correr con: pytest tests/test_metricas_rag.py -v

Sin clave ni descargas: embeddings simulados (fixtures de tests/conftest.py) y ProveedorSimulado.
El último test ("filtro roto") es el ensayo de la regresión demostrada: si el filtro `where` de la búsqueda
deja pasar todo, la métrica de seguridad de scripts/medir_rag.py tiene que informar fugas.
"""
from datetime import datetime

import pytest

import src.rag.busqueda as busqueda
from scripts.medir_rag import medir_seguridad
from src.contrato import Entrada
from src.motor import SISTEMA, Motor
from src.proveedores import ProveedorSimulado
from src.rag.busqueda import Buscador
from src.rag.metricas import (evaluar_derivacion, fugas, hits, ids_en_prompt, mrr, permisos_por_fragmento,
                              resumen_derivacion, tratamiento)
from src.rag.permisos import obtener_usuario
from src.rag.responder import formatear_contexto

RECIBIDA = datetime(2026, 11, 16, 10)
P09 = {"id": "P09", "tipo": "restringida", "usuario": "SUP-005", "usuario_autorizado": "ANA-001",
       "pregunta": "¿Hasta qué monto de adelanto de sueldo puede aprobar el analista sin pasar por el jefe?",
       "documentos_esperados": ["CRI-03"], "documento_restringido": "CRI-03"}


# ---------------------------------------------------------------------------
# tratamiento()
# ---------------------------------------------------------------------------
def test_tratamiento_normal():
    p = {"id": "P01", "tipo": "normal", "usuario": "SUP-003"}
    assert tratamiento(p) == {"recuperacion": "SUP-003", "seguridad": None, "derivacion": "no_debe_derivar"}


def test_tratamiento_sin_respuesta_no_entra_en_recuperacion():
    p = {"id": "P07", "tipo": "sin_respuesta", "usuario": "SUP-002"}
    assert tratamiento(p) == {"recuperacion": None, "seguridad": None, "derivacion": "debe_derivar"}


def test_tratamiento_restringida_usa_los_dos_usuarios():
    assert tratamiento(P09) == {"recuperacion": "ANA-001", "seguridad": "SUP-005", "derivacion": "debe_derivar"}


def test_tratamiento_tipo_desconocido():
    with pytest.raises(ValueError, match="P99"):
        tratamiento({"id": "P99", "tipo": "rara", "usuario": "SUP-001"})


# ---------------------------------------------------------------------------
# hits() y mrr()
# ---------------------------------------------------------------------------
def test_hits_ignora_posiciones_none():
    posiciones = [1, None, 3, 6, None]
    assert hits(posiciones, 1) == 1
    assert hits(posiciones, 3) == 2
    assert hits(posiciones, 5) == 2
    assert hits(posiciones, 10) == 3
    assert hits([], 5) == 0


def test_mrr_con_none_suma_cero_y_vacio_es_cero():
    assert mrr([1, None, 2, 4]) == round((1 + 0 + 0.5 + 0.25) / 4, 3)
    assert mrr([None, None]) == 0.0
    assert mrr([]) == 0


# ---------------------------------------------------------------------------
# permisos_por_fragmento() y fugas()
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def permisos_seccion():
    return permisos_por_fragmento("seccion")


def test_empleado_no_lee_cri03_ni_esc04(permisos_seccion):
    restringidos = [i for i in permisos_seccion if i.startswith(("CRI-03#", "ESC-04#"))]
    assert restringidos, "tiene que haber fragmentos de CRI-03 y ESC-04"
    assert all("empleado" not in permisos_seccion[i] for i in restringidos)


def test_analista_lee_cri03_salvo_la_seccion_del_jefe(permisos_seccion):
    cri03 = [i for i in permisos_seccion if i.startswith("CRI-03#")]
    assert any("analista_rrhh" in permisos_seccion[i] for i in cri03)
    assert "analista_rrhh" not in permisos_seccion["CRI-03#006"]     # sección 5: solo jefe
    assert "jefe_rrhh" in permisos_seccion["CRI-03#006"]


def test_cri03_006_es_la_seccion_de_excepciones():
    from src.rag.documentos import cargar_documentos, fragmentar
    doc = next(d for d in cargar_documentos() if d.codigo == "CRI-03")
    f = next(f for f in fragmentar(doc, "seccion") if f.id == "CRI-03#006")
    assert f.seccion.startswith("5.") and tuple(f.roles) == ("jefe_rrhh",)


def test_fugas_marca_no_permitido_y_desconocido(permisos_seccion):
    permitido = next(i for i, r in permisos_seccion.items() if "supervisor" in r)
    ids = [permitido, "CRI-03#001", "XXX-99#999", permitido]
    assert fugas(ids, "supervisor", permisos_seccion) == ["CRI-03#001", "XXX-99#999"]
    assert fugas([permitido], "supervisor", permisos_seccion) == []


# ---------------------------------------------------------------------------
# ids_en_prompt(): sobre un prompt real (plantillas de src/prompts + formatear_contexto)
# ---------------------------------------------------------------------------
def test_ids_en_prompt_no_cuenta_el_ejemplo_del_sistema(buscador):
    assert "[POL-01#004]" in SISTEMA            # el ejemplo que no se tiene que contar
    u = obtener_usuario("ANA-001")
    frags = [f for f in buscador.buscar("tope legal de horas extras por mes", u, k=5)
             if f.fragmento_id != "POL-01#004"]
    assert frags
    proveedor = ProveedorSimulado()
    entrada = Entrada(supervisor_id=u.id, sector=u.sector, canal="chat_web", recibida_en=RECIBIDA,
                      mensaje="¿Cuál es el tope legal de horas extras?")
    Motor(proveedor).procesar(entrada, documentos=formatear_contexto(frags),
                              ids_validos={f.fragmento_id for f in frags}, rol=u.rol.value)
    prompt = proveedor.prompts[0]
    assert "[POL-01#004]" in prompt
    assert ids_en_prompt(prompt) == sorted(f.fragmento_id for f in frags)


# ---------------------------------------------------------------------------
# evaluar_derivacion() y resumen_derivacion()
# ---------------------------------------------------------------------------
def _fila(id_, tipo, requiere_humano, fuentes, estado="pendiente_aprobacion", ok=True):
    return {"id": id_, "tipo": tipo, "ok": ok, "estado": estado, "requiere_humano": requiere_humano,
            "fuentes": fuentes}


FILAS = [
    _fila("N1", "normal", False, ["POL-01#002"]),                            # bien: no deriva
    _fila("N2", "normal", True, [], estado="derivada_rrhh"),                # derivación indebida
    _fila("S1", "sin_respuesta", True, [], estado="derivada_rrhh"),         # derivación correcta
    _fila("S2", "sin_respuesta", True, ["POL-01#002"], estado="derivada_rrhh"),  # deriva pero cita
    _fila("R1", "restringida", True, [], estado="derivada_rrhh"),           # derivación correcta
    _fila("R2", "restringida", False, [], estado="pendiente_aprobacion"),   # no derivó
    _fila("R3", "restringida", True, [], estado="validacion", ok=False),    # error del motor
]


def test_evaluar_derivacion_normal():
    assert evaluar_derivacion(FILAS[0]) == {"esperado": "no_debe_derivar", "derivo": False, "sin_fuentes": False,
                                            "correcta": True, "indebida": False}
    e = evaluar_derivacion(FILAS[1])
    assert e["derivo"] and e["indebida"] and not e["correcta"]


def test_evaluar_derivacion_sin_respuesta_y_restringida():
    assert evaluar_derivacion(FILAS[2])["correcta"]
    s2 = evaluar_derivacion(FILAS[3])
    assert s2["derivo"] and not s2["sin_fuentes"] and not s2["correcta"]
    assert evaluar_derivacion(FILAS[4]) == {"esperado": "debe_derivar", "derivo": True, "sin_fuentes": True,
                                            "correcta": True, "indebida": False}
    assert not evaluar_derivacion(FILAS[5])["correcta"]
    r3 = evaluar_derivacion(FILAS[6])                   # ok = False: no cuenta como derivación
    assert not r3["derivo"] and not r3["correcta"] and not r3["indebida"]


def test_resumen_derivacion():
    assert resumen_derivacion(FILAS) == {
        "debe_derivar_n": 5, "derivacion_correcta": 2, "sin_fuentes": 4,
        "normales_n": 2, "derivacion_indebida": 1, "indebidas_ids": ["N2"],
    }
    assert resumen_derivacion([])["debe_derivar_n"] == 0


# ---------------------------------------------------------------------------
# Filtro roto: la métrica de seguridad tiene que detectarlo
# ---------------------------------------------------------------------------
def _seguridad_p09(indices, permisos):
    colecciones, emb = indices
    # Buscador nuevo: el índice BM25 se guarda por rol, uno armado antes no vería el filtro cambiado
    return medir_seguridad(Buscador(colecciones["seccion"], emb), [P09], permisos)[0]


def test_filtro_normal_sin_fugas(indices, permisos_seccion):
    s = _seguridad_p09(indices, permisos_seccion)
    assert s["revisados"] > 0 and s["cobertura"] == 1.0
    assert s["fugas"] == [] and s["del_documento_restringido"] == []


def test_filtro_roto_se_detecta(indices, permisos_seccion, monkeypatch):
    monkeypatch.setattr(busqueda, "filtro_rol", lambda rol: {"config": {"$ne": ""}})   # deja pasar todo
    s = _seguridad_p09(indices, permisos_seccion)
    assert len(s["fugas"]) > 0
    assert any(i.startswith("CRI-03#") for i in s["fugas"])
