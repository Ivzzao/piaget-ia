"""Carris Metropolitana – API aberta (v2): chegadas em tempo real, veículos e alertas.

* Base: ``https://api.carrismetropolitana.pt/v2`` (sem chave; licença dos dados CC-BY-4.0
  segundo o repositório GTFS oficial; o repositório da API não declara limites de pedidos –
  use cache e não faça polling agressivo).
* Endpoints usados: ``/stops``, ``/arrivals/by_stop/{id}``, ``/vehicles``, ``/alerts``.

Os nomes dos campos foram retirados do **código-fonte público da API (branch v2)**:
``arrivals`` → ``line_id, headsign, scheduled_arrival_unix, estimated_arrival_unix,
vehicle_id…``; ``vehicles`` → ``id, lat, lon, line_id, trip_id, speed, bearing, timestamp``;
``alerts`` → objetos GTFS-RT (``header_text``, ``active_period``, ``informed_entity``…).
A leitura é tolerante a campos em falta, mas **valide contra a API real** com
``python main.py diagnostico`` – este ambiente de desenvolvimento não tinha acesso à API.

Só cobre a Carris Metropolitana (autocarros). Fertagus, Metro Transportes do Sul e
CP não têm API de tempo real pública verificada por nós (ver ``docs/APIS.md``).
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import requests

from ..erros import ErroFonteExterna
from ..geo import distancia_m
from ..http import pedir_json
from ..modelos import (
    FUSO_LISBOA,
    Alerta,
    ChegadaTempoReal,
    Coordenada,
    ModoPasso,
    Percurso,
    QualidadeDados,
    agora,
)

FONTE = "Carris Metropolitana"
_RE_STOP_ID = re.compile(r"^\d{6}$")  # a API só aceita ids de paragem com 6 dígitos


def _unix(valor: Any) -> datetime | None:
    if valor in (None, "", 0):
        return None
    try:
        v = float(valor)
    except (TypeError, ValueError):
        return None
    if v > 1e12:  # milissegundos
        v /= 1000.0
    return datetime.fromtimestamp(v, tz=FUSO_LISBOA)


def _texto_traduzido(campo: Any) -> str:
    """GTFS-RT ``TranslatedString`` → texto (prefere pt)."""
    if isinstance(campo, str):
        return campo
    traducoes = (campo or {}).get("translation") or []
    for t in traducoes:
        if str(t.get("language", "")).lower().startswith("pt"):
            return t.get("text", "")
    return traducoes[0].get("text", "") if traducoes else ""


@dataclass
class ParagemCM:
    id: str
    nome: str
    coord: Coordenada
    linhas: list[str]


@dataclass
class VeiculoCM:
    id: str
    coord: Coordenada
    linha: str | None
    viagem: str | None
    velocidade: float | None
    rumo: float | None
    instante: datetime | None
    ocupacao: str | None = None


class _Cache:
    def __init__(self) -> None:
        self._d: dict[str, tuple[float, Any]] = {}

    def obter(self, chave: str, ttl_s: float):
        item = self._d.get(chave)
        return item[1] if item and (time.monotonic() - item[0]) < ttl_s else None

    def guardar(self, chave: str, valor: Any) -> Any:
        self._d[chave] = (time.monotonic(), valor)
        return valor


class ClienteCarrisMetropolitana:
    TTL_PARAGENS_S = 6 * 3600
    TTL_CHEGADAS_S = 20   # a API devolve cache-control max-age=20
    TTL_VEICULOS_S = 5    # max-age=5
    TTL_ALERTAS_S = 60

    def __init__(self, base: str = "https://api.carrismetropolitana.pt/v2",
                 sessao: requests.Session | None = None, timeout: float = 10.0):
        self._base = base.rstrip("/")
        self._sessao = sessao or requests.Session()
        self._timeout = timeout
        self._cache = _Cache()

    def _get(self, caminho: str) -> Any:
        return pedir_json(self._sessao, "GET", f"{self._base}{caminho}", fonte=FONTE, timeout=self._timeout)

    # ---- paragens ---------------------------------------------------------
    def paragens(self) -> list[ParagemCM]:
        em_cache = self._cache.obter("paragens", self.TTL_PARAGENS_S)
        if em_cache is not None:
            return em_cache
        dados = self._get("/stops")
        if not isinstance(dados, list):
            raise ErroFonteExterna(FONTE, "/stops não devolveu uma lista")
        paragens = []
        for s in dados:
            try:
                paragens.append(ParagemCM(
                    id=str(s["id"]), nome=s.get("long_name") or s.get("name") or str(s["id"]),
                    coord=Coordenada(float(s["lat"]), float(s["lon"])),
                    linhas=[str(x) for x in s.get("line_ids", [])],
                ))
            except (KeyError, ValueError, TypeError):
                continue
        return self._cache.guardar("paragens", paragens)

    def paragem_mais_proxima(self, coord: Coordenada, raio_m: float = 80.0) -> ParagemCM | None:
        melhor, melhor_d = None, raio_m
        for p in self.paragens():
            d = distancia_m(coord, p.coord)
            if d <= melhor_d:
                melhor, melhor_d = p, d
        return melhor

    # ---- chegadas ---------------------------------------------------------
    def chegadas_paragem(self, stop_id: str) -> list[ChegadaTempoReal]:
        if not _RE_STOP_ID.match(stop_id):
            raise ValueError(f"stop_id inválido para a Carris Metropolitana: {stop_id!r}")
        chave = f"chegadas:{stop_id}"
        em_cache = self._cache.obter(chave, self.TTL_CHEGADAS_S)
        if em_cache is not None:
            return em_cache
        dados = self._get(f"/arrivals/by_stop/{stop_id}")
        if not isinstance(dados, list):
            raise ErroFonteExterna(FONTE, "/arrivals não devolveu uma lista")
        resultado = []
        for a in dados:
            previsto = _unix(a.get("scheduled_arrival_unix"))
            if previsto is None:
                continue
            resultado.append(ChegadaTempoReal(
                fonte=FONTE, linha=str(a.get("line_id", "")), destino=a.get("headsign"),
                previsto=previsto,
                estimado=_unix(a.get("observed_arrival_unix")) or _unix(a.get("estimated_arrival_unix")),
                veiculo_id=a.get("vehicle_id"),
            ))
        return self._cache.guardar(chave, resultado)

    # ---- veículos ---------------------------------------------------------
    def veiculos(self, linha: str | None = None) -> list[VeiculoCM]:
        dados = self._cache.obter("veiculos", self.TTL_VEICULOS_S)
        if dados is None:
            bruto = self._get("/vehicles")
            if not isinstance(bruto, list):
                raise ErroFonteExterna(FONTE, "/vehicles não devolveu uma lista")
            dados = []
            for v in bruto:
                try:
                    dados.append(VeiculoCM(
                        id=str(v["id"]), coord=Coordenada(float(v["lat"]), float(v["lon"])),
                        linha=v.get("line_id"), viagem=v.get("trip_id"),
                        velocidade=v.get("speed"), rumo=v.get("bearing"),
                        instante=_unix(v.get("timestamp")), ocupacao=v.get("occupancy_status"),
                    ))
                except (KeyError, ValueError, TypeError):
                    continue
            self._cache.guardar("veiculos", dados)
        return [v for v in dados if linha is None or v.linha == linha]

    # ---- alertas ----------------------------------------------------------
    def alertas(self) -> list[Alerta]:
        em_cache = self._cache.obter("alertas", self.TTL_ALERTAS_S)
        if em_cache is not None:
            return em_cache
        bruto = self._get("/alerts")
        if not isinstance(bruto, list):
            raise ErroFonteExterna(FONTE, "/alerts não devolveu uma lista")
        alertas = []
        for i, a in enumerate(bruto):
            linhas, paragens = [], []
            for ent in a.get("informed_entity") or []:
                linha = ent.get("line_id") or (ent.get("route_id") or "")[:4]
                if linha:
                    linhas.append(str(linha))
                if ent.get("stop_id"):
                    paragens.append(str(ent["stop_id"]))
            periodos = a.get("active_period") or [{}]
            inicio = _unix(periodos[0].get("start"))
            fim = _unix(periodos[0].get("end"))
            alertas.append(Alerta(
                id=str(a.get("alert_id") or a.get("id") or i),
                titulo=_texto_traduzido(a.get("header_text")),
                descricao=_texto_traduzido(a.get("description_text")),
                fonte=FONTE, linhas=sorted(set(linhas)), paragens=sorted(set(paragens)),
                inicio=inicio, fim=fim, efeito=a.get("effect"),
            ))
        return self._cache.guardar("alertas", alertas)


class EnriquecedorTempoReal:
    """Sobrepõe a um ``Percurso`` os dados em tempo real que existirem.

    * Passos de autocarro da Carris Metropolitana: previsão de chegada e atraso.
    * Alertas ativos que afetam as linhas/paragens usadas.

    Nunca inventa: se não encontrar correspondência, o passo fica como estava.
    """

    TOLERANCIA_S = 10 * 60  # a chegada tem de estar a ≤10 min do horário do passo

    def __init__(self, cliente: ClienteCarrisMetropolitana):
        self._c = cliente

    def _stop_id(self, passo) -> str | None:
        if passo.paragem_origem_id:
            sid = passo.paragem_origem_id.split(":")[-1]
            if _RE_STOP_ID.match(sid):
                return sid
        if passo.coord_origem:
            p = self._c.paragem_mais_proxima(passo.coord_origem)
            return p.id if p else None
        return None

    def aplicar(self, percurso: Percurso, instante: datetime | None = None) -> Percurso:
        instante = instante or agora()
        anterior = None
        usou_tempo_real = False
        for passo in percurso.passos:
            if passo.modo == ModoPasso.AUTOCARRO and passo.hora_partida and passo.linha:
                try:
                    cheg = self._melhor_chegada(passo)
                except (ErroFonteExterna, ValueError) as exc:
                    percurso.notas.append(f"Tempo real indisponível para a linha {passo.linha}: {exc}")
                    cheg = None
                if cheg is not None:
                    passo.tempo_real = cheg
                    if cheg.estimado is not None:
                        usou_tempo_real = True
                        atraso = cheg.atraso_s or 0
                        if atraso > 0:
                            passo.hora_partida += timedelta(seconds=atraso)
                            if passo.hora_chegada:
                                passo.hora_chegada += timedelta(seconds=atraso)
                            if passo is [p for p in percurso.passos if p.e_transporte_publico][-1] and percurso.hora_chegada:
                                percurso.hora_chegada += timedelta(seconds=atraso)
                                percurso.duracao_s += atraso
            if passo.e_transporte_publico:
                if (anterior and anterior.hora_chegada and passo.hora_partida
                        and passo.hora_partida < anterior.hora_chegada + timedelta(seconds=60)):
                    percurso.notas.append(
                        f"Atenção: com o atraso previsto, a ligação para {passo.linha or 'o veículo seguinte'} "
                        "pode ser perdida."
                    )
                anterior = passo
        if usou_tempo_real:
            percurso.qualidade = QualidadeDados.TEMPO_REAL_TP
        self._alertas(percurso, instante)
        return percurso

    def _melhor_chegada(self, passo) -> ChegadaTempoReal | None:
        sid = self._stop_id(passo)
        if sid is None:
            return None  # não é uma paragem da Carris Metropolitana
        candidatas = [c for c in self._c.chegadas_paragem(sid) if c.linha == str(passo.linha)]
        if not candidatas:
            return None
        melhor = min(candidatas, key=lambda c: abs((c.previsto - passo.hora_partida).total_seconds()))
        if abs((melhor.previsto - passo.hora_partida).total_seconds()) > self.TOLERANCIA_S:
            return None
        return melhor

    def _alertas(self, percurso: Percurso, instante: datetime) -> None:
        linhas = {str(l) for l in percurso.linhas_usadas}
        if not linhas:
            return
        try:
            todos = self._c.alertas()
        except ErroFonteExterna as exc:
            percurso.notas.append(f"Alertas de serviço indisponíveis: {exc.mensagem_utilizador}")
            return
        for a in todos:
            if a.ativo_em(instante) and linhas.intersection(a.linhas):
                percurso.alertas.append(a)
