"""Reserva mínima para percursos **a pé** quando não há API de rotas.

É uma *estimativa* (linha reta × 1,3 a 4,5 km/h) e é sempre marcada como tal
(``QualidadeDados.ESTIMATIVA``). Os valores reais vêm do OSRM
(``fontes.osm_routes``); isto só entra se o servidor OSRM falhar.
"""

from __future__ import annotations

from datetime import timedelta

from ..geo import distancia_m, estimar_a_pe
from ..modelos import Modo, ModoPasso, Passo, Percurso, PedidoRota, QualidadeDados
from .base import ProvedorRotas


class EstimativaAPe(ProvedorRotas):
    nome = "estimativa_linha_reta"
    modos_suportados = frozenset({Modo.A_PE})

    def calcular(self, pedido: PedidoRota, modo: Modo) -> list[Percurso]:
        if modo != Modo.A_PE:
            return []
        dist, dur = estimar_a_pe(distancia_m(pedido.origem.coordenada, pedido.destino.coordenada))
        partida = pedido.instante_partida if not pedido.chegada_ate else pedido.chegada_ate - timedelta(seconds=dur)
        passo = Passo(
            ModoPasso.A_PE, dur, dist, f"A pé até {pedido.destino.nome}",
            coord_origem=pedido.origem.coordenada, coord_destino=pedido.destino.coordenada, estimativa=True,
        )
        return [Percurso(
            id="estimativa:a_pe:0", fonte=self.nome, modo=Modo.A_PE,
            origem=pedido.origem, destino=pedido.destino, passos=[passo],
            duracao_s=dur, distancia_m=dist, hora_partida=partida,
            hora_chegada=partida + timedelta(seconds=dur), qualidade=QualidadeDados.ESTIMATIVA,
            notas=["Estimativa em linha reta (×1,3) a 4,5 km/h; não segue o traçado real das ruas."],
        )]
