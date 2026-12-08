import math

from piaget_ai.geo import IndiceEspacial, distancia_km, distancia_m, estimar_a_pe
from piaget_ai.modelos import Coordenada

LISBOA = Coordenada(38.7223, -9.1393)
PORTO = Coordenada(41.1579, -8.6291)


def test_haversine_lisboa_porto():
    assert 272 < distancia_km(LISBOA, PORTO) < 276  # ≈ 274 km em linha reta


def test_distancia_zero_e_simetria():
    assert distancia_m(LISBOA, LISBOA) == 0
    assert math.isclose(distancia_m(LISBOA, PORTO), distancia_m(PORTO, LISBOA))


def test_antipodas_sem_erro_matematico():
    # o argumento do asin pode passar ligeiramente de 1 por arredondamento
    d = distancia_m(Coordenada(0, 0), Coordenada(0, 180))
    assert math.isclose(d, math.pi * 6_371_008.8, rel_tol=1e-6)


def test_um_grau_de_latitude():
    assert math.isclose(distancia_m(Coordenada(38, -9), Coordenada(39, -9)), 111_195, rel_tol=1e-3)


def test_estimar_a_pe():
    dist, dur = estimar_a_pe(1000)
    assert dist == 1300 and math.isclose(dur, 1300 / 1.25)


def test_indice_espacial():
    idx = IndiceEspacial()
    piaget = Coordenada(38.6664, -9.1769)
    idx.adicionar("perto", Coordenada(38.6670, -9.1770))     # ~70 m
    idx.adicionar("medio", Coordenada(38.6700, -9.1769))     # ~400 m
    idx.adicionar("longe", Coordenada(38.7412, -9.1663))     # ~8 km
    res = idx.proximos(piaget, 500)
    assert [i for i, _ in res] == ["perto", "medio"]
    assert res[0][1] < res[1][1]
    assert idx.proximos(piaget, 20) == []


def test_indice_espacial_fronteira_de_celulas():
    idx = IndiceEspacial(celula_m=100)
    idx.adicionar("a", Coordenada(38.6664, -9.1769))
    # ponto noutra célula mas a <100 m
    assert idx.proximos(Coordenada(38.6671, -9.1769), 100)[0][0] == "a"
