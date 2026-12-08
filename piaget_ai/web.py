"""Interface web (Fase 3): um servidor Flask local + uma página única (``static/index.html``).

A interface **não calcula nada**: chama ``ServicoRotas`` e desenha ``ResultadoRotas.to_dict()``.
O chat usa ``Conversa`` (Ollama local, com reserva sem IA). Tudo corre no computador do utilizador.

    python main.py web                # http://127.0.0.1:8000
    python main.py web --demo         # dados de exemplo (não precisa de internet nem do Ollama)

API (JSON):
    GET  /api/estado        Piaget, casa guardada, modelo de IA
    POST /api/rotas         {cenario: piaget|casa|outro, lat, lon, de, para, modos}
    POST /api/casa          {morada}
    POST /api/chat          {texto}
    POST /api/chat/limpar
"""

from __future__ import annotations

import logging
import math
import secrets
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable

from flask import Flask, jsonify, make_response, request, send_from_directory

from . import __version__
from .assistente import MAX_PERGUNTA, Conversa, criar_assistente
from .config import Configuracao
from .erros import ErroGeocodificacao, ErroLocalizacao, ErroPiagetAI
from .modelos import Modo, ResultadoRotas
from .rotas import MODOS_PADRAO, ServicoRotas

log = logging.getLogger(__name__)

PASTA_ESTATICA = Path(__file__).resolve().parent / "static"
MAX_SESSOES = 50
COOKIE = "piaget_sid"
HOSTS_LOCAIS = frozenset({"localhost", "127.0.0.1", "[::1]"})

_MODOS = {"tp": Modo.TRANSPORTE_PUBLICO, "carro": Modo.CARRO, "pe": Modo.A_PE, "bicicleta": Modo.BICICLETA}
_CENARIOS = ("piaget", "casa", "outro")

# Content-Security-Policy: a página só carrega scripts próprios e o Leaflet (opcional) do unpkg;
# os mosaicos do mapa vêm do OpenStreetMap. Tudo o resto é bloqueado.
CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' https://unpkg.com; "
    "style-src 'self' 'unsafe-inline' https://unpkg.com; "
    "img-src 'self' data: https://tile.openstreetmap.org https://*.tile.openstreetmap.org https://unpkg.com; "
    "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
)


class ErroPedido(ErroPiagetAI):
    """Pedido da interface mal formado (devolve HTTP 400 com mensagem em português)."""


class Sessao:
    """Estado de um utilizador: último resultado, conversa e posição GPS."""

    def __init__(self) -> None:
        self.conversa: Conversa | None = None
        self.posicao: tuple[float, float] | None = None
        self.trinco = threading.Lock()   # um cálculo/pergunta de cada vez por utilizador


class Sessoes:
    """Sessões em memória, identificadas por um cookie aleatório (limitadas a ``MAX_SESSOES``)."""

    def __init__(self, maximo: int = MAX_SESSOES) -> None:
        self._max = maximo
        self._dados: OrderedDict[str, Sessao] = OrderedDict()
        self._trinco = threading.Lock()

    def obter(self, sid: str | None) -> tuple[str, Sessao]:
        with self._trinco:
            if sid and sid in self._dados:
                self._dados.move_to_end(sid)
                return sid, self._dados[sid]
            novo = secrets.token_urlsafe(24)
            self._dados[novo] = Sessao()
            while len(self._dados) > self._max:
                self._dados.popitem(last=False)
            return novo, self._dados[novo]


# --------------------------------------------------------------------------- #
# Validação de pedidos
# --------------------------------------------------------------------------- #
def _corpo() -> dict[str, Any]:
    dados = request.get_json(silent=True)
    if not isinstance(dados, dict):
        raise ErroPedido("Pedido inválido: esperava-se JSON.")
    return dados


def _texto(dados: dict[str, Any], campo: str, *, obrigatorio: bool = False, maximo: int = 300) -> str | None:
    valor = dados.get(campo)
    if valor is None or (isinstance(valor, str) and not valor.strip()):
        if obrigatorio:
            raise ErroPedido(f"Falta preencher «{campo}».")
        return None
    if not isinstance(valor, str):
        raise ErroPedido(f"O campo «{campo}» deve ser texto.")
    valor = " ".join(valor.split())
    if len(valor) > maximo:
        raise ErroPedido(f"O campo «{campo}» é demasiado longo (máximo {maximo} caracteres).")
    return valor


def _gps(dados: dict[str, Any]) -> tuple[float, float] | None:
    lat, lon = dados.get("lat"), dados.get("lon")
    if lat is None and lon is None:
        return None
    if isinstance(lat, bool) or isinstance(lon, bool) or not isinstance(lat, (int, float)) \
            or not isinstance(lon, (int, float)):
        raise ErroPedido("Coordenadas GPS inválidas.")
    if not (math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
        raise ErroPedido("Coordenadas GPS fora do intervalo válido.")
    return float(lat), float(lon)


def _modos(dados: dict[str, Any]) -> tuple[Modo, ...]:
    bruto = dados.get("modos")
    if bruto in (None, []):
        return MODOS_PADRAO
    if not isinstance(bruto, list) or not all(isinstance(m, str) for m in bruto):
        raise ErroPedido("«modos» deve ser uma lista de textos.")
    desconhecidos = [m for m in bruto if m not in _MODOS]
    if desconhecidos:
        raise ErroPedido(f"Modo inválido: {', '.join(desconhecidos)}. Use: {', '.join(_MODOS)}.")
    return tuple(dict.fromkeys(_MODOS[m] for m in bruto))


# --------------------------------------------------------------------------- #
# Aplicação
# --------------------------------------------------------------------------- #
AssistenteFactory = Callable[[Sessao], Any]


def criar_app(
    servico: ServicoRotas | None = None,
    config: Configuracao | None = None,
    assistente_factory: AssistenteFactory | None = None,
    hosts_permitidos: frozenset[str] | None = HOSTS_LOCAIS,
    demo: bool = False,
) -> Flask:
    """Cria a aplicação Flask.

    :param servico: ``ServicoRotas`` (por omissão ``ServicoRotas.criar()``).
    :param assistente_factory: ``f(sessao) -> AssistenteViagem``; por omissão ``criar_assistente``
        (Ollama com reserva sem IA).
    :param hosts_permitidos: cabeçalhos ``Host`` aceites (protege contra *DNS rebinding*);
        ``None`` desativa a verificação (ex.: ao expor na rede local).
    :param demo: mostra a faixa «modo demonstração» na página.
    """
    cfg = config or (getattr(servico, "config", None)) or Configuracao.carregar()
    servico = servico or ServicoRotas.criar(cfg)
    sessoes = Sessoes()

    def novo_assistente(sessao: Sessao) -> Any:
        if assistente_factory is not None:
            return assistente_factory(sessao)
        return criar_assistente(cfg, servico=servico, obter_posicao=lambda: sessao.posicao)

    app = Flask(__name__, static_folder=None)
    app.json.ensure_ascii = False
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024

    # ---- segurança e sessão ------------------------------------------------ #
    @app.before_request
    def _verificar_host():
        if hosts_permitidos is not None:
            host = request.host.rsplit(":", 1)[0] if not request.host.endswith("]") else request.host
            if host.lower() not in hosts_permitidos:
                return jsonify(erro="Pedido recusado (Host não permitido)."), 400
        return None

    def sessao_atual() -> Sessao:
        sid, sessao = sessoes.obter(request.cookies.get(COOKIE))
        request.environ["piaget.sid"] = sid
        return sessao

    @app.after_request
    def _cabecalhos(resp):
        resp.headers.setdefault("Content-Security-Policy", CSP)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")  # o OSM exige Referer nos mosaicos
        resp.headers.setdefault("Cache-Control", "no-store")
        sid = request.environ.get("piaget.sid")
        if sid and request.cookies.get(COOKIE) != sid:
            resp.set_cookie(COOKIE, sid, httponly=True, samesite="Strict", max_age=7 * 24 * 3600)
        return resp

    # ---- erros -------------------------------------------------------------- #
    @app.errorhandler(ErroPedido)
    def _erro_pedido(exc: ErroPedido):
        return jsonify(erro=exc.mensagem_utilizador), 400

    @app.errorhandler(ErroPiagetAI)
    def _erro_projeto(exc: ErroPiagetAI):
        log.warning("Erro: %s", exc)
        corrigivel = isinstance(exc, (ErroLocalizacao, ErroGeocodificacao))
        return jsonify(erro=exc.mensagem_utilizador), (422 if corrigivel else 502)

    @app.errorhandler(413)
    def _grande(_exc):
        return jsonify(erro="Pedido demasiado grande."), 413

    @app.errorhandler(404)
    def _nao_encontrado(_exc):
        return jsonify(erro="Não encontrado."), 404

    @app.errorhandler(405)
    def _metodo(_exc):
        return jsonify(erro="Método não permitido."), 405

    @app.errorhandler(Exception)
    def _inesperado(exc: Exception):
        log.exception("Erro inesperado")
        return jsonify(erro="Algo correu mal do meu lado. Tenta outra vez dentro de instantes."), 500

    # ---- páginas ------------------------------------------------------------ #
    @app.get("/")
    def pagina():
        return send_from_directory(PASTA_ESTATICA, "index.html", max_age=0)

    @app.get("/api/saude")
    def saude():
        return jsonify(ok=True, versao=__version__)

    @app.get("/api/estado")
    def estado():
        sessao_atual()
        try:
            casa = servico.localizador.casa().to_dict() if servico.localizador else None  # type: ignore[union-attr]
        except ErroLocalizacao:
            casa = None
        return jsonify(
            versao=__version__, piaget=cfg.piaget.to_dict(), casa=casa,
            ia={"modelo": cfg.ollama_modelo}, demo=demo,
            modos=list(_MODOS),
        )

    # ---- rotas -------------------------------------------------------------- #
    @app.post("/api/rotas")
    def rotas():
        dados = _corpo()
        cenario = dados.get("cenario")
        if cenario not in _CENARIOS:
            raise ErroPedido(f"«cenario» deve ser um de: {', '.join(_CENARIOS)}.")
        modos = _modos(dados)
        gps = _gps(dados)
        sessao = sessao_atual()

        with sessao.trinco:
            if cenario == "piaget":
                if gps is not None:
                    origem: Any = servico.localizador.de_gps(*gps)  # type: ignore[union-attr]
                else:
                    origem = _texto(dados, "de")
                    if origem is None:
                        raise ErroPedido("Diz-me de onde sais: usa a tua localização ou escreve uma morada.")
                resultado = servico.ir_para_piaget(origem, modos=modos)
            elif cenario == "casa":
                resultado = servico.regressar_a_casa(modos=modos)
            else:
                de, para = _texto(dados, "de", obrigatorio=True), _texto(dados, "para", obrigatorio=True)
                resultado = servico.outro_percurso(de, para, modos=modos)  # type: ignore[arg-type]

            if gps is not None:
                sessao.posicao = gps
            sessao.conversa = Conversa(novo_assistente(sessao), resultado)
        return jsonify(resultado=resultado.to_dict())

    @app.post("/api/casa")
    def casa():
        morada = _texto(_corpo(), "morada", obrigatorio=True)
        if servico.localizador is None:
            raise ErroLocalizacao("Sem localizador configurado.")
        local = servico.localizador.definir_casa(morada)  # type: ignore[arg-type]
        return jsonify(casa=local.to_dict())

    # ---- chat --------------------------------------------------------------- #
    @app.post("/api/chat")
    def chat():
        texto = _texto(_corpo(), "texto", obrigatorio=True, maximo=MAX_PERGUNTA)
        sessao = sessao_atual()
        if sessao.conversa is None:
            return jsonify(erro="Calcula primeiro um percurso para podermos falar sobre ele."), 409
        with sessao.trinco:
            resp = sessao.conversa.perguntar(texto)  # type: ignore[arg-type]
        return jsonify(resposta=resp.to_dict())

    @app.post("/api/chat/limpar")
    def chat_limpar():
        sessao = sessao_atual()
        if sessao.conversa is not None:
            with sessao.trinco:
                sessao.conversa.limpar()
        return jsonify(ok=True)

    return app


def executar(host: str = "127.0.0.1", porta: int = 8000, demo: bool = False) -> None:
    """Arranca o servidor (desenvolvimento/uso pessoal; para vários utilizadores use um servidor WSGI)."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    local = host in ("127.0.0.1", "localhost", "::1")
    if demo:
        from .web_demo import criar_app_demo
        app = criar_app_demo(hosts_permitidos=HOSTS_LOCAIS if local else None)
    else:
        app = criar_app(hosts_permitidos=HOSTS_LOCAIS if local else None)
    if not local:
        print("⚠️  A escutar fora do localhost: qualquer pessoa na rede pode usar esta aplicação.")
    print(f"Piaget AI{' (demonstração)' if demo else ''}: abra http://{host}:{porta} no navegador (Ctrl+C para sair)")
    app.run(host=host, port=porta, threaded=True, debug=False)


if __name__ == "__main__":  # python -m piaget_ai.web
    executar()
