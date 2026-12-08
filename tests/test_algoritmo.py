import heapq
import math
import random

import pytest

from piaget_ai.algoritmo import a_estrela


def grafo_para_vizinhos(g):
    return lambda no, custo: [(v, custo + w, (no, v)) for v, w in g.get(no, {}).items()]


def dijkstra(g, ini, fim):
    dist, fila = {ini: 0}, [(0, ini)]
    while fila:
        d, n = heapq.heappop(fila)
        if d > dist[n]:
            continue
        for v, w in g.get(n, {}).items():
            if d + w < dist.get(v, math.inf):
                dist[v] = d + w
                heapq.heappush(fila, (d + w, v))
    return dist.get(fim)


def test_caminho_simples():
    g = {"A": {"B": 2, "C": 5}, "B": {"C": 1, "D": 7}, "C": {"D": 2}}
    r = a_estrela("A", "D", grafo_para_vizinhos(g), lambda n: 0)
    assert r.nos == ["A", "B", "C", "D"] and r.custo == 5
    assert r.arestas == [("A", "B"), ("B", "C"), ("C", "D")]


def test_sem_caminho_devolve_none_em_vez_de_rebentar():
    g = {"A": {"B": 1}, "C": {"D": 1}}
    assert a_estrela("A", "D", grafo_para_vizinhos(g), lambda n: 0) is None


def test_inicio_igual_ao_objetivo():
    r = a_estrela("A", "A", grafo_para_vizinhos({}), lambda n: 0)
    assert r.nos == ["A"] and r.custo == 0 and r.arestas == []


def test_no_sem_arestas_nao_da_keyerror():
    # o original fazia grafo[no] e rebentava com nós inexistentes
    assert a_estrela("X", "Y", grafo_para_vizinhos({}), lambda n: 0) is None


def test_custo_negativo_levanta_erro():
    with pytest.raises(ValueError):
        a_estrela("A", "B", lambda n, g: [("B", g - 1, None)], lambda n: 0)


def test_heuristica_admissivel_mas_inconsistente_continua_otima():
    # h(B)=10 é admissível (custo real B→D = 1+... ) mas inconsistente com h(A)=0: força reabertura
    g = {"A": {"B": 1, "C": 1}, "C": {"B": 1}, "B": {"D": 10}, "D": {}}
    h = {"A": 0, "B": 10, "C": 0, "D": 0}
    r = a_estrela("A", "D", grafo_para_vizinhos(g), lambda n: h[n])
    assert r.custo == 11


def test_limite_de_expansoes():
    infinito = lambda n, g: [(n + 1, g + 1, None)]
    assert a_estrela(0, -1, infinito, lambda n: 0, limite_expansoes=50) is None


def test_custos_dependentes_do_tempo():
    # só há partida às 10 e às 20 em A→B; chegar a A no instante 12 obriga a esperar pela de 20
    def viz(no, g):
        if no == "A":
            dep = 10 if g <= 10 else 20 if g <= 20 else None
            if dep is not None:
                yield "B", dep + 5, "via"
    assert a_estrela("A", "B", viz, lambda n: 0, g_inicial=12).custo == 25
    assert a_estrela("A", "B", viz, lambda n: 0, g_inicial=5).custo == 15


@pytest.mark.parametrize("semente", range(25))
def test_igual_a_dijkstra_em_grafos_aleatorios(semente):
    rnd = random.Random(semente)
    pos = {i: (rnd.random(), rnd.random()) for i in range(40)}
    g = {i: {} for i in pos}
    for i in pos:
        for j in rnd.sample(list(pos), 4):
            if i != j:
                # peso ≥ distância euclidiana ⇒ h = distância euclidiana é admissível e consistente
                g[i][j] = math.dist(pos[i], pos[j]) * rnd.uniform(1.0, 2.0)
    h = lambda n: math.dist(pos[n], pos[39])
    esperado = dijkstra(g, 0, 39)
    r = a_estrela(0, 39, grafo_para_vizinhos(g), h)
    if esperado is None:
        assert r is None
    else:
        assert math.isclose(r.custo, esperado)
        assert r.nos[0] == 0 and r.nos[-1] == 39
