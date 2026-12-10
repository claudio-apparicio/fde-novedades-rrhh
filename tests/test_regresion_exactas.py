"""
Regresiones de las consultas exactas C1 a C8 (ajustes PE3 · paso 5).

Las 8 consultas de datos/consultas_contraste.json (códigos, formularios, normas). Acierto = entre los primeros
3 resultados hay un fragmento del documento esperado que contiene el término exacto (mismo criterio que
scripts/medir_rag.py).

  a) BM25, en "seccion" y "fijo300": corre siempre, sin descargas (fixtures de tests/conftest.py).
  b) Híbrida con embeddings reales, en "seccion": solo con EMBEDDINGS=local y el modelo ya descargado en
     modelos/. Si no, se saltea con el motivo. Correr con: pytest -m embeddings_reales -v
"""
import json
import os
from pathlib import Path

import pytest

from src.rag.permisos import obtener_usuario

RAIZ = Path(__file__).resolve().parents[1]
CONTRASTE = json.loads((RAIZ / "datos" / "consultas_contraste.json").read_text("utf-8"))
CONSULTAS = CONTRASTE["consultas"]
K = CONTRASTE["k"]


def _acierto(buscador, c: dict, modo: str) -> tuple[bool, list[str]]:
    r = buscador.buscar(c["consulta"], obtener_usuario(c["usuario"]), k=K, modo=modo)
    ok = any(f.documento == c["documento"] and c["termino"].lower() in f.texto.lower() for f in r)
    return ok, [f.fragmento_id for f in r]


def test_son_las_8_consultas_con_k_3():
    assert K == 3 and [c["id"] for c in CONSULTAS] == [f"C{i}" for i in range(1, 9)]


# ---------------------------------------------------------------------------
# a) BM25: corre siempre (el fixture `buscador` va con "seccion" y "fijo300")
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("c", CONSULTAS, ids=lambda c: c["id"])
def test_bm25_acierta_consulta_exacta(buscador, c):
    ok, top = _acierto(buscador, c, "bm25")
    assert ok, f"{c['id']} '{c['consulta']}': no hay un fragmento de {c['documento']} con '{c['termino']}' en {top}"


# ---------------------------------------------------------------------------
# b) Híbrida con embeddings reales
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def buscador_real(tmp_path_factory):
    try:
        from dotenv import load_dotenv
        load_dotenv()                                   # EMBEDDINGS puede venir del .env
    except ImportError:  # pragma: no cover
        pass
    if os.getenv("EMBEDDINGS", "").strip().lower() != "local":
        pytest.skip("necesita EMBEDDINGS=local (ahora: "
                    f"'{os.getenv('EMBEDDINGS', '') or 'sin definir'}'); correr en la PC con el modelo")
    if not any((RAIZ / "modelos").glob("models--*")):
        pytest.skip("el modelo de embeddings no está en modelos/ y este test no descarga: "
                    "corré antes python -m src.rag.ingesta con EMBEDDINGS=local")

    from src.rag.busqueda import Buscador
    from src.rag.embeddings import MODELO_LOCAL_POR_DEFECTO, EmbeddingsLocal
    from src.rag.ingesta import crear_cliente, ingestar
    previo = os.environ.get("HF_HUB_OFFLINE")
    os.environ["HF_HUB_OFFLINE"] = "1"                  # usa solo lo que ya está en modelos/
    try:
        emb = EmbeddingsLocal(os.getenv("EMBEDDINGS_MODELO", "").strip() or MODELO_LOCAL_POR_DEFECTO)
        emb.consulta("prueba")
    except Exception as exc:
        pytest.skip(f"no se pudo cargar el modelo de embeddings sin descargar: {exc}")
    finally:
        if previo is None:
            os.environ.pop("HF_HUB_OFFLINE", None)
        else:
            os.environ["HF_HUB_OFFLINE"] = previo
    coleccion = ingestar(config="seccion", cliente=crear_cliente(tmp_path_factory.mktemp("indice_real")),
                         embeddings=emb)
    return Buscador(coleccion, emb)


@pytest.mark.embeddings_reales
@pytest.mark.parametrize("c", CONSULTAS, ids=lambda c: c["id"])
def test_hibrida_con_embeddings_reales_acierta(buscador_real, c):
    ok, top = _acierto(buscador_real, c, "hibrida")
    assert ok, f"{c['id']} '{c['consulta']}': no hay un fragmento de {c['documento']} con '{c['termino']}' en {top}"
