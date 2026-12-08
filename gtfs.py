"""Leitura de feeds GTFS (horários estáticos oficiais) e índice para o planeador.

GTFS é o formato standard em que os operadores publicam linhas, paragens e
horários. Com ele o grafo de transportes é **construído a partir de dados
reais** em vez de escrito à mão.

Feeds relevantes (verificar sempre a licença e o URL atual):
* Carris Metropolitana: ``https://api.carrismetropolitana.pt/gtfs`` (CC-BY-4.0).
* Fertagus e Metro Transportes do Sul: publicados em dados.gov.pt / no Ponto de
  Acesso Nacional (IMT) / Transitland – ver ``docs/APIS.md``. Configurar em
  ``GTFS_FONTES`` (ver ``.env.example``).

Para não esgotar memória, só se guardam as paragens dentro de ``raio_m`` do
centro (por omissão, o Piaget) e só as viagens ativas na data pedida.
"""

from __future__ import annotations

import csv
import io
import time
import zipfile
from bisect import bisect_left
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Iterator

import requests

from ..erros import ErroFonteExterna
from ..geo import IndiceEspacial, distancia_m
from ..http import pedir
from ..modelos import Coordenada, ModoPasso


# --------------------------------------------------------------------------- #
def modo_passo_gtfs(route_type: int) -> ModoPasso:
    """GTFS ``route_type`` (básico + códigos estendidos) → ``ModoPasso``."""
    if route_type == 0 or 900 <= route_type < 1000:
        return ModoPasso.ELETRICO_LIGEIRO
    if route_type == 1 or 400 <= route_type < 500 or route_type in (12,):
        return ModoPasso.METRO
    if route_type == 2 or 100 <= route_type < 200:
        return ModoPasso.COMBOIO
    if route_type == 3 or 200 <= route_type < 300 or 700 <= route_type < 800 or route_type in (11, 800):
        return ModoPasso.AUTOCARRO
    if route_type == 4 or 1000 <= route_type < 1100:
        return ModoPasso.BARCO
    return ModoPasso.OUTRO_TP


def parse_hora_gtfs(valor: str) -> int | None:
    """'HH:MM:SS' (HH pode passar de 24) → segundos desde a meia-noite do dia de serviço."""
    valor = (valor or "").strip()
    if not valor:
        return None
    try:
        h, m, s = valor.split(":")
        return int(h) * 3600 + int(m) * 60 + int(s)
    except ValueError:
        return None


@dataclass
class Paragem:
    id: str
    nome: str
    coord: Coordenada


@dataclass
class Rota:
    id: str
    curto: str
    longo: str
    tipo: int
    agencia: str | None = None


@dataclass
class Padrao:
    """Sequência de paragens percorrida por um conjunto de viagens da mesma rota."""

    id: int
    rota_id: str
    headsign: str | None
    paragens: list[str]
    viagens: list[str] = field(default_factory=list)
    tempos: list[list[tuple[int, int]]] = field(default_factory=list)  # por viagem: [(chegada, partida)] por paragem


@dataclass
class FeedGTFS:
    """Dados GTFS (já filtrados) de uma ou mais fontes, prontos a planear."""

    data: date
    paragens: dict[str, Paragem] = field(default_factory=dict)
    rotas: dict[str, Rota] = field(default_factory=dict)
    padroes: list[Padrao] = field(default_factory=list)
    # paragem → [(índice_padrão, posição_na_sequência)]
    posicoes: dict[str, list[tuple[int, int]]] = field(default_factory=dict)
    # (índice_padrão, posição) → (partidas ordenadas, índice_da_viagem correspondente)
    _partidas: dict[tuple[int, int], tuple[list[int], list[int]]] = field(default_factory=dict)
    _indice: IndiceEspacial | None = None

    # ---- construção do índice -------------------------------------------- #
    def finalizar(self) -> "FeedGTFS":
        self.posicoes.clear()
        self._partidas.clear()
        for i, padrao in enumerate(self.padroes):
            for k, stop_id in enumerate(padrao.paragens):
                self.posicoes.setdefault(stop_id, []).append((i, k))
                pares = sorted((padrao.tempos[v][k][1], v) for v in range(len(padrao.viagens)))
                self._partidas[(i, k)] = ([p for p, _ in pares], [v for _, v in pares])
        self._indice = IndiceEspacial()
        for p in self.paragens.values():
            if p.id in self.posicoes:  # só paragens servidas nesta data
                self._indice.adicionar(p.id, p.coord)
        return self

    # ---- consultas ------------------------------------------------------- #
    def paragens_proximas(self, c: Coordenada, raio_m: float) -> list[tuple[str, float]]:
        assert self._indice is not None, "chame finalizar() primeiro"
        return self._indice.proximos(c, raio_m)

    def proxima_partida(self, padrao: int, pos: int, apos_s: float) -> tuple[int, int] | None:
        """Primeira viagem do padrão que parte da posição ``pos`` em ``apos_s`` ou depois.

        Devolve (índice_da_viagem, hora_de_partida_s) ou None.
        """
        partidas, viagens = self._partidas[(padrao, pos)]
        i = bisect_left(partidas, apos_s)
        if i >= len(partidas):
            return None
        return viagens[i], partidas[i]

    @property
    def n_paragens(self) -> int:
        return len(self.posicoes)


# --------------------------------------------------------------------------- #
# Leitura de ficheiros
# --------------------------------------------------------------------------- #
def _ler_csv(z: zipfile.ZipFile, nome: str, obrigatorio: bool = True) -> Iterator[dict[str, str]]:
    try:
        bruto = z.open(nome)
    except KeyError:
        if obrigatorio:
            raise ErroFonteExterna("GTFS", f"o ficheiro {nome} não existe no feed")
        return
    with bruto:
        yield from csv.DictReader(io.TextIOWrapper(bruto, encoding="utf-8-sig", newline=""))


def _servicos_ativos(z: zipfile.ZipFile, dia: date) -> set[str] | None:
    """Ids de serviço ativos em ``dia`` (None = o feed não tem calendário → tudo ativo)."""
    nomes = set(z.namelist())
    if "calendar.txt" not in nomes and "calendar_dates.txt" not in nomes:
        return None
    ativos: set[str] = set()
    iso = dia.strftime("%Y%m%d")
    dia_semana = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")[dia.weekday()]
    for r in _ler_csv(z, "calendar.txt", obrigatorio=False):
        if r.get("start_date", "00000000") <= iso <= r.get("end_date", "99999999") and r.get(dia_semana) == "1":
            ativos.add(r["service_id"])
    for r in _ler_csv(z, "calendar_dates.txt", obrigatorio=False):
        if r.get("date") == iso:
            if r.get("exception_type") == "1":
                ativos.add(r["service_id"])
            elif r.get("exception_type") == "2":
                ativos.discard(r["service_id"])
    return ativos


def carregar_gtfs(
    caminho_zip: str | Path,
    dia: date,
    prefixo: str = "",
    centro: Coordenada | None = None,
    raio_m: float = 25_000.0,
    feed: FeedGTFS | None = None,
) -> FeedGTFS:
    """Lê um GTFS (.zip) para o ``dia`` pedido e acrescenta-o a ``feed``.

    ``prefixo`` evita colisões de ids entre feeds diferentes (ex.: «cm:», «fertagus:»).
    Chame ``feed.finalizar()`` depois de carregar todos os feeds (``carregar_varios`` faz isso).
    """
    feed = feed or FeedGTFS(data=dia)
    try:
        z = zipfile.ZipFile(caminho_zip)
    except (zipfile.BadZipFile, OSError) as exc:
        raise ErroFonteExterna("GTFS", f"ficheiro inválido ou ilegível: {caminho_zip}") from exc

    with z:
        agencias = {r.get("agency_id", ""): r.get("agency_name", "") for r in _ler_csv(z, "agency.txt", False)}

        # paragens dentro da área
        validas: dict[str, Paragem] = {}
        for r in _ler_csv(z, "stops.txt"):
            try:
                c = Coordenada(float(r["stop_lat"]), float(r["stop_lon"]))
            except (KeyError, ValueError):
                continue  # paragem sem coordenadas válidas
            if centro is None or distancia_m(centro, c) <= raio_m:
                sid = prefixo + r["stop_id"]
                validas[sid] = Paragem(sid, r.get("stop_name", sid), c)

        rotas = {}
        for r in _ler_csv(z, "routes.txt"):
            try:
                tipo = int(r.get("route_type") or 3)
            except ValueError:
                tipo = 3
            rid = prefixo + r["route_id"]
            rotas[rid] = Rota(rid, r.get("route_short_name") or r.get("route_long_name") or rid,
                              r.get("route_long_name", ""), tipo, agencias.get(r.get("agency_id", "")) or None)

        ativos = _servicos_ativos(z, dia)
        viagens: dict[str, tuple[str, str | None]] = {}
        for r in _ler_csv(z, "trips.txt"):
            if ativos is None or r["service_id"] in ativos:
                viagens[r["trip_id"]] = (prefixo + r["route_id"], r.get("trip_headsign") or None)

        # stop_times pode ter milhões de linhas: ler em fluxo e filtrar logo
        paragens_viagem: dict[str, list[tuple[int, str, int, int]]] = {}
        for r in _ler_csv(z, "stop_times.txt"):
            tid = r["trip_id"]
            if tid not in viagens:
                continue
            sid = prefixo + r["stop_id"]
            if sid not in validas:
                continue
            part = parse_hora_gtfs(r.get("departure_time", ""))
            cheg = parse_hora_gtfs(r.get("arrival_time", ""))
            cheg = cheg if cheg is not None else part
            part = part if part is not None else cheg
            if cheg is None or part is None:
                continue  # horário só interpolado: ignorado (raro nos feeds usados)
            try:
                seq = int(r["stop_sequence"])
            except (KeyError, ValueError):
                continue
            paragens_viagem.setdefault(tid, []).append((seq, sid, cheg, part))

    # agrupar viagens em padrões (mesma rota + mesma sequência de paragens)
    por_chave: dict[tuple[str, tuple[str, ...]], Padrao] = {}
    for tid, linhas in paragens_viagem.items():
        if len(linhas) < 2:
            continue
        linhas.sort()
        seq_paragens = tuple(sid for _, sid, _, _ in linhas)
        rota_id, headsign = viagens[tid]
        chave = (rota_id, seq_paragens)
        padrao = por_chave.get(chave)
        if padrao is None:
            padrao = Padrao(id=len(feed.padroes), rota_id=rota_id, headsign=headsign, paragens=list(seq_paragens))
            por_chave[chave] = padrao
            feed.padroes.append(padrao)
        padrao.viagens.append(prefixo + tid)
        padrao.tempos.append([(c, p) for _, _, c, p in linhas])

    feed.paragens.update(validas)
    feed.rotas.update(rotas)
    return feed


def carregar_varios(
    fontes: list[tuple[str, str | Path]], dia: date, centro: Coordenada | None, raio_m: float
) -> FeedGTFS:
    """Carrega vários GTFS (``[(nome, caminho_zip)]``) num único feed e finaliza o índice."""
    feed = FeedGTFS(data=dia)
    for nome, caminho in fontes:
        carregar_gtfs(caminho, dia, prefixo=f"{nome}:", centro=centro, raio_m=raio_m, feed=feed)
    return feed.finalizar()


# --------------------------------------------------------------------------- #
# Descarga com cache
# --------------------------------------------------------------------------- #
def obter_zip(
    nome: str,
    origem: str,
    cache_dir: Path,
    max_idade_h: float = 24.0,
    sessao: requests.Session | None = None,
    timeout: float = 120.0,
) -> Path:
    """Devolve o caminho local do GTFS. Se ``origem`` for URL, descarrega (com cache)."""
    if not origem.lower().startswith(("http://", "https://")):
        return Path(origem)
    cache_dir.mkdir(parents=True, exist_ok=True)
    destino = cache_dir / f"gtfs_{nome}.zip"
    if destino.exists() and (time.time() - destino.stat().st_mtime) < max_idade_h * 3600:
        return destino
    sessao = sessao or requests.Session()
    resp = pedir(sessao, "GET", origem, fonte=f"GTFS {nome}", timeout=timeout, stream=True)
    tmp = destino.with_suffix(".tmp")
    with tmp.open("wb") as f:
        for bloco in resp.iter_content(1 << 20):
            f.write(bloco)
    tmp.replace(destino)
    return destino
