"""Localização: GPS do utilizador, morada de casa e geocodificação.

Como o GPS chega ao Python
--------------------------
Um programa Python no servidor **não consegue ler o GPS** do telemóvel/PC do
utilizador. Quem o lê é a interface (Fase 3), através da API de geolocalização
do navegador (``navigator.geolocation``) – que pede autorização ao utilizador –
e passa ``lat``/``lon`` para ``LocalizadorUtilizador.de_gps(lat, lon)``.
Este módulo trata de tudo o que vem depois (validação, nome do sítio, casa).

Geocodificação: Nominatim (OpenStreetMap)
-----------------------------------------
Serviço gratuito, **com política de uso**: no máximo 1 pedido/segundo,
``User-Agent`` identificativo, cache de resultados e **sem autocompletar**.
Está cumprido aqui (limitador + cache em disco). Para uma interface com
autocompletar ou muitos utilizadores, use uma instância própria de
Nominatim ou Photon (grátis, código aberto).
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

import requests

from .config import Configuracao
from .erros import ErroFonteExterna, ErroGeocodificacao, ErroLocalizacao
from .http import pedir_json
from .modelos import Coordenada, Local

_NOMINATIM = "https://nominatim.openstreetmap.org"


class GeocodificadorNominatim:
    """Morada → coordenadas (e inverso), com limitador de ritmo e cache."""

    INTERVALO_MIN_S = 1.1  # política: máx. 1 pedido/s

    def __init__(self, config: Configuracao, sessao: requests.Session | None = None):
        self._cfg = config
        self._sessao = sessao or requests.Session()
        ua = config.nominatim_user_agent
        if config.nominatim_email:
            ua += f" ({config.nominatim_email})"
        self._sessao.headers.update({"User-Agent": ua, "Accept-Language": "pt-PT,pt;q=0.9"})
        self._ultimo_pedido = 0.0
        self._trinco = threading.Lock()
        self._cache_path = config.cache_dir / "geocodificacao.json"
        self._cache: dict[str, Any] = self._ler_cache()

    # ---- cache ------------------------------------------------------------ #
    def _ler_cache(self) -> dict[str, Any]:
        try:
            return json.loads(self._cache_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _gravar_cache(self) -> None:
        try:
            self._cache_path.parent.mkdir(parents=True, exist_ok=True)
            self._cache_path.write_text(json.dumps(self._cache, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass  # a cache é opcional

    # ---- pedidos ---------------------------------------------------------- #
    def _get(self, caminho: str, params: dict[str, Any]) -> Any:
        with self._trinco:
            espera = self.INTERVALO_MIN_S - (time.monotonic() - self._ultimo_pedido)
            if espera > 0:
                time.sleep(espera)
            try:
                return pedir_json(
                    self._sessao, "GET", f"{_NOMINATIM}{caminho}",
                    fonte="Nominatim", params=params, timeout=self._cfg.timeout_s,
                )
            finally:
                self._ultimo_pedido = time.monotonic()

    def procurar(self, texto: str, limite: int = 3) -> list[Local]:
        """Devolve até ``limite`` locais para a morada/nome. Lista vazia se não encontrar."""
        texto = " ".join(texto.split())
        if not texto:
            raise ErroGeocodificacao("Indique uma morada ou nome de local.")
        chave = f"q:{texto.lower()}:{limite}"
        if chave not in self._cache:
            dados = self._get("/search", {
                "q": texto, "format": "jsonv2", "limit": limite,
                "countrycodes": "pt", "addressdetails": 0,
            })
            self._cache[chave] = dados
            self._gravar_cache()
        return [self._para_local(item) for item in self._cache[chave]]

    def procurar_um(self, texto: str) -> Local:
        """Melhor resultado ou ``ErroGeocodificacao`` se não existir."""
        locais = self.procurar(texto, limite=1)
        if not locais:
            raise ErroGeocodificacao(f"Não encontrei «{texto}» no mapa. Tente uma morada mais completa.")
        return locais[0]

    def inverso(self, coord: Coordenada) -> Local:
        """Coordenadas → nome/morada. Se falhar, devolve um local com as coordenadas."""
        chave = f"r:{coord.lat:.5f},{coord.lon:.5f}"
        if chave not in self._cache:
            try:
                self._cache[chave] = self._get("/reverse", {
                    "lat": coord.lat, "lon": coord.lon, "format": "jsonv2", "zoom": 18,
                })
            except ErroFonteExterna:
                return Local("A minha localização", coord)
            self._gravar_cache()
        dados = self._cache[chave]
        if not isinstance(dados, dict) or "display_name" not in dados:
            return Local("A minha localização", coord)
        return Local(dados["display_name"].split(",")[0], coord, dados["display_name"])

    @staticmethod
    def _para_local(item: dict[str, Any]) -> Local:
        try:
            coord = Coordenada(float(item["lat"]), float(item["lon"]))
        except (KeyError, ValueError, TypeError) as exc:
            raise ErroGeocodificacao("Resposta de geocodificação inválida.") from exc
        nome_completo = item.get("display_name", "")
        return Local(item.get("name") or nome_completo.split(",")[0], coord, nome_completo or None)


class ArmazemMoradas:
    """Guarda a morada de casa em disco (JSON). Substituível por base de dados."""

    def __init__(self, ficheiro: Path):
        self._ficheiro = Path(ficheiro)

    def _ler(self) -> dict[str, Any]:
        try:
            return json.loads(self._ficheiro.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def guardar_casa(self, local: Local) -> None:
        dados = self._ler()
        dados["casa"] = local.to_dict()
        self._ficheiro.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")

    def casa(self) -> Local | None:
        c = self._ler().get("casa")
        if not c:
            return None
        try:
            return Local(c["nome"], Coordenada(c["lat"], c["lon"]), c.get("morada"))
        except (KeyError, ValueError, TypeError):
            return None

    def apagar_casa(self) -> None:
        dados = self._ler()
        if dados.pop("casa", None) is not None:
            self._ficheiro.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")


class LocalizadorUtilizador:
    """Ponto único para obter origens/destinos a partir do que o utilizador dá."""

    def __init__(self, geocodificador: GeocodificadorNominatim, armazem: ArmazemMoradas, config: Configuracao):
        self._geo = geocodificador
        self._armazem = armazem
        self._cfg = config

    # -- GPS ----------------------------------------------------------------
    def de_gps(self, lat: float, lon: float, resolver_nome: bool = True) -> Local:
        """Converte a leitura GPS vinda da interface num ``Local``."""
        try:
            coord = Coordenada(float(lat), float(lon))
        except (TypeError, ValueError) as exc:
            raise ErroLocalizacao("Coordenadas GPS inválidas.") from exc
        return self._geo.inverso(coord) if resolver_nome else Local("A minha localização", coord)

    # -- Casa ---------------------------------------------------------------
    def definir_casa(self, morada: str) -> Local:
        local = self._geo.procurar_um(morada)
        self._armazem.guardar_casa(local)
        return local

    def casa(self) -> Local:
        local = self._armazem.casa()
        if local is None:
            raise ErroLocalizacao("Ainda não guardou a morada de casa. Defina-a primeiro.")
        return local

    # -- Piaget e livres ----------------------------------------------------
    def piaget(self) -> Local:
        return self._cfg.piaget

    def de_texto(self, texto: str) -> Local:
        return self._geo.procurar_um(texto)
