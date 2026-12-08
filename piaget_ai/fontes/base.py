"""Interface comum a todas as fontes de rotas.

Para acrescentar uma fonte nova (Navitia, OpenTripPlanner, HERE, ORS…) basta
criar uma classe com estes dois membros e registá-la em ``ServicoRotas``.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from ..modelos import Modo, Percurso, PedidoRota


class ProvedorRotas(ABC):
    #: nome curto que aparece em ``Percurso.fonte``
    nome: str = "desconhecido"
    #: modos que esta fonte sabe calcular
    modos_suportados: frozenset[Modo] = frozenset()

    def suporta(self, modo: Modo) -> bool:
        return modo in self.modos_suportados

    @abstractmethod
    def calcular(self, pedido: PedidoRota, modo: Modo) -> list[Percurso]:
        """Devolve percursos para ``modo`` (lista vazia se não houver).

        Deve levantar ``ErroFonteExterna`` em falhas de rede/API, e devolver
        lista vazia quando a fonte responde mas não há percurso.
        """
