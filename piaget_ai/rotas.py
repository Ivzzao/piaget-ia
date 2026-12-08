"""Serviço de rotas: orquestra as fontes e expõe os três cenários de uso.

É **a** classe que a interface (Fase 3) e a IA (Fase 2) usam::

    servico = ServicoRotas.criar()
    resultado = servico.ir_para_piaget(origem=(38.70, -9.15))     # A) ir para o Piaget
    resultado = servico.regressar_a_casa()                        # B) voltar a casa
    resultado = servico.outro_percurso("Cacilhas", "Costa da Caparica")  # C) livre

Tudo gratuito e sem chaves. Cadeia de reserva por modo (o primeiro provedor que devolver percursos ganha):
    transportes públicos: Planeador GTFS (A*) sobre o feed da Carris Metropolitana (+ tempo real da API aberta)
    carro / bicicleta:    OpenStreetMap/OSRM (sem trânsito em direto)
    a pé:                 OpenStreetMap/OSRM → estimativa em linha reta (marcada)
Falhas de uma fonte nunca derrubam o pedido: ficam em ``resultado.avisos``.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Iterable, Sequence

from .config import Configuracao
from .erros import ErroLocalizacao, ErroPiagetAI
from .fontes.base import ProvedorRotas
from .fontes.carris_metropolitana import ClienteCarrisMetropolitana, EnriquecedorTempoReal
from .fontes.estimativa import EstimativaAPe
from .fontes.gtfs import FeedGTFS, carregar_varios, obter_zip
from .fontes.osm_routes import URL_PADRAO as URL_OSRM_PADRAO, RotasOSM
from .fontes.planeador_gtfs import PlaneadorGTFS
from .geo import distancia_m
from .localizacao import ArmazemMoradas, GeocodificadorNominatim, LocalizadorUtilizador
from .modelos import (
    Cenario,
    Coordenada,
    Local,
    Modo,
    Percurso,
    PedidoRota,
    ResultadoRotas,
)

MODOS_PADRAO: tuple[Modo, ...] = (Modo.TRANSPORTE_PUBLICO, Modo.CARRO, Modo.A_PE)
DISTANCIA_MINIMA_M = 50.0  # abaixo disto origem e destino consideram-se o mesmo sítio

LocalLike = Local | Coordenada | tuple[float, float] | str


class ServicoRotas:
    def __init__(
        self,
        provedores: Sequence[ProvedorRotas],
        config: Configuracao,
        localizador: LocalizadorUtilizador | None = None,
        enriquecedor: EnriquecedorTempoReal | None = None,
    ):
        self._provedores = list(provedores)
        self.config = config
        self.localizador = localizador
        self._enriquecedor = enriquecedor

    # ------------------------------------------------------------------ #
    # Construção
    # ------------------------------------------------------------------ #
    @classmethod
    def criar(cls, config: Configuracao | None = None) -> "ServicoRotas":
        """Monta o serviço com tudo o que a configuração permitir."""
        cfg = config or Configuracao.carregar()
        provedores: list[ProvedorRotas] = []
        urls = {m: u for m, u in ((Modo.CARRO, cfg.osrm_url_carro), (Modo.BICICLETA, cfg.osrm_url_bicicleta),
                                  (Modo.A_PE, cfg.osrm_url_a_pe)) if u}
        provedores.append(RotasOSM({**URL_OSRM_PADRAO, **urls}, user_agent=cfg.nominatim_user_agent, timeout=cfg.timeout_s))
        if cfg.gtfs_fontes:
            provedores.append(PlaneadorGTFS(carregador=_carregador_gtfs(cfg)))
        provedores.append(EstimativaAPe())

        localizador = LocalizadorUtilizador(
            GeocodificadorNominatim(cfg), ArmazemMoradas(cfg.ficheiro_utilizador), cfg
        )
        enriquecedor = EnriquecedorTempoReal(ClienteCarrisMetropolitana(cfg.carris_api_base, timeout=cfg.timeout_s))
        return cls(provedores, cfg, localizador, enriquecedor)

    # ------------------------------------------------------------------ #
    # Os três modos de utilização
    # ------------------------------------------------------------------ #
    def ir_para_piaget(
        self, origem: LocalLike, *, modos: Iterable[Modo] = MODOS_PADRAO,
        partida: datetime | None = None, chegada_ate: datetime | None = None,
    ) -> ResultadoRotas:
        """A) origem (normalmente o GPS do utilizador) → Instituto Piaget."""
        return self.calcular(PedidoRota(
            self._local(origem), self.config.piaget, tuple(modos), partida, chegada_ate,
            cenario=Cenario.IR_PARA_PIAGET,
        ))

    def regressar_a_casa(
        self, *, origem: LocalLike | None = None, modos: Iterable[Modo] = MODOS_PADRAO,
        partida: datetime | None = None,
    ) -> ResultadoRotas:
        """B) Piaget (ou ``origem``) → morada de casa guardada.

        Levanta ``ErroLocalizacao`` se ainda não houver casa guardada.
        """
        if self.localizador is None:
            raise ErroLocalizacao("Sem localizador configurado.")
        casa = self.localizador.casa()
        return self.calcular(PedidoRota(
            self._local(origem) if origem is not None else self.config.piaget,
            casa, tuple(modos), partida, cenario=Cenario.REGRESSAR_CASA,
        ))

    def outro_percurso(
        self, origem: LocalLike, destino: LocalLike, *, modos: Iterable[Modo] = MODOS_PADRAO,
        partida: datetime | None = None, chegada_ate: datetime | None = None,
    ) -> ResultadoRotas:
        """C) Origem e destino à escolha (o Piaget é só o destino predefinido)."""
        return self.calcular(PedidoRota(
            self._local(origem), self._local(destino), tuple(modos), partida, chegada_ate,
            cenario=Cenario.OUTRO_PERCURSO,
        ))

    def atualizar_posicao(self, resultado: ResultadoRotas, nova_origem: LocalLike) -> ResultadoRotas:
        """Recalcula o mesmo pedido a partir da posição atual (chamar durante a viagem).

        Parte de «agora», refaz as consultas e volta a aplicar tempo real/alertas.
        """
        p = resultado.pedido
        return self.calcular(PedidoRota(
            self._local(nova_origem), p.destino, p.modos, None, None, p.max_alternativas, p.cenario,
        ))

    # ------------------------------------------------------------------ #
    # Núcleo
    # ------------------------------------------------------------------ #
    def calcular(self, pedido: PedidoRota) -> ResultadoRotas:
        avisos: list[str] = []
        percursos: list[Percurso] = []

        if distancia_m(pedido.origem.coordenada, pedido.destino.coordenada) < DISTANCIA_MINIMA_M:
            avisos.append("A origem e o destino estão praticamente no mesmo sítio.")
            return ResultadoRotas(pedido, [], avisos)

        for modo in dict.fromkeys(pedido.modos):  # sem duplicados, mantém ordem
            encontrados = self._calcular_modo(pedido, modo, avisos)
            if not encontrados:
                avisos.append(f"Sem percursos disponíveis para o modo «{modo.value}».")
            percursos.extend(encontrados)

        for p in percursos:
            self._pos_processar(p)
        percursos.sort(key=lambda p: p.duracao_s)
        return ResultadoRotas(pedido, percursos, avisos)

    def _calcular_modo(self, pedido: PedidoRota, modo: Modo, avisos: list[str]) -> list[Percurso]:
        for prov in self._provedores:
            if not prov.suporta(modo):
                continue
            try:
                encontrados = prov.calcular(pedido, modo)
            except ErroPiagetAI as exc:  # falha prevista: tenta a próxima fonte
                avisos.append(f"{prov.nome}: {exc}")
                continue
            except Exception as exc:  # bug inesperado numa fonte não pode derrubar tudo
                avisos.append(f"{prov.nome}: erro inesperado ({exc.__class__.__name__}: {exc})")
                continue
            if encontrados:
                return encontrados
        return []

    def _pos_processar(self, p: Percurso) -> None:
        if p.modo == Modo.TRANSPORTE_PUBLICO and self._enriquecedor is not None:
            try:
                self._enriquecedor.aplicar(p)
            except ErroPiagetAI as exc:
                p.notas.append(f"Tempo real indisponível: {exc}")
        if p.modo == Modo.CARRO:
            self._custo_carro(p)

    def _custo_carro(self, p: Percurso) -> None:
        c, preco = self.config.consumo_l_100km, self.config.preco_combustivel_eur_l
        if c and preco and p.distancia_m:
            p.custo_estimado_eur = round(p.distancia_m / 1000 * c / 100 * preco, 2)
            p.notas.append(
                f"Custo de combustível estimado com os seus valores ({c} L/100 km; {preco} €/L); sem portagens."
            )

    # ------------------------------------------------------------------ #
    def _local(self, valor: LocalLike) -> Local:
        if isinstance(valor, Local):
            return valor
        if isinstance(valor, Coordenada):
            return Local("Local selecionado", valor)
        if isinstance(valor, tuple):
            return Local("Local selecionado", Coordenada(*valor))
        if isinstance(valor, str):
            if self.localizador is None:
                raise ErroLocalizacao("Sem localizador configurado para resolver moradas.")
            return self.localizador.de_texto(valor)
        raise TypeError(f"Tipo de local não suportado: {type(valor).__name__}")


def _carregador_gtfs(cfg: Configuracao):
    def carregar(dia: date) -> FeedGTFS:
        fontes = [(nome, obter_zip(nome, origem, cfg.cache_dir)) for nome, origem in cfg.gtfs_fontes]
        return carregar_varios(fontes, dia, cfg.piaget.coordenada, cfg.gtfs_raio_m)

    return carregar
