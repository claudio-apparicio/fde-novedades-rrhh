"""
Fórmula de la fusión híbrida (ajustes PE3 · paso 3). Correr con: pytest tests/test_fusion_hibrida.py -v

    puntaje(f) = 1 / (60 + pos_vectorial(f)) + w · 1 / (60 + pos_bm25(f))

Fija la fórmula y los pesos que documentan el README y el docstring de fusionar_rrf(). El caso P04 queda
como xfail estricto: si alguien arregla el peso en la PE6, el test pasa a XPASS y obliga a actualizarlo.
"""
import pytest

from src.rag.busqueda import CANDIDATOS, K_RRF, PESO_BM25_CON_CODIGO, fusionar_rrf, peso_bm25


def test_constantes_documentadas():
    assert (K_RRF, CANDIDATOS, PESO_BM25_CON_CODIGO) == (60, 20, 2)


def test_ejemplo_p03_puesto_9_y_2_con_pesos_1_y_2():
    vectorial = [f"V{i}" for i in range(1, 9)] + ["GUI-06#003"]      # 9.º
    bm25 = ["B1", "GUI-06#003"]                                       # 2.º
    puntajes = fusionar_rrf(vectorial, bm25, pesos=(1, 2))
    assert puntajes["GUI-06#003"] == pytest.approx(1 / 69 + 2 / 62)
    assert puntajes["GUI-06#003"] == pytest.approx(0.04675, abs=1e-5)


def test_fragmento_de_un_solo_buscador_suma_un_solo_termino():
    puntajes = fusionar_rrf(["A", "B"], ["C", "A"], pesos=(1, 2))
    assert puntajes["B"] == pytest.approx(1 / (K_RRF + 2))           # solo vectorial
    assert puntajes["C"] == pytest.approx(2 / (K_RRF + 1))           # solo BM25, con peso 2
    assert puntajes["A"] == pytest.approx(1 / (K_RRF + 1) + 2 / (K_RRF + 2))


@pytest.mark.parametrize("consulta", ["HE100", "formulario F-12", "Ley 19.032", "EXC-2026-03", "código LPA"])
def test_peso_2_con_codigo_o_numero(consulta):
    assert peso_bm25(consulta) == 2


def test_peso_1_sin_codigo():
    assert peso_bm25("¿Cuántos días de licencia le corresponden a un operario que se casa?") == 1


def test_peso_2_con_cualquier_numero_limite_documentado():
    # P06: el número de años no es un código, pero igual activa el peso (límite conocido)
    assert peso_bm25("Tengo 7 años de antigüedad") == 2


@pytest.mark.xfail(strict=True, reason="P04: pedir un código en palabras no activa el peso; se mejora y "
                                       "mide en la PE6")
def test_p04_pedir_un_codigo_en_palabras():
    assert peso_bm25("¿Con qué código cargo una licencia por examen de un empleado?") == 2
