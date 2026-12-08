"""Algoritmo A* genérico e reutilizável.

Porque é que o A* **continua a fazer sentido** mesmo com APIs de rotas
-------------------------------------------------------------------------
* Para carro, a pé e bicicleta o cálculo é feito pelo OSRM (OpenStreetMap); o A*
  não é necessário para esses resultados.
* O A* é o **motor de transportes públicos** (``fontes.planeador_gtfs``): como não há
  serviço gratuito de rotas de TP para Portugal, constrói-se o grafo *dinamicamente* a partir de feeds GTFS reais
  (Carris Metropolitana, Fertagus, Metro Transportes do Sul…) – sem tabelas
  escritas à mão.

Diferenças em relação à versão original
----------------------------------------
* Não depende de coordenadas/grafo globais: recebe funções ``vizinhos`` e
  ``heuristica``.
* Suporta custos que dependem do instante (horários): ``g`` é o custo
  acumulado (p. ex. segundos desde uma hora de referência) e ``vizinhos(no, g)``
  devolve o novo ``g`` de cada vizinho.
* Reconstrói o caminho com um dicionário ``anterior`` (o original copiava a
  lista inteira em cada expansão – O(n²)).
* Devolve ``None`` quando não há caminho (o original rebentava ao imprimir).
* Deteta arestas com custo negativo (que invalidariam o algoritmo).
* Aceita heurísticas admissíveis mas inconsistentes (reabre nós se encontrar
  melhor ``g``), por isso o resultado continua ótimo.

Condição de otimalidade: ``heuristica(no)`` nunca pode **sobrestimar** o custo
restante real (admissível). Para tempos de viagem, ``distância_em_linha_reta /
velocidade_máxima_possível`` cumpre isso.
"""

from __future__ import annotations

import heapq
import itertools
from dataclasses import dataclass, field
from typing import Any, Callable, Hashable, Iterable, TypeVar

N = TypeVar("N", bound=Hashable)

#: Devolve (vizinho, g_do_vizinho, info_da_aresta) para cada aresta que sai de ``no``.
FuncVizinhos = Callable[[Any, float], Iterable[tuple[Any, float, Any]]]
FuncHeuristica = Callable[[Any], float]


@dataclass
class ResultadoBusca:
    nos: list[Any]                       # início … objetivo
    arestas: list[Any]                   # ``info`` de cada aresta (len = len(nos) - 1)
    custo: float                         # g final
    expandidos: int = 0
    extra: dict[str, Any] = field(default_factory=dict)


def a_estrela(
    inicio: Hashable,
    objetivo: Hashable,
    vizinhos: FuncVizinhos,
    heuristica: FuncHeuristica,
    g_inicial: float = 0.0,
    limite_expansoes: int | None = None,
) -> ResultadoBusca | None:
    """Procura o caminho de menor custo de ``inicio`` até ``objetivo``.

    Devolve ``None`` se o objetivo for inalcançável (ou se ``limite_expansoes``
    for excedido) – nunca levanta exceção por «sem caminho».
    """
    contador = itertools.count()  # desempate estável; evita comparar nós entre si
    aberta: list[tuple[float, int, float, Hashable]] = [
        (g_inicial + heuristica(inicio), next(contador), g_inicial, inicio)
    ]
    melhor_g: dict[Hashable, float] = {inicio: g_inicial}
    anterior: dict[Hashable, tuple[Hashable, Any]] = {}
    expandidos = 0

    while aberta:
        _f, _, g, no = heapq.heappop(aberta)
        if g > melhor_g.get(no, float("inf")):
            continue  # entrada obsoleta na fila

        if no == objetivo:
            nos = [no]
            arestas: list[Any] = []
            while no in anterior:
                pai, info = anterior[no]
                nos.append(pai)
                arestas.append(info)
                no = pai
            nos.reverse()
            arestas.reverse()
            return ResultadoBusca(nos, arestas, g, expandidos)

        expandidos += 1
        if limite_expansoes is not None and expandidos > limite_expansoes:
            return None

        for viz, g_viz, info in vizinhos(no, g):
            if g_viz < g - 1e-9:
                raise ValueError(f"Aresta com custo negativo entre {no!r} e {viz!r}")
            if g_viz < melhor_g.get(viz, float("inf")):
                melhor_g[viz] = g_viz
                anterior[viz] = (no, info)
                heapq.heappush(aberta, (g_viz + heuristica(viz), next(contador), g_viz, viz))

    return None
