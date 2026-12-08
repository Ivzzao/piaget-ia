"""Modo demonstração da interface: percursos **fictícios**, sem rede e sem Ollama.

Serve para experimentar e testar a interface. Os valores NÃO são reais (a página mostra um
aviso permanente). O chat usa o ``AssistenteSemIA`` (determinístico).
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from .assistente import AssistenteSemIA
from .config import Configuracao
from .erros import ErroLocalizacao
from .modelos import (
    Alerta, Cenario, ChegadaTempoReal, Coordenada, Local, Modo, ModoPasso, Passo, Percurso, PedidoRota,
    QualidadeDados, ResultadoRotas, agora,
)

MODOS_PADRAO = (Modo.TRANSPORTE_PUBLICO, Modo.CARRO, Modo.A_PE)
HOSTS_LOCAIS = frozenset({"localhost", "127.0.0.1", "[::1]"})
AVISO_DEMO = "MODO DEMONSTRAÇÃO: percursos fictícios, não use para viajar."


def codificar_polilinha(pontos: list[tuple[float, float]]) -> str:
    """«Encoded polyline» de precisão 5 (formato Google/OSRM)."""
    saida: list[str] = []
    ant_lat = ant_lon = 0
    for lat, lon in pontos:
        for atual, anterior in ((round(lat * 1e5), ant_lat), (round(lon * 1e5), ant_lon)):
            valor = atual - anterior
            valor = ~(valor << 1) if valor < 0 else valor << 1
            while valor >= 0x20:
                saida.append(chr((0x20 | (valor & 0x1F)) + 63))
                valor >>= 5
            saida.append(chr(valor + 63))
        ant_lat, ant_lon = round(lat * 1e5), round(lon * 1e5)
    return "".join(saida)


def _linha(a: Coordenada, b: Coordenada, n: int = 12) -> list[tuple[float, float]]:
    """Trajeto fictício com uma curva suave entre ``a`` e ``b``."""
    pts = []
    for i in range(n + 1):
        t = i / n
        desvio = 0.004 * (t * (1 - t)) * 4
        pts.append((a.lat + (b.lat - a.lat) * t + desvio, a.lon + (b.lon - a.lon) * t - desvio))
    return pts


class LocalizadorDemo:
    """Substitui ``LocalizadorUtilizador``: tudo em memória, sem Nominatim."""

    _CONHECIDOS = {
        "sete rios": Coordenada(38.7412, -9.1663),
        "cacilhas": Coordenada(38.6870, -9.1480),
        "seixal": Coordenada(38.6400, -9.1030),
        "costa da caparica": Coordenada(38.6440, -9.2370),
    }

    def __init__(self, cfg: Configuracao) -> None:
        self._cfg = cfg
        self._casa: Local | None = None

    def de_gps(self, lat: float, lon: float, resolver_nome: bool = True) -> Local:
        return Local("A minha localização", Coordenada(float(lat), float(lon)))

    def de_texto(self, texto: str) -> Local:
        chave = texto.strip().lower()
        for nome, coord in self._CONHECIDOS.items():
            if nome in chave:
                return Local(nome.title(), coord, f"{nome.title()} (demonstração)")
        return Local(texto.strip().title()[:60], Coordenada(38.7069, -9.1360), f"{texto.strip()} (demonstração)")

    def definir_casa(self, morada: str) -> Local:
        self._casa = self.de_texto(morada)
        return self._casa

    def casa(self) -> Local:
        if self._casa is None:
            raise ErroLocalizacao("Ainda não guardou a morada de casa. Defina-a primeiro.")
        return self._casa

    def piaget(self) -> Local:
        return self._cfg.piaget


class ServicoDemo:
    """Imita ``ServicoRotas`` (mesmos métodos públicos) com resultados fictícios."""

    def __init__(self, config: Configuracao | None = None) -> None:
        self.config = config or Configuracao()
        self.localizador = LocalizadorDemo(self.config)

    # ---- os três cenários --------------------------------------------------- #
    def ir_para_piaget(self, origem: Any, *, modos=(), **_kw: Any) -> ResultadoRotas:
        return self._calcular(PedidoRota(self._local(origem), self.config.piaget,
                                         tuple(modos) or MODOS_PADRAO, cenario=Cenario.IR_PARA_PIAGET))

    def regressar_a_casa(self, *, origem: Any = None, modos=(), **_kw: Any) -> ResultadoRotas:
        casa = self.localizador.casa()
        return self._calcular(PedidoRota(self._local(origem) if origem is not None else self.config.piaget, casa,
                                         tuple(modos) or MODOS_PADRAO, cenario=Cenario.REGRESSAR_CASA))

    def outro_percurso(self, origem: Any, destino: Any, *, modos=(), **_kw: Any) -> ResultadoRotas:
        return self._calcular(PedidoRota(self._local(origem), self._local(destino),
                                         tuple(modos) or MODOS_PADRAO, cenario=Cenario.OUTRO_PERCURSO))

    def atualizar_posicao(self, resultado: ResultadoRotas, nova_origem: Any) -> ResultadoRotas:
        p = resultado.pedido
        return self._calcular(PedidoRota(self._local(nova_origem), p.destino, p.modos, cenario=p.cenario))

    # ---- fabrico dos percursos --------------------------------------------- #
    def _local(self, valor: Any) -> Local:
        if isinstance(valor, Local):
            return valor
        if isinstance(valor, tuple):
            return Local("Local selecionado", Coordenada(*valor))
        return self.localizador.de_texto(str(valor))

    def _calcular(self, pedido: PedidoRota) -> ResultadoRotas:
        inicio = agora().replace(second=0, microsecond=0) + timedelta(minutes=3)
        o, d = pedido.origem, pedido.destino
        meio = Coordenada((o.coordenada.lat + d.coordenada.lat) / 2, (o.coordenada.lon + d.coordenada.lon) / 2)
        percursos: list[Percurso] = []

        if Modo.TRANSPORTE_PUBLICO in pedido.modos:
            t1, t2, t3 = inicio, inicio + timedelta(minutes=6), inicio + timedelta(minutes=41)
            fim = inicio + timedelta(minutes=52)
            percursos.append(Percurso(
                id="demo-tp", fonte="demo", modo=Modo.TRANSPORTE_PUBLICO, origem=o, destino=d,
                passos=[
                    Passo(ModoPasso.A_PE, 360, 450, "Caminhe até à paragem", coord_origem=o.coordenada,
                          coord_destino=meio, hora_partida=t1, hora_chegada=t2, estimativa=True),
                    Passo(ModoPasso.AUTOCARRO, 2100, 14000, linha="3022", operador="Carris Metropolitana",
                          destino_linha="Almada", paragem_origem="Paragem A", paragem_destino="Paragem B",
                          coord_origem=meio, coord_destino=d.coordenada, hora_partida=t2, hora_chegada=t3,
                          n_paragens=18, tempo_real=ChegadaTempoReal("demo", "3022", "Almada", t2, t2 + timedelta(minutes=2))),
                    Passo(ModoPasso.A_PE, 660, 800, "Caminhe até ao destino", coord_origem=d.coordenada,
                          coord_destino=d.coordenada, hora_partida=t3, hora_chegada=fim, estimativa=True),
                ],
                duracao_s=3120, distancia_m=15250, hora_partida=t1, hora_chegada=fim,
                qualidade=QualidadeDados.TEMPO_REAL_TP,
                alertas=[Alerta("demo-1", "Obras na Av. Principal", "Possíveis atrasos de 5 min.", "demo", ["3022"])],
                notas=["Dados fictícios de demonstração."],
            ))
        if Modo.CARRO in pedido.modos:
            pts = _linha(o.coordenada, d.coordenada)
            percursos.append(Percurso(
                id="demo-carro", fonte="demo", modo=Modo.CARRO, origem=o, destino=d,
                passos=[Passo(ModoPasso.CARRO, 1500, 14200, "Siga pela via principal", coord_origem=o.coordenada,
                              coord_destino=d.coordenada, polilinha=codificar_polilinha(pts))],
                duracao_s=1500, distancia_m=14200, hora_partida=inicio, hora_chegada=inicio + timedelta(minutes=25),
                qualidade=QualidadeDados.CALCULADO, polilinha=codificar_polilinha(pts),
                notas=["Sem trânsito nem portagens."],
            ))
        if Modo.A_PE in pedido.modos:
            pts = _linha(o.coordenada, d.coordenada, 6)
            percursos.append(Percurso(
                id="demo-pe", fonte="demo", modo=Modo.A_PE, origem=o, destino=d,
                passos=[Passo(ModoPasso.A_PE, 10800, 13500, "Siga a pé", coord_origem=o.coordenada,
                              coord_destino=d.coordenada, polilinha=codificar_polilinha(pts))],
                duracao_s=10800, distancia_m=13500, hora_partida=inicio, hora_chegada=inicio + timedelta(hours=3),
                qualidade=QualidadeDados.ESTIMATIVA, polilinha=codificar_polilinha(pts),
            ))
        percursos.sort(key=lambda p: p.duracao_s)
        return ResultadoRotas(pedido, percursos, [AVISO_DEMO])


def criar_app_demo(hosts_permitidos=HOSTS_LOCAIS):
    """App Flask com o ``ServicoDemo`` e o assistente sem IA (nunca contacta a rede)."""
    from .web import criar_app

    servico = ServicoDemo()
    return criar_app(servico=servico, config=servico.config,
                     assistente_factory=lambda _sessao: AssistenteSemIA(),
                     hosts_permitidos=hosts_permitidos, demo=True)
