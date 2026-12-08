"""Rotas a pé, de bicicleta e de carro com OpenStreetMap + OSRM (grátis, sem chave).

Fonte por omissão: servidores públicos da FOSSGIS (``routing.openstreetmap.de``), um motor
OSRM por perfil (``routed-car``, ``routed-bike``, ``routed-foot``). Condições que o site
indica: User-Agent identificativo, **no máximo 1 pedido por segundo**, sem uso intensivo, dados
atualizados de ~2 em 2 dias e atribuição «© OpenStreetMap contributors».
Este módulo cumpre isso com User-Agent próprio, intervalo mínimo entre pedidos e cache curta.

O que esta fonte dá, e o que NÃO dá
------------------------------------
* Dá: traçado real pelas ruas, distância, duração e instruções passo a passo; várias alternativas.
* **Não dá trânsito**: a duração do carro é a de circulação livre (``QualidadeDados.CALCULADO``)
  e tende a ser otimista em hora de ponta. Não há fonte gratuita fiável de trânsito em direto.
* Não dá portagens (Ponte 25 de Abril, Vasco da Gama) nem preços.
* Servidor público = sem garantias; pode ficar indisponível. Para uso intensivo, instale o
  OSRM localmente (ver ``docs/INSTALACAO.md``) e aponte ``OSRM_URL_*`` para ele.

Formato da resposta (OSRM *Route service*, v1): ``routes[].{distance, duration, geometry,
legs[].steps[].{distance, duration, name, maneuver.{type, modifier, location[lon, lat]}}}``.
A geometria vem em *polyline* de precisão 5 (o mesmo formato da ``polilinha`` do projeto).
"""

from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta
from typing import Any, Callable

import requests

from ..erros import ErroFonteExterna
from ..http import pedir_json
from ..modelos import Coordenada, Modo, ModoPasso, Passo, Percurso, PedidoRota, QualidadeDados, agora
from .base import ProvedorRotas

FONTE = "OpenStreetMap/OSRM"
URL_PADRAO = {
    Modo.CARRO: "https://routing.openstreetmap.de/routed-car",
    Modo.BICICLETA: "https://routing.openstreetmap.de/routed-bike",
    Modo.A_PE: "https://routing.openstreetmap.de/routed-foot",
}
_MODO_PASSO = {Modo.CARRO: ModoPasso.CARRO, Modo.BICICLETA: ModoPasso.BICICLETA, Modo.A_PE: ModoPasso.A_PE}
_VERBO = {Modo.CARRO: "Conduza", Modo.BICICLETA: "Pedale", Modo.A_PE: "Siga"}

_DIRECAO = {
    "left": "à esquerda", "right": "à direita", "slight left": "ligeiramente à esquerda",
    "slight right": "ligeiramente à direita", "sharp left": "fortemente à esquerda",
    "sharp right": "fortemente à direita", "straight": "em frente", "uturn": "inversão de marcha",
}


def instrucao_pt(passo: dict[str, Any], modo: Modo, destino: str) -> str:
    """Instrução em português a partir da manobra OSRM (sem inventar nada além do tipo/direção/rua)."""
    m = passo.get("maneuver") or {}
    tipo, modif = m.get("type", ""), m.get("modifier", "")
    rua = (passo.get("name") or "").strip()
    na_rua = f" na {rua}" if rua else ""
    por = f" pela {rua}" if rua else ""
    direcao = _DIRECAO.get(modif, "")
    if tipo == "depart":
        return f"{_VERBO[modo]}{por}" if rua else f"Inicie o percurso ({_VERBO[modo].lower()})"
    if tipo == "arrive":
        return f"Chegou a {destino}"
    if tipo in ("turn", "end of road", "fork", "on ramp", "off ramp", "ramp"):
        return f"Vire {direcao}{na_rua}" if direcao and modif != "straight" else f"Continue em frente{por}"
    if tipo in ("roundabout", "rotary", "roundabout turn", "exit roundabout", "exit rotary"):
        return f"Na rotunda, siga{por}" if rua else "Na rotunda, siga pela saída indicada"
    if tipo in ("new name", "continue", "merge"):
        return f"Continue{por}" if rua else "Continue em frente"
    if tipo == "uturn" or modif == "uturn":
        return "Faça inversão de marcha"
    return f"{_VERBO[modo]}{por}"


class RotasOSM(ProvedorRotas):
    """``ProvedorRotas`` para ``Modo.A_PE``, ``Modo.BICICLETA`` e ``Modo.CARRO`` via OSRM."""

    nome = "osm_osrm"
    modos_suportados = frozenset(URL_PADRAO)

    def __init__(
        self,
        urls: dict[Modo, str] | None = None,
        *,
        user_agent: str = "PiagetAI-ProjetoAcademico/0.1",
        sessao: requests.Session | None = None,
        timeout: float = 10.0,
        intervalo_min_s: float = 1.1,
        validade_cache_s: float = 300.0,
        relogio: Callable[[], datetime] = agora,
        dormir: Callable[[float], None] = time.sleep,
        monotono: Callable[[], float] = time.monotonic,
    ):
        self._urls = {**URL_PADRAO, **(urls or {})}
        self._sessao = sessao or requests.Session()
        self._sessao.headers.update({"User-Agent": user_agent})
        self._timeout = timeout
        self._intervalo = intervalo_min_s
        self._validade = validade_cache_s
        self._relogio, self._dormir, self._monotono = relogio, dormir, monotono
        self._ultimo_pedido = float("-inf")
        self._cache: dict[tuple, tuple[float, Any]] = {}
        self._trinco = threading.Lock()

    # ------------------------------------------------------------------ #
    def _url(self, modo: Modo, a: Coordenada, b: Coordenada, alternativas: bool) -> str:
        # OSRM usa «lon,lat». O segmento «driving» é fixo: quem escolhe o perfil é a base (routed-foot…).
        return (f"{self._urls[modo].rstrip('/')}/route/v1/driving/{a.lon:.6f},{a.lat:.6f};{b.lon:.6f},{b.lat:.6f}"
                f"?overview=full&geometries=polyline&steps=true&alternatives={'true' if alternativas else 'false'}")

    def _obter(self, url: str) -> Any:
        with self._trinco:   # respeita o limite de ~1 pedido/segundo dos servidores públicos
            guardado = self._cache.get((url,))
            if guardado and self._monotono() - guardado[0] < self._validade:
                return guardado[1]
            espera = self._intervalo - (self._monotono() - self._ultimo_pedido)
            if espera > 0:
                self._dormir(espera)
            self._ultimo_pedido = self._monotono()
            dados = pedir_json(self._sessao, "GET", url, fonte=FONTE, timeout=self._timeout)
            self._cache[(url,)] = (self._monotono(), dados)
            return dados

    def calcular(self, pedido: PedidoRota, modo: Modo) -> list[Percurso]:
        if modo not in self.modos_suportados:
            return []
        url = self._url(modo, pedido.origem.coordenada, pedido.destino.coordenada, pedido.max_alternativas > 1)
        dados = self._obter(url)
        if not isinstance(dados, dict):
            raise ErroFonteExterna(FONTE, "resposta inesperada")
        codigo = dados.get("code")
        if codigo == "NoRoute":
            return []                       # responde, mas não há percurso (ex.: ilha, fora da área)
        if codigo != "Ok":
            raise ErroFonteExterna(FONTE, f"resposta com código {codigo!r}: {str(dados.get('message', ''))[:120]}")
        instante = self._relogio()
        return [self._converter(r, i, pedido, modo, instante)
                for i, r in enumerate((dados.get("routes") or [])[: max(1, pedido.max_alternativas)])]

    # ------------------------------------------------------------------ #
    def _converter(self, rota: dict[str, Any], indice: int, pedido: PedidoRota, modo: Modo, instante: datetime) -> Percurso:
        passos = [self._passo(s, modo, pedido.destino.nome) for leg in rota.get("legs", []) for s in leg.get("steps", [])]
        passos = [p for p in passos if p is not None]
        # liga o fim de cada passo ao início do seguinte (OSRM só dá o ponto da manobra)
        for atual, seguinte in zip(passos, passos[1:]):
            atual.coord_destino = seguinte.coord_origem
        if passos and passos[-1].coord_destino is None:
            passos[-1].coord_destino = pedido.destino.coordenada
        duracao = float(rota.get("duration", sum(p.duracao_s for p in passos)))
        if pedido.chegada_ate:
            partida = pedido.chegada_ate - timedelta(seconds=duracao)
        else:
            partida = pedido.partida or instante
        notas = ["Rota calculada sobre OpenStreetMap (© OpenStreetMap contributors)."]
        if modo == Modo.CARRO:
            notas.append("Duração sem trânsito em direto (circulação livre) e sem portagens; em hora de ponta pode ser maior.")
        if pedido.partida and pedido.partida > instante:
            notas.append("A duração não depende da hora de partida (não há dados de trânsito previsto).")
        return Percurso(
            id=f"osm:{modo.value}:{indice}", fonte=self.nome, modo=modo,
            origem=pedido.origem, destino=pedido.destino, passos=passos, duracao_s=duracao,
            distancia_m=float(rota["distance"]) if "distance" in rota else None,
            hora_partida=partida, hora_chegada=partida + timedelta(seconds=duracao),
            qualidade=QualidadeDados.CALCULADO, notas=notas, polilinha=rota.get("geometry"),
        )

    @staticmethod
    def _passo(s: dict[str, Any], modo: Modo, destino: str) -> Passo | None:
        loc = (s.get("maneuver") or {}).get("location")
        try:
            coord = Coordenada(loc[1], loc[0]) if loc else None
        except (TypeError, ValueError, IndexError):
            coord = None
        if (s.get("maneuver") or {}).get("type") == "arrive" and not s.get("distance"):
            return None   # passo final sem distância: só marca a chegada
        return Passo(
            modo=_MODO_PASSO[modo], duracao_s=float(s.get("duration", 0.0)),
            distancia_m=float(s["distance"]) if "distance" in s else None,
            instrucao=instrucao_pt(s, modo, destino), coord_origem=coord,
        )
