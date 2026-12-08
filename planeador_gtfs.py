"""Planeador de transportes públicos próprio: A* dependente do tempo sobre GTFS.

É o papel que o A* mantém no projeto: um motor **de reserva e comparação**,
alimentado por dados reais (GTFS) e não por tabelas escritas à mão.

Modelo
------
* Nós: ``"ORIGEM"``, cada paragem (id GTFS) e ``"DESTINO"``.
* ``g`` = segundos desde a meia-noite local do dia do pedido (chegada mais cedo).
* Arestas:
  - a pé ORIGEM→paragem, paragem→paragem (transbordo) e paragem→DESTINO
    (distância em linha reta × 1,3 ÷ 1,25 m/s: **estimativa**, marcada como tal);
  - viagem: da paragem onde se embarca à seguinte de qualquer paragem posterior
    da mesma viagem, usando a primeira viagem de cada padrão que parte depois de
    ``g + tempo_min_embarque``.
* Heurística: distância_em_linha_reta / ``vmax`` (36 m/s ≈ 130 km/h). É
  admissível desde que nenhum troço do feed ultrapasse ``vmax``.

Limitações assumidas (documentadas, não escondidas)
---------------------------------------------------
* Só usa horários **planeados**; não incorpora atrasos (ver ``carris_metropolitana``
  para sobrepor previsões em tempo real aos passos de autocarro).
* Assume que viagens do mesmo padrão não se ultrapassam (FIFO).
* Não calcula preços (GTFS aqui carregado não tem tarifas).
* Não suporta «chegar até» (apenas partida). Viagens que começaram antes da
  meia-noite do dia anterior não são consideradas.
* Cobertura limitada à área e feeds carregados.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Callable

from ..algoritmo import a_estrela
from ..erros import ErroFonteExterna, ErroSemPercurso
from ..geo import distancia_m, estimar_a_pe
from ..modelos import (
    FUSO_LISBOA,
    Coordenada,
    Modo,
    ModoPasso,
    Passo,
    Percurso,
    PedidoRota,
    QualidadeDados,
)
from .base import ProvedorRotas
from .gtfs import FeedGTFS, modo_passo_gtfs

_ORIGEM = "ORIGEM"
_DESTINO = "DESTINO"


class PlaneadorGTFS(ProvedorRotas):
    nome = "planeador_gtfs"
    modos_suportados = frozenset({Modo.TRANSPORTE_PUBLICO})

    def __init__(
        self,
        feed: FeedGTFS | None = None,
        carregador: Callable[[date], FeedGTFS] | None = None,
        raio_acesso_m: float = 1_200.0,
        raio_transbordo_m: float = 300.0,
        tempo_min_embarque_s: int = 60,
        vmax_m_s: float = 36.0,
        limite_expansoes: int = 300_000,
    ):
        if feed is None and carregador is None:
            raise ValueError("Indique 'feed' ou 'carregador'")
        self._feeds: dict[date, FeedGTFS] = {feed.data: feed} if feed else {}
        self._carregador = carregador
        self.raio_acesso_m = raio_acesso_m
        self.raio_transbordo_m = raio_transbordo_m
        self.tempo_min_embarque_s = tempo_min_embarque_s
        self.vmax = vmax_m_s
        self.limite_expansoes = limite_expansoes

    # ------------------------------------------------------------------ #
    def _feed(self, dia: date) -> FeedGTFS:
        if dia not in self._feeds:
            if self._carregador is None:
                datas = ", ".join(str(d) for d in self._feeds)
                raise ErroFonteExterna("GTFS", f"o feed carregado é para {datas}, não para {dia}")
            self._feeds[dia] = self._carregador(dia)
        return self._feeds[dia]

    def calcular(self, pedido: PedidoRota, modo: Modo) -> list[Percurso]:
        if modo != Modo.TRANSPORTE_PUBLICO:
            return []
        if pedido.chegada_ate is not None:
            raise ErroSemPercurso("O planeador GTFS ainda não suporta «chegar até»; indique a hora de partida.")

        partida = pedido.instante_partida.astimezone(FUSO_LISBOA)
        dia = partida.date()
        feed = self._feed(dia)
        meia_noite = datetime.combine(dia, time(0), tzinfo=FUSO_LISBOA)
        g0 = (partida - meia_noite).total_seconds()

        percursos: list[Percurso] = []
        proibidas: set[str] = set()
        vistos: set[tuple] = set()
        for _ in range(max(1, pedido.max_alternativas)):
            resultado = self._procurar(feed, pedido, g0, proibidas)
            if resultado is None:
                break
            arestas = resultado.arestas
            viagens = [a for a in arestas if a[0] == "viagem"]
            assinatura = tuple((a[1], a[2]) for a in viagens)  # (padrão, viagem)
            if not viagens:
                break  # só a pé: não é uma alternativa de TP
            if assinatura not in vistos:
                vistos.add(assinatura)
                percursos.append(self._construir(feed, pedido, arestas, resultado.custo, meia_noite, partida, len(percursos)))
            # próxima alternativa: proibir a rota do primeiro veículo desta solução
            proibidas.add(feed.padroes[viagens[0][1]].rota_id)
        return percursos

    # ------------------------------------------------------------------ #
    def _procurar(self, feed: FeedGTFS, pedido: PedidoRota, g0: float, proibidas: set[str]):
        orig, dest = pedido.origem.coordenada, pedido.destino.coordenada
        acessos_origem = dict(feed.paragens_proximas(orig, self.raio_acesso_m))
        acessos_destino = dict(feed.paragens_proximas(dest, self.raio_acesso_m))
        if not acessos_origem or not acessos_destino:
            return None  # sem paragens perto da origem ou do destino
        cache_transbordo: dict[str, list[tuple[str, float]]] = {}

        def coord_de(no: str) -> Coordenada:
            return orig if no == _ORIGEM else dest if no == _DESTINO else feed.paragens[no].coord

        def heuristica(no: str) -> float:
            return 0.0 if no == _DESTINO else distancia_m(coord_de(no), dest) / self.vmax

        def vizinhos(no: str, g: float):
            if no == _ORIGEM:
                for sid, d in acessos_origem.items():
                    dist, dur = estimar_a_pe(d)
                    yield sid, g + dur, ("pe", _ORIGEM, sid, dist, dur)
                return
            # a pé para o destino
            if no in acessos_destino:
                dist, dur = estimar_a_pe(acessos_destino[no])
                yield _DESTINO, g + dur, ("pe", no, _DESTINO, dist, dur)
            # transbordos a pé
            if no not in cache_transbordo:
                cache_transbordo[no] = [
                    (s, d) for s, d in feed.paragens_proximas(feed.paragens[no].coord, self.raio_transbordo_m) if s != no
                ]
            for s, d in cache_transbordo[no]:
                dist, dur = estimar_a_pe(d)
                yield s, g + dur, ("pe", no, s, dist, dur)
            # viagens
            for i_padrao, pos in feed.posicoes.get(no, ()):
                padrao = feed.padroes[i_padrao]
                if pos == len(padrao.paragens) - 1 or padrao.rota_id in proibidas:
                    continue  # última paragem: não se embarca
                prox = feed.proxima_partida(i_padrao, pos, g + self.tempo_min_embarque_s)
                if prox is None:
                    continue
                v, _dep = prox
                tempos = padrao.tempos[v]
                for k in range(pos + 1, len(padrao.paragens)):
                    yield padrao.paragens[k], float(tempos[k][0]), ("viagem", i_padrao, v, pos, k)

        return a_estrela(_ORIGEM, _DESTINO, vizinhos, heuristica, g_inicial=g0, limite_expansoes=self.limite_expansoes)

    # ------------------------------------------------------------------ #
    def _construir(
        self, feed: FeedGTFS, pedido: PedidoRota, arestas: list[tuple], g_final: float,
        meia_noite: datetime, partida: datetime, indice: int,
    ) -> Percurso:
        def instante(seg: float) -> datetime:
            return meia_noite + timedelta(seconds=seg)

        passos: list[Passo] = []
        relogio = (partida - meia_noite).total_seconds()  # onde estamos no tempo ao percorrer as arestas

        def nome_no(no: str) -> str:
            return pedido.origem.nome if no == _ORIGEM else pedido.destino.nome if no == _DESTINO else feed.paragens[no].nome

        def coord_no(no: str) -> Coordenada:
            return (pedido.origem.coordenada if no == _ORIGEM else pedido.destino.coordenada if no == _DESTINO
                    else feed.paragens[no].coord)

        for a in arestas:
            if a[0] == "pe":
                _, de, para, dist, dur = a
                relogio += dur  # (a espera, se existir, é absorvida na próxima viagem)
                novo = Passo(
                    ModoPasso.A_PE, dur, dist, f"A pé até {nome_no(para)}",
                    paragem_origem=nome_no(de), paragem_destino=nome_no(para),
                    paragem_origem_id=None if de == _ORIGEM else de,
                    coord_origem=coord_no(de), coord_destino=coord_no(para), estimativa=True,
                )
                if passos and passos[-1].modo == ModoPasso.A_PE:  # fundir caminhadas seguidas
                    ant = passos[-1]
                    ant.duracao_s += dur
                    ant.distancia_m = (ant.distancia_m or 0) + dist
                    ant.paragem_destino = novo.paragem_destino
                    ant.coord_destino = novo.coord_destino
                    ant.instrucao = novo.instrucao
                else:
                    passos.append(novo)
            else:
                _, i_padrao, v, pos, k = a
                padrao = feed.padroes[i_padrao]
                rota = feed.rotas.get(padrao.rota_id)
                t = padrao.tempos[v]
                dep, arr = t[pos][1], t[k][0]
                relogio = float(arr)
                passos.append(Passo(
                    modo=modo_passo_gtfs(rota.tipo) if rota else ModoPasso.OUTRO_TP,
                    duracao_s=arr - dep,
                    instrucao=None,
                    linha=rota.curto if rota else None,
                    operador=rota.agencia if rota else None,
                    destino_linha=padrao.headsign,
                    paragem_origem=feed.paragens[padrao.paragens[pos]].nome,
                    paragem_destino=feed.paragens[padrao.paragens[k]].nome,
                    paragem_origem_id=padrao.paragens[pos],
                    coord_origem=feed.paragens[padrao.paragens[pos]].coord,
                    coord_destino=feed.paragens[padrao.paragens[k]].coord,
                    hora_partida=instante(dep), hora_chegada=instante(arr),
                    n_paragens=k - pos,
                ))

        chegada = instante(g_final)
        return Percurso(
            id=f"gtfs:tp:{indice}",
            fonte=self.nome,
            modo=Modo.TRANSPORTE_PUBLICO,
            origem=pedido.origem,
            destino=pedido.destino,
            passos=passos,
            duracao_s=g_final - (partida - meia_noite).total_seconds(),
            distancia_m=None,
            hora_partida=partida,
            hora_chegada=chegada,
            qualidade=QualidadeDados.PLANEADO,
            notas=[
                "Horários planeados (GTFS); sem atrasos em direto.",
                "Troços a pé estimados em linha reta ×1,3 a 4,5 km/h.",
                "Preço não disponível nesta fonte.",
            ],
        )
