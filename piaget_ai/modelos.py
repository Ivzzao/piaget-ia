"""Modelos de dados partilhados pelos três módulos do projeto.

Este ficheiro é o **contrato** entre as três fases:

* a Fase 1 (rotas) produz ``ResultadoRotas`` / ``Percurso``;
* a Fase 2 (IA) lê ``Percurso.to_dict()`` e nunca inventa números;
* a Fase 3 (interface) desenha ``Percurso`` e ``Passo`` (incluindo polilinhas).

Tudo tem ``to_dict()`` serializável em JSON (datas em ISO-8601 com fuso).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any
from zoneinfo import ZoneInfo

FUSO_LISBOA = ZoneInfo("Europe/Lisbon")


def agora() -> datetime:
    """Instante atual com fuso (Lisboa)."""
    return datetime.now(tz=FUSO_LISBOA)


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


# --------------------------------------------------------------------------- #
# Enumerações
# --------------------------------------------------------------------------- #
class Cenario(str, Enum):
    """Os três modos de utilização pedidos."""

    IR_PARA_PIAGET = "ir_para_piaget"
    REGRESSAR_CASA = "regressar_casa"
    OUTRO_PERCURSO = "outro_percurso"


class Modo(str, Enum):
    """Modo de deslocação pedido ao motor de rotas."""

    A_PE = "a_pe"
    CARRO = "carro"
    BICICLETA = "bicicleta"
    TRANSPORTE_PUBLICO = "transporte_publico"


class ModoPasso(str, Enum):
    """Meio usado num passo concreto de um percurso."""

    A_PE = "a_pe"
    CARRO = "carro"
    BICICLETA = "bicicleta"
    AUTOCARRO = "autocarro"
    COMBOIO = "comboio"
    METRO = "metro"
    ELETRICO_LIGEIRO = "eletrico_ligeiro"  # ex.: Metro Transportes do Sul
    BARCO = "barco"
    OUTRO_TP = "outro_tp"


class QualidadeDados(str, Enum):
    """Quão «ao vivo» é a informação de um percurso.

    Serve para **nunca** apresentar como tempo real o que não o é.
    """

    ESTIMATIVA = "estimativa"            # calculada por nós (ex.: a pé em linha reta × fator)
    CALCULADO = "calculado"              # calculado sobre o mapa por um motor de rotas, sem dados dinâmicos
    PLANEADO = "planeado"                # horários planeados (GTFS / API de rotas sem ETA em direto)
    TRANSITO_ATUAL = "transito_atual"    # duração calculada com trânsito atual/previsto pela API
    TEMPO_REAL_TP = "tempo_real_tp"      # horários corrigidos com previsões em tempo real do operador


# --------------------------------------------------------------------------- #
# Geografia
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Coordenada:
    lat: float
    lon: float

    def __post_init__(self) -> None:
        if not (-90 <= self.lat <= 90 and -180 <= self.lon <= 180):
            raise ValueError(f"Coordenada inválida: ({self.lat}, {self.lon})")

    def to_dict(self) -> dict[str, float]:
        return {"lat": self.lat, "lon": self.lon}


@dataclass(frozen=True)
class Local:
    nome: str
    coordenada: Coordenada
    morada: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"nome": self.nome, "morada": self.morada, **self.coordenada.to_dict()}


# --------------------------------------------------------------------------- #
# Tempo real e alertas
# --------------------------------------------------------------------------- #
@dataclass
class ChegadaTempoReal:
    """Previsão de chegada de um veículo a uma paragem, vinda de uma API real."""

    fonte: str
    linha: str
    destino: str | None
    previsto: datetime            # horário planeado
    estimado: datetime | None     # previsão em tempo real (None = sem veículo associado)
    veiculo_id: str | None = None

    @property
    def atraso_s(self) -> int | None:
        if self.estimado is None:
            return None
        return int((self.estimado - self.previsto).total_seconds())

    def to_dict(self) -> dict[str, Any]:
        return {
            "fonte": self.fonte,
            "linha": self.linha,
            "destino": self.destino,
            "previsto": _iso(self.previsto),
            "estimado": _iso(self.estimado),
            "atraso_s": self.atraso_s,
            "veiculo_id": self.veiculo_id,
        }


@dataclass
class Alerta:
    id: str
    titulo: str
    descricao: str
    fonte: str
    linhas: list[str] = field(default_factory=list)
    paragens: list[str] = field(default_factory=list)
    inicio: datetime | None = None
    fim: datetime | None = None
    efeito: str | None = None

    def ativo_em(self, instante: datetime) -> bool:
        if self.inicio and instante < self.inicio:
            return False
        if self.fim and instante > self.fim:
            return False
        return True

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "titulo": self.titulo,
            "descricao": self.descricao,
            "fonte": self.fonte,
            "linhas": self.linhas,
            "paragens": self.paragens,
            "inicio": _iso(self.inicio),
            "fim": _iso(self.fim),
            "efeito": self.efeito,
        }


# --------------------------------------------------------------------------- #
# Passos e percursos
# --------------------------------------------------------------------------- #
@dataclass
class Passo:
    modo: ModoPasso
    duracao_s: float
    distancia_m: float | None = None
    instrucao: str | None = None
    linha: str | None = None              # ex.: "3022", "Fertagus"
    operador: str | None = None
    destino_linha: str | None = None      # «headsign»
    paragem_origem: str | None = None
    paragem_destino: str | None = None
    paragem_origem_id: str | None = None  # id na fonte (ex.: stop_id GTFS/Carris Metropolitana)
    coord_origem: Coordenada | None = None
    coord_destino: Coordenada | None = None
    hora_partida: datetime | None = None
    hora_chegada: datetime | None = None
    n_paragens: int | None = None
    polilinha: str | None = None          # «encoded polyline» (precisão 5, compatível com Leaflet/Folium) para a Fase 3 desenhar no mapa
    estimativa: bool = False              # True se a duração/distância foi estimada por nós
    tempo_real: ChegadaTempoReal | None = None

    @property
    def e_transporte_publico(self) -> bool:
        return self.modo not in (ModoPasso.A_PE, ModoPasso.CARRO, ModoPasso.BICICLETA)

    def to_dict(self) -> dict[str, Any]:
        return {
            "modo": self.modo.value,
            "duracao_s": round(self.duracao_s),
            "distancia_m": None if self.distancia_m is None else round(self.distancia_m),
            "instrucao": self.instrucao,
            "linha": self.linha,
            "operador": self.operador,
            "destino_linha": self.destino_linha,
            "paragem_origem": self.paragem_origem,
            "paragem_destino": self.paragem_destino,
            "paragem_origem_id": self.paragem_origem_id,
            "coord_origem": self.coord_origem.to_dict() if self.coord_origem else None,
            "coord_destino": self.coord_destino.to_dict() if self.coord_destino else None,
            "hora_partida": _iso(self.hora_partida),
            "hora_chegada": _iso(self.hora_chegada),
            "n_paragens": self.n_paragens,
            "polilinha": self.polilinha,
            "estimativa": self.estimativa,
            "tempo_real": self.tempo_real.to_dict() if self.tempo_real else None,
        }


@dataclass
class Percurso:
    id: str
    fonte: str                       # ex.: "osm_osrm", "planeador_gtfs"
    modo: Modo
    origem: Local
    destino: Local
    passos: list[Passo]
    duracao_s: float
    distancia_m: float | None
    hora_partida: datetime | None
    hora_chegada: datetime | None
    qualidade: QualidadeDados
    duracao_sem_transito_s: float | None = None
    preco_eur: float | None = None   # None = desconhecido. NUNCA preencher com valores inventados.
    custo_estimado_eur: float | None = None  # só carro, e só se configurado pelo utilizador
    alertas: list[Alerta] = field(default_factory=list)
    notas: list[str] = field(default_factory=list)
    polilinha: str | None = None

    # ---- propriedades derivadas ------------------------------------------- #
    @property
    def n_transbordos(self) -> int:
        """Nº de mudanças de veículo (viagens de TP − 1)."""
        n = sum(1 for p in self.passos if p.e_transporte_publico)
        return max(0, n - 1)

    @property
    def a_pe_s(self) -> float:
        return sum(p.duracao_s for p in self.passos if p.modo == ModoPasso.A_PE)

    @property
    def a_pe_m(self) -> float:
        return sum((p.distancia_m or 0.0) for p in self.passos if p.modo == ModoPasso.A_PE)

    @property
    def atraso_transito_s(self) -> float | None:
        if self.duracao_sem_transito_s is None:
            return None
        return self.duracao_s - self.duracao_sem_transito_s

    @property
    def linhas_usadas(self) -> list[str]:
        return [p.linha for p in self.passos if p.e_transporte_publico and p.linha]

    def resumo(self) -> str:
        """Linha curta legível (útil para logs e para a CLI)."""
        mins = round(self.duracao_s / 60)
        hc = self.hora_chegada.strftime("%H:%M") if self.hora_chegada else "?"
        meios = " → ".join(
            f"{p.modo.value}{(' ' + p.linha) if p.linha else ''}" for p in self.passos
            if p.duracao_s >= 60 or p.e_transporte_publico
        )
        return f"{mins} min, chega {hc} ({self.fonte}; {self.qualidade.value}): {meios}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "fonte": self.fonte,
            "modo": self.modo.value,
            "origem": self.origem.to_dict(),
            "destino": self.destino.to_dict(),
            "duracao_s": round(self.duracao_s),
            "duracao_min": round(self.duracao_s / 60, 1),
            "distancia_m": None if self.distancia_m is None else round(self.distancia_m),
            "hora_partida": _iso(self.hora_partida),
            "hora_chegada": _iso(self.hora_chegada),
            "qualidade_dados": self.qualidade.value,
            "duracao_sem_transito_s": None if self.duracao_sem_transito_s is None else round(self.duracao_sem_transito_s),
            "atraso_transito_s": None if self.atraso_transito_s is None else round(self.atraso_transito_s),
            "n_transbordos": self.n_transbordos,
            "a_pe_s": round(self.a_pe_s),
            "a_pe_m": round(self.a_pe_m),
            "preco_eur": self.preco_eur,
            "custo_estimado_eur": self.custo_estimado_eur,
            "passos": [p.to_dict() for p in self.passos],
            "alertas": [a.to_dict() for a in self.alertas],
            "notas": self.notas,
            "polilinha": self.polilinha,
        }


# --------------------------------------------------------------------------- #
# Pedido e resultado
# --------------------------------------------------------------------------- #
@dataclass
class PedidoRota:
    origem: Local
    destino: Local
    modos: tuple[Modo, ...] = (Modo.TRANSPORTE_PUBLICO, Modo.CARRO, Modo.A_PE)
    partida: datetime | None = None         # None = agora
    chegada_ate: datetime | None = None     # alternativa a ``partida``
    max_alternativas: int = 3
    cenario: Cenario = Cenario.OUTRO_PERCURSO

    def __post_init__(self) -> None:
        if self.partida and self.chegada_ate:
            raise ValueError("Indique 'partida' OU 'chegada_ate', não ambos.")
        if self.partida and self.partida.tzinfo is None:
            self.partida = self.partida.replace(tzinfo=FUSO_LISBOA)
        if self.chegada_ate and self.chegada_ate.tzinfo is None:
            self.chegada_ate = self.chegada_ate.replace(tzinfo=FUSO_LISBOA)

    @property
    def instante_partida(self) -> datetime:
        return self.partida or agora()

    def to_dict(self) -> dict[str, Any]:
        return {
            "cenario": self.cenario.value,
            "origem": self.origem.to_dict(),
            "destino": self.destino.to_dict(),
            "modos": [m.value for m in self.modos],
            "partida": _iso(self.partida),
            "chegada_ate": _iso(self.chegada_ate),
        }


@dataclass
class ResultadoRotas:
    pedido: PedidoRota
    percursos: list[Percurso]
    avisos: list[str] = field(default_factory=list)   # falhas parciais (ex.: «OpenStreetMap/OSRM indisponível»)
    gerado_em: datetime = field(default_factory=agora)

    def ordenados(self, criterio: str = "duracao") -> list[Percurso]:
        """Ordena por ``duracao`` (default), ``chegada``, ``transbordos`` ou ``a_pe``."""
        chaves = {
            "duracao": lambda p: p.duracao_s,
            "chegada": lambda p: (p.hora_chegada or datetime.max.replace(tzinfo=timezone.utc)),
            "transbordos": lambda p: (p.n_transbordos, p.duracao_s),
            "a_pe": lambda p: (p.a_pe_m, p.duracao_s),
        }
        if criterio not in chaves:
            raise ValueError(f"Critério desconhecido: {criterio!r}")
        return sorted(self.percursos, key=chaves[criterio])

    def mais_rapido(self) -> Percurso | None:
        lista = self.ordenados("duracao")
        return lista[0] if lista else None

    @property
    def vazio(self) -> bool:
        return not self.percursos

    def to_dict(self) -> dict[str, Any]:
        return {
            "gerado_em": _iso(self.gerado_em),
            "pedido": self.pedido.to_dict(),
            "percursos": [p.to_dict() for p in self.percursos],
            "avisos": self.avisos,
        }
