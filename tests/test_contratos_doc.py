"""
docs/contratos.md sigue al código (ajustes PE3 · paso 4). Correr con: pytest tests/test_contratos_doc.py -v

Mismo criterio que tests/test_repo.py con .env.example: si se agrega un campo a un modelo o una clave a los
metadatos de un fragmento y no se documenta, este test falla.
"""
import re
from pathlib import Path

import pytest

from src.rag.busqueda import FragmentoRecuperado
from src.rag.documentos import cargar_documentos, fragmentar
from src.rag.responder import Fuente, RespuestaRAG

RAIZ = Path(__file__).resolve().parents[1]
CONTRATOS = (RAIZ / "docs" / "contratos.md").read_text("utf-8")
EN_BACKTICKS = set(re.findall(r"`([^`\n]+)`", CONTRATOS))


def _claves_metadatos() -> list[str]:
    doc = cargar_documentos()[0]
    return list(fragmentar(doc, "seccion")[0].metadatos())


@pytest.mark.parametrize("modelo", [FragmentoRecuperado, Fuente, RespuestaRAG], ids=lambda m: m.__name__)
def test_cada_campo_del_modelo_esta_documentado(modelo):
    faltan = [c for c in modelo.model_fields if c not in EN_BACKTICKS]
    assert not faltan, f"{modelo.__name__}: campos sin documentar en docs/contratos.md: {faltan}"


def test_cada_clave_de_los_metadatos_esta_documentada():
    claves = _claves_metadatos()
    assert "rol_supervisor" in claves                       # control: incluye los booleanos por rol
    faltan = [c for c in claves if c not in EN_BACKTICKS and f"`{c}`" not in CONTRATOS]
    assert not faltan, f"claves de Fragmento.metadatos() sin documentar: {faltan}"


@pytest.mark.parametrize("archivo,funcion", [("src/rag/ingesta.py", "ingestar"),
                                             ("src/rag/busqueda.py", "buscar"),
                                             ("src/rag/responder.py", "responder")])
def test_firma_igual_al_codigo(archivo, funcion):
    codigo = (RAIZ / archivo).read_text("utf-8")
    firma = re.search(rf"^def {funcion}\(.*?\).*?:$", codigo, re.M | re.S).group(0)
    firma = firma[:-1]                                     # sin los dos puntos finales
    assert firma in CONTRATOS, f"la firma de {funcion}() en docs/contratos.md no es la del código"


def test_readme_linkea_los_contratos():
    assert "docs/contratos.md" in (RAIZ / "README.md").read_text("utf-8")
