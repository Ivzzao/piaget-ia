"""Funções geográficas puras (sem rede)."""

from __future__ import annotations

import math

from .modelos import Coordenada

RAIO_TERRA_M = 6_371_008.8  # raio médio (IUGG)

# Parâmetros usados APENAS para estimativas explícitas (marcadas como tal nos
# resultados). Quando existe uma API de rotas a pé, esta é que manda.
VELOCIDADE_A_PE_M_S = 1.25      # ≈ 4,5 km/h
FATOR_DESVIO_A_PE = 1.3         # a pé raramente se vai em linha reta


def distancia_m(a: Coordenada, b: Coordenada) -> float:
    """Distância em metros pela fórmula de haversine (em linha reta)."""
    lat1, lat2 = math.radians(a.lat), math.radians(b.lat)
    dlat = lat2 - lat1
    dlon = math.radians(b.lon - a.lon)
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * RAIO_TERRA_M * math.asin(min(1.0, math.sqrt(h)))


def distancia_km(a: Coordenada, b: Coordenada) -> float:
    return distancia_m(a, b) / 1000.0


def estimar_a_pe(dist_linha_reta_m: float) -> tuple[float, float]:
    """Estimativa de (distância_m, duração_s) a pé a partir da distância em
    linha reta. É uma *estimativa* – use uma API de rotas a pé quando possível."""
    dist = dist_linha_reta_m * FATOR_DESVIO_A_PE
    return dist, dist / VELOCIDADE_A_PE_M_S


class IndiceEspacial:
    """Grelha simples para procurar pontos próximos sem comparar com todos.

    Usada pelo planeador GTFS (milhares de paragens). Células de ~``celula_m``.
    """

    def __init__(self, celula_m: float = 400.0, lat_referencia: float = 38.7):
        self._dlat = celula_m / 111_320.0
        # Largura da célula em longitude fixa (calculada na latitude de referência),
        # para que a grelha seja a mesma para todos os pontos.
        self._dlon = self._dlat / math.cos(math.radians(lat_referencia))
        self._celulas: dict[tuple[int, int], list[tuple[str, Coordenada]]] = {}
        self._celula_m = celula_m

    def _chave(self, c: Coordenada) -> tuple[int, int]:
        return math.floor(c.lat / self._dlat), math.floor(c.lon / self._dlon)

    def adicionar(self, id_: str, coord: Coordenada) -> None:
        self._celulas.setdefault(self._chave(coord), []).append((id_, coord))

    def proximos(self, centro: Coordenada, raio_m: float) -> list[tuple[str, float]]:
        """Devolve [(id, distância_m)] ordenado por distância, dentro de ``raio_m``."""
        n = int(raio_m // self._celula_m) + 1
        ci, cj = self._chave(centro)
        resultado: list[tuple[str, float]] = []
        for i in range(ci - n, ci + n + 1):
            for j in range(cj - n, cj + n + 1):
                for id_, coord in self._celulas.get((i, j), ()):
                    d = distancia_m(centro, coord)
                    if d <= raio_m:
                        resultado.append((id_, d))
        resultado.sort(key=lambda t: t[1])
        return resultado
