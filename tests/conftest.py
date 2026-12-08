"""Utilitários de teste. Nenhum teste usa a rede: as APIs são simuladas."""
from __future__ import annotations

import json
import zipfile
from datetime import datetime
from pathlib import Path

import pytest

from piaget_ai.config import Configuracao
from piaget_ai.modelos import (
    FUSO_LISBOA, Coordenada, Local, Modo, ModoPasso, Passo, Percurso, PedidoRota, QualidadeDados,
)

PIAGET = Local("Piaget", Coordenada(38.6664, -9.1769))
SETE_RIOS = Local("Sete Rios", Coordenada(38.7412, -9.1663))


class RespostaFalsa:
    def __init__(self, dados=None, status=200, texto=""):
        self._dados, self.status_code, self.text = dados, status, texto or json.dumps(dados or {})

    def json(self):
        if self._dados is None:
            raise ValueError("sem JSON")
        return self._dados


class SessaoFalsa:
    """Substitui ``requests.Session``: devolve respostas por ordem (ou por função) e regista pedidos."""

    def __init__(self, respostas=None, funcao=None):
        self.respostas = list(respostas or [])
        self.funcao = funcao
        self.pedidos: list[dict] = []
        self.headers: dict = {}

    def request(self, metodo, url, **kw):
        self.pedidos.append({"metodo": metodo, "url": url, **kw})
        if self.funcao:
            return self.funcao(metodo, url, **kw)
        r = self.respostas.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


@pytest.fixture
def cfg(tmp_path) -> Configuracao:
    return Configuracao(cache_dir=tmp_path / "cache", ficheiro_utilizador=tmp_path / "u.json")


def dt(h, m=0, dia=(2026, 11, 26)) -> datetime:
    return datetime(*dia, h, m, tzinfo=FUSO_LISBOA)


def percurso(id_, duracao_min, modo=Modo.TRANSPORTE_PUBLICO, transbordos=0, a_pe_m=0, preco=None,
             qualidade=QualidadeDados.PLANEADO, chegada=None, **kw) -> Percurso:
    passos = [Passo(ModoPasso.AUTOCARRO, 600, linha="3022") for _ in range(transbordos + 1)] if modo == Modo.TRANSPORTE_PUBLICO \
        else [Passo(ModoPasso.CARRO, duracao_min * 60)]
    if a_pe_m:
        passos.append(Passo(ModoPasso.A_PE, a_pe_m / 1.25, a_pe_m))
    return Percurso(id=id_, fonte="teste", modo=modo, origem=SETE_RIOS, destino=PIAGET, passos=passos,
                    duracao_s=duracao_min * 60, distancia_m=5000, hora_partida=dt(8), hora_chegada=chegada or dt(8, duracao_min),
                    qualidade=qualidade, preco_eur=preco, **kw)


def pedido(**kw) -> PedidoRota:
    return PedidoRota(SETE_RIOS, PIAGET, **kw)


def gtfs_zip(caminho: Path, ficheiros: dict[str, str]) -> Path:
    with zipfile.ZipFile(caminho, "w") as z:
        for nome, conteudo in ficheiros.items():
            z.writestr(nome, conteudo)
    return caminho
