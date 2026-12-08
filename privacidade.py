"""Minimização de dados pessoais antes de os enviar ao modelo (mesmo local, boa prática; e obrigatória se o Ollama for remoto).

O que o modelo **nunca** precisa de receber: coordenadas GPS, polilinhas, a morada de casa e o
nome da rua onde o utilizador está (o GPS é convertido em rua pelo geocodificador). O que ele
precisa: tempos, linhas, paragens públicas, alertas e o nome do destino.

Regras aplicadas por ``proteger_contexto`` / ``proteger_percurso``:

* removem-se ``polilinha``, ``coord_origem`` e ``coord_destino`` e as ``lat``/``lon`` de todos os locais;
* o Instituto Piaget (local público) mantém o nome;
* a origem (GPS) passa a «Localização do utilizador» nos cenários «ir para o Piaget» e «regressar a
  casa»; o destino passa a «Casa do utilizador» em «regressar a casa» — salvo se a pergunta exigir
  a morada (``pergunta_exige_morada``) ou ``partilhar_morada=True``;
* o nome/morada ocultos (e o nome da rua sem o número) são apagados de qualquer texto: contexto,
  resultados de TODAS as ferramentas, erros, avisos e histórico (``proteger_saida``/``proteger_texto``);
* a instrução do primeiro/último passo a pé ou de carro junto de um local oculto é removida
  (costuma conter o nome da rua).

É uma proteção de **melhor esforço**: texto que o próprio utilizador escreve na pergunta, nomes de
ruas escritos de forma muito diferente (abreviaturas) e, no cenário «outro percurso» (em que o
utilizador escolhe os locais), os nomes dos locais seguem como estão — só se retiram coordenadas e moradas.
"""

from __future__ import annotations

import copy
import re
from typing import Any

from .geo import distancia_m
from .modelos import Cenario, Coordenada, Local, PedidoRota

RAIO_PIAGET_M = 150.0
ROTULO_CASA = "Casa do utilizador"
ROTULO_POSICAO = "Localização do utilizador"
_CHAVES_REMOVIDAS = {"polilinha", "coord_origem", "coord_destino", "paragem_origem_coord"}
_PASSOS_DE_ESTRADA = {"a_pe", "carro", "bicicleta"}

_RE_PEDE_MORADA = re.compile(
    r"\b(?:a\s+minha\s+(?:morada|rua|casa\s+fica)|minha\s+morada|morada\s+(?:de\s+)?(?:casa|guardada)|"
    r"endere[cç]o\s+(?:de\s+casa|guardado)|onde\s+(?:moro|vivo)|"
    r"em\s+que\s+rua\s+(?:moro|estou|vivo)|que\s+rua\s+(?:é\s+)?(?:a\s+)?minha)\b", re.IGNORECASE)


def pergunta_exige_morada(pergunta: str) -> bool:
    """True se a pergunta só se responde com a morada/rua do utilizador."""
    return bool(_RE_PEDE_MORADA.search(pergunta or ""))


def _perto_do_piaget(d: dict[str, Any], piaget: Local) -> bool:
    try:
        return distancia_m(Coordenada(d["lat"], d["lon"]), piaget.coordenada) <= RAIO_PIAGET_M
    except (KeyError, TypeError, ValueError):
        return False


class _Protetor:
    def __init__(self, pedido: PedidoRota, piaget: Local, partilhar_morada: bool):
        self.piaget = piaget
        self.partilhar = partilhar_morada
        self.ocultar_origem = pedido.cenario in (Cenario.IR_PARA_PIAGET, Cenario.REGRESSAR_CASA) and not partilhar_morada
        self.ocultar_destino = pedido.cenario == Cenario.REGRESSAR_CASA and not partilhar_morada
        self.origem = pedido.origem.to_dict()
        self.destino = pedido.destino.to_dict()
        # textos a apagar de qualquer string
        self.segredos: list[str] = []
        if self.ocultar_origem:
            self.segredos += self._textos(self.origem)
        if self.ocultar_destino:
            self.segredos += self._textos(self.destino)
        # mais longos primeiro (a morada completa antes do nome curto)
        self.segredos = sorted(set(self.segredos), key=len, reverse=True)

    @staticmethod
    def _textos(local: dict[str, Any]) -> list[str]:
        """Nome, morada, 1.º segmento da morada e esse segmento sem o número da porta («Rua das Flores»)."""
        brutos = [local.get("morada"), local.get("nome")]
        for b in list(brutos):
            if isinstance(b, str):
                brutos.append(b.split(",")[0])
        for b in list(brutos):
            if isinstance(b, str):
                brutos.append(re.sub(r"[\s,]*(?:n\.?\s*[ºo°]\.?\s*)?\d+[A-Za-z]?\s*$", "", b.strip()))
        return [t.strip() for t in brutos if isinstance(t, str) and len(t.strip()) >= 4]

    # -- locais ---------------------------------------------------------- #
    def _e_origem(self, d: dict[str, Any]) -> bool:
        return d.get("nome") == self.origem.get("nome") and d.get("lat") == self.origem.get("lat") \
            and d.get("lon") == self.origem.get("lon")

    def _e_destino(self, d: dict[str, Any]) -> bool:
        return d.get("nome") == self.destino.get("nome") and d.get("lat") == self.destino.get("lat") \
            and d.get("lon") == self.destino.get("lon")

    def local(self, d: dict[str, Any]) -> dict[str, Any]:
        if _perto_do_piaget(d, self.piaget):
            return {"nome": self.piaget.nome}
        if self.ocultar_origem and self._e_origem(d):
            return {"nome": ROTULO_POSICAO}
        if self.ocultar_destino and self._e_destino(d):
            return {"nome": ROTULO_CASA}
        # outro local (ex.: «Cacilhas» escrito pelo utilizador): só o nome, sem coordenadas nem morada
        return {"nome": d.get("nome")} if not self.partilhar else {"nome": d.get("nome"), "morada": d.get("morada")}

    # -- texto ----------------------------------------------------------- #
    def texto(self, s: str) -> str:
        for segredo in self.segredos:   # espaços e vírgulas flexíveis: «Rua das Flores, 12» ≈ «Rua das  Flores 12»
            padrao = r"[\s,]+".join(re.escape(parte) for parte in re.split(r"[\s,]+", segredo) if parte)
            s = re.sub(padrao, "[local oculto]", s, flags=re.IGNORECASE)
        return s

    def varrer(self, o: Any) -> Any:
        if isinstance(o, dict):
            return {k: self.varrer(v) for k, v in o.items() if k not in _CHAVES_REMOVIDAS}
        if isinstance(o, list):
            return [self.varrer(v) for v in o]
        if isinstance(o, str):
            return self.texto(o)
        return o

    # -- percurso -------------------------------------------------------- #
    def percurso(self, p: dict[str, Any]) -> dict[str, Any]:
        p = copy.deepcopy(p)
        origem_oculta = self.ocultar_origem and isinstance(p.get("origem"), dict) and self._e_origem(p["origem"])
        destino_oculto = self.ocultar_destino and isinstance(p.get("destino"), dict) and self._e_destino(p["destino"])
        for chave in ("origem", "destino"):
            if isinstance(p.get(chave), dict):
                p[chave] = self.local(p[chave])
        passos = p.get("passos") or []
        if passos:
            if origem_oculta and passos[0].get("modo") in _PASSOS_DE_ESTRADA:
                passos[0]["instrucao"] = None
            if destino_oculto and passos[-1].get("modo") in _PASSOS_DE_ESTRADA:
                passos[-1]["instrucao"] = None
        return self.varrer(p)


def proteger_percurso(p: dict[str, Any], pedido: PedidoRota, piaget: Local, partilhar_morada: bool = False) -> dict[str, Any]:
    """Cópia de ``Percurso.to_dict()`` sem dados pessoais desnecessários."""
    return _Protetor(pedido, piaget, partilhar_morada).percurso(p)


def proteger_contexto(ctx: dict[str, Any], pedido: PedidoRota, piaget: Local, partilhar_morada: bool = False) -> dict[str, Any]:
    """Cópia do contexto de ``construir_contexto`` sem dados pessoais desnecessários."""
    pr = _Protetor(pedido, piaget, partilhar_morada)
    out = copy.deepcopy(ctx)
    ped = out.get("pedido", {})
    for chave in ("origem", "destino"):
        if isinstance(ped.get(chave), dict):
            ped[chave] = pr.local(ped[chave])
    out["percursos"] = [pr.percurso(p) for p in out.get("percursos", [])]
    out["avisos_do_sistema"] = pr.varrer(out.get("avisos_do_sistema", []))
    out["recomendacoes"] = pr.varrer(out.get("recomendacoes", {}))
    return out


def proteger_saida(saida: Any, pedido: PedidoRota, piaget: Local, partilhar_morada: bool = False) -> Any:
    """Resultado (ou erro) de qualquer ferramenta: remove chaves proibidas e apaga os locais ocultos dos textos."""
    return _Protetor(pedido, piaget, partilhar_morada).varrer(saida)


def proteger_texto(texto: str, pedido: PedidoRota, piaget: Local, partilhar_morada: bool = False) -> str:
    """Apaga os locais ocultos de um texto livre (ex.: histórico da conversa)."""
    return _Protetor(pedido, piaget, partilhar_morada).texto(texto)
