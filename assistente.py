"""Assistente de viagens com IA **local** (Ollama) e ligação à interface. Grátis, sem chaves.

Para a interface (Fase 3) basta isto::

    from piaget_ai.assistente import Conversa, criar_assistente

    conversa = Conversa(criar_assistente(servico=servico, obter_posicao=...), resultado)
    resp = conversa.perguntar("Qual é o percurso mais rápido?")
    resp.texto                 # mostrar no chat
    resp.recomendacao          # destacar o percurso recomendado (resp.percurso_recomendado_id)
    resp.aviso                 # mostrar se não for None (ex.: Ollama desligado, a usar reserva)
    conversa.resultado         # já atualizado se a IA recalculou os percursos
    conversa.historico         # [{"role": "user"|"assistant", "content": ...}, ...]

Ninguém precisa de conhecer o Ollama: erros previsíveis são ``ErroAssistente`` e
``AssistenteComFallback`` passa a ``AssistenteSemIA`` quando a IA local falha.

Como funciona uma pergunta (``AssistenteOllama.responder``):
1. contexto JSON resumido dos percursos (com as recomendações já calculadas pelo sistema),
   **sem dados pessoais** (``privacidade.py``);
2. pedido a ``POST {OLLAMA_URL}/api/chat`` com as ferramentas (``tools``), sem *streaming*;
3. enquanto o modelo pedir ferramentas: valida argumentos → executa → devolve uma mensagem
   ``role="tool"`` (no máximo ``max_rondas`` rondas);
4. auditoria da resposta final (``auditar_resposta``); se houver valores inventados, 1 pedido de
   correção; se persistirem, usa-se a resposta determinística.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Callable

import requests

from .config import Configuracao, MODELO_OLLAMA_PADRAO, OLLAMA_URL_PADRAO
from .erros import ErroAssistente, ErroPiagetAI
from .ia import (ESQUEMAS_FERRAMENTAS, PROMPT_SISTEMA, AssistenteSemIA, AssistenteViagem, FerramentasViagem,
                 Recomendacao, RespostaIA, auditar_resposta, construir_contexto)
from .modelos import Local, ResultadoRotas
from .privacidade import (pergunta_exige_morada, proteger_contexto, proteger_percurso, proteger_saida,
                          proteger_texto)

log = logging.getLogger(__name__)

MAX_RONDAS = 6            # idas e voltas modelo ↔ ferramentas por pergunta
MAX_CHAMADAS = 12         # chamadas de ferramentas por pergunta
MAX_PERGUNTA = 1000       # caracteres
MAX_MENSAGEM_HISTORICO = 2000
MAX_HISTORICO = 12        # mensagens mais recentes que se enviam ao modelo

_RE_PENSAMENTO = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


# --------------------------------------------------------------------------- #
# Ferramentas: formato do Ollama e validação de argumentos
# --------------------------------------------------------------------------- #
def esquemas_ollama() -> list[dict[str, Any]]:
    """``ESQUEMAS_FERRAMENTAS`` no formato de ``tools`` do ``/api/chat`` (``type: function``)."""
    return [{"type": "function", "function": {
        "name": e["function"]["name"], "description": e["function"]["description"],
        "parameters": {**e["function"]["parameters"], "required": e["function"]["parameters"].get("required", [])},
    }} for e in ESQUEMAS_FERRAMENTAS]


_TIPOS = {"string": str, "number": (int, float), "integer": int, "boolean": bool}


def validar_argumentos(nome: str, argumentos: Any) -> tuple[dict[str, Any] | None, str | None]:
    """Valida ``argumentos`` (JSON em texto ou dict) contra o esquema. Devolve ``(args, None)`` ou ``(None, erro)``."""
    esquema = next((e["function"] for e in ESQUEMAS_FERRAMENTAS if e["function"]["name"] == nome), None)
    if esquema is None:
        return None, f"ferramenta desconhecida: {nome}"
    if argumentos is None:
        argumentos = {}
    if isinstance(argumentos, str):   # alguns modelos devolvem os argumentos como texto JSON
        try:
            argumentos = json.loads(argumentos) if argumentos.strip() else {}
        except ValueError:
            return None, "argumentos não são JSON válido"
    if not isinstance(argumentos, dict):
        return None, "argumentos têm de ser um objeto JSON"
    props = esquema["parameters"].get("properties", {})
    extra = set(argumentos) - set(props)
    if extra:
        return None, f"argumentos não permitidos: {sorted(extra)}"
    for obrig in esquema["parameters"].get("required", []):
        if obrig not in argumentos:
            return None, f"falta o argumento obrigatório «{obrig}»"
    for chave, valor in argumentos.items():
        regra = props[chave]
        tipo = _TIPOS.get(regra.get("type"))
        if tipo and (not isinstance(valor, tipo) or (isinstance(valor, bool) and regra["type"] != "boolean")):
            return None, f"«{chave}» deve ser do tipo {regra['type']}"
        if "enum" in regra and valor not in regra["enum"]:
            return None, f"«{chave}» deve ser um de {regra['enum']}"
    return argumentos, None


def _historico_valido(historico: list[dict[str, str]] | None) -> list[dict[str, str]]:
    """Só ``user``/``assistant`` com texto (ignora ``system``/``tool`` que alguém tente injetar)."""
    out = []
    for m in historico or []:
        if isinstance(m, dict) and m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str) \
                and m["content"].strip():
            out.append({"role": m["role"], "content": m["content"][:MAX_MENSAGEM_HISTORICO]})
    return out[-MAX_HISTORICO:]


def _limpar_texto(texto: Any) -> str:
    """Remove raciocínio interno, incluindo respostas Qwen com etiquetas think incompletas."""
    texto = texto if isinstance(texto, str) else ""
    texto = _RE_PENSAMENTO.sub("", texto)
    # Algumas versões deixam escapar apenas a etiqueta de fecho no campo content.
    # Tudo o que vem antes dessa etiqueta é raciocínio interno, não resposta final.
    if "</think>" in texto.lower():
        pos = texto.lower().rfind("</think>")
        texto = texto[pos + len("</think>"):]
    # Se o modelo começou um bloco de pensamento mas não o fechou, descarta-o todo.
    inicio = re.search(r"<think\b", texto, re.IGNORECASE)
    if inicio:
        texto = texto[:inicio.start()]
    return texto.strip()


def _chamada_em_texto(texto: str) -> dict[str, Any] | None:
    """Alguns modelos pequenos escrevem a chamada como JSON no texto em vez de usar ``tool_calls``."""
    t = texto.strip()
    if not (t.startswith("{") and t.endswith("}")):
        return None
    try:
        obj = json.loads(t)
    except ValueError:
        return None
    nomes = {e["function"]["name"] for e in ESQUEMAS_FERRAMENTAS}
    if isinstance(obj, dict) and obj.get("name") in nomes:
        return {"function": {"name": obj["name"], "arguments": obj.get("arguments", obj.get("parameters", {}))}}
    return None


# --------------------------------------------------------------------------- #
# Assistente Ollama
# --------------------------------------------------------------------------- #
class AssistenteOllama:
    """``AssistenteViagem`` com um modelo local via Ollama. Levanta ``ErroAssistente`` se falhar.

    :param atualizar: ``(resultado_atual) -> novo_resultado``; ativa a ferramenta ``atualizar_percursos``.
    :param sessao: objeto com ``request(metodo, url, **kw)`` (``requests.Session``); permite testar sem Ollama.
    :param piaget: local público do destino (não é tratado como dado pessoal).
    :param pensar: ``think`` do Ollama. ``False`` (omissão) = respostas rápidas; ``True`` = mais raciocínio, mais lento.
    :param partilhar_morada: se True, não se oculta a morada/rua do utilizador (por omissão só é
        enviada quando a pergunta a exige).
    """

    def __init__(self, modelo: str = MODELO_OLLAMA_PADRAO, url: str = OLLAMA_URL_PADRAO, *,
                 atualizar: Callable[[ResultadoRotas], ResultadoRotas] | None = None,
                 sessao: Any = None, piaget: Local | None = None, timeout_s: float = 180.0,
                 num_ctx: int = 8192, manter_vivo: str = "10m", max_rondas: int = MAX_RONDAS,
                 temperatura: float = 0.2, pensar: bool = False, incluir_passos: bool = False,
                 partilhar_morada: bool = False):
        self.modelo = modelo or MODELO_OLLAMA_PADRAO
        self.url = (url or OLLAMA_URL_PADRAO).rstrip("/")
        self._sessao = sessao or requests.Session()
        self._atualizar = atualizar
        self._piaget = piaget or Configuracao().piaget
        self._timeout_s = timeout_s
        self.num_ctx = num_ctx
        self.manter_vivo = manter_vivo
        self.max_rondas = max_rondas
        self.temperatura = temperatura
        self.pensar = pensar
        self.incluir_passos = incluir_passos
        self.partilhar_morada = partilhar_morada

    def __repr__(self) -> str:
        return f"AssistenteOllama(modelo={self.modelo!r}, url={self.url!r})"

    # -- diagnóstico ------------------------------------------------------ #
    def verificar(self) -> tuple[bool, str]:
        """``(ok, mensagem)``: o Ollama responde e o modelo está descarregado? (não gasta nada)."""
        try:
            r = self._sessao.request("GET", f"{self.url}/api/tags", timeout=5)
            nomes = [m.get("name", "") for m in (r.json() or {}).get("models", [])]
        except requests.RequestException:
            return False, ErroAssistente("sem_ligacao").mensagem_utilizador
        except (ValueError, AttributeError):
            return False, f"Resposta inesperada de {self.url}/api/tags (é mesmo o Ollama?)."
        if self.modelo in nomes or f"{self.modelo}:latest" in nomes:
            return True, f"Ollama a correr; modelo «{self.modelo}» disponível."
        return False, f"Ollama a correr, mas falta o modelo: execute «ollama pull {self.modelo}»."

    # -- API pública ---------------------------------------------------- #
    def responder(self, pergunta: str, resultado: ResultadoRotas,
                  historico: list[dict[str, str]] | None = None) -> RespostaIA:
        pergunta = (pergunta or "").strip()
        if not pergunta:
            return RespostaIA("Escreve a tua pergunta sobre o percurso.", origem="ollama")
        if len(pergunta) > MAX_PERGUNTA:
            return RespostaIA(f"A pergunta é demasiado longa (máximo {MAX_PERGUNTA} caracteres).", origem="ollama")
        historico = _historico_valido(historico)

        estado = {"resultado": resultado}
        ferramentas = FerramentasViagem(resultado, atualizar=self._atualizador(estado) if self._atualizar else None)
        partilhar = self.partilhar_morada or pergunta_exige_morada(pergunta)
        contexto = proteger_contexto(construir_contexto(resultado, incluir_passos=self.incluir_passos),
                                     resultado.pedido, self._piaget, partilhar)
        if not partilhar:   # uma morada partilhada num turno anterior não deve voltar a sair
            historico = [{**m, "content": proteger_texto(m["content"], resultado.pedido, self._piaget, False)}
                         for m in historico]
        mensagens: list[dict[str, Any]] = [
            # uma só mensagem de sistema: alguns modelos só usam a primeira
            {"role": "system", "content": PROMPT_SISTEMA + "\n\nCONTEXTO (JSON, única fonte de factos):\n"
                                           + json.dumps(contexto, ensure_ascii=False)},
            *historico,
            {"role": "user", "content": pergunta},
        ]
        usadas: list[str] = []
        recomendacao: list[Recomendacao] = []
        orcamento = {"rondas": 0, "chamadas": 0}   # partilhado com a eventual ronda de correção
        try:
            texto = self._ciclo(mensagens, ferramentas, partilhar, usadas, recomendacao, orcamento)
        except ErroAssistente as exc:
            if ferramentas.resultado is not resultado:   # a IA já tinha atualizado os percursos
                exc.resultado = ferramentas.resultado
            raise

        # auditoria anti-invenção (contra os dados completos e atuais, incluindo passos)
        permitido = " ".join([pergunta] + [m["content"] for m in historico if m["role"] == "user"])
        suspeitos = auditar_resposta(texto, construir_contexto(ferramentas.resultado), permitido)
        if suspeitos:
            log.warning("Resposta da IA com valores não verificáveis: %s", suspeitos)
            mensagens += [{"role": "assistant", "content": texto},
                          {"role": "user", "content": "Estes valores não existem nos dados: " + ", ".join(suspeitos)
                           + ". Reescreve a resposta usando apenas valores dos dados (ou diz que não estão disponíveis)."}]
            try:
                texto = self._ciclo(mensagens, ferramentas, partilhar, usadas, recomendacao, orcamento)
                suspeitos = auditar_resposta(texto, construir_contexto(ferramentas.resultado), permitido)
            except ErroAssistente as exc:   # a correção falhou: não se mostra a resposta suspeita
                log.warning("Falha na ronda de correção: %s", exc.detalhe or exc.motivo)

        novo = ferramentas.resultado if ferramentas.resultado is not resultado else None
        if suspeitos:
            base = AssistenteSemIA().responder(pergunta, ferramentas.resultado, historico)
            return RespostaIA(base.texto, suspeitos, "sem_ia",
                              "A resposta da IA continha valores que não constam dos dados e foi substituída "
                              "por uma resposta simples.", base.recomendacao, usadas, novo)
        return RespostaIA(texto, [], "ollama", None, recomendacao[-1] if recomendacao else None, usadas, novo)

    # -- ciclo de function calling --------------------------------------- #
    def _ciclo(self, mensagens: list[dict[str, Any]], ferramentas: FerramentasViagem, partilhar: bool,
               usadas: list[str], recomendacao: list[Recomendacao], orcamento: dict[str, int]) -> str:
        while orcamento["rondas"] < self.max_rondas:
            orcamento["rondas"] += 1
            resp = self._pedir(mensagens)
            msg = resp.get("message") or {}
            texto = _limpar_texto(msg.get("content"))
            chamadas = msg.get("tool_calls") or []
            if not chamadas and (alt := _chamada_em_texto(texto)):
                chamadas, texto = [alt], ""
            if not chamadas:
                if resp.get("done_reason") == "length":
                    raise ErroAssistente("resposta_invalida", "resposta cortada (limite de tokens/contexto)")
                if not texto:
                    raise ErroAssistente("resposta_invalida", "resposta sem texto")
                return texto
            mensagens.append({"role": "assistant", "content": texto, "tool_calls": chamadas})
            for chamada in chamadas:
                orcamento["chamadas"] += 1
                if orcamento["chamadas"] > MAX_CHAMADAS:
                    raise ErroAssistente("limite_ferramentas", "demasiadas chamadas de ferramentas")
                f = chamada.get("function") or {}
                nome = f.get("name", "") if isinstance(f.get("name", ""), str) else ""
                saida = self._executar(ferramentas, nome, f.get("arguments"), partilhar, usadas, recomendacao)
                mensagens.append({"role": "tool", "tool_name": nome, "content": json.dumps(saida, ensure_ascii=False)})
        raise ErroAssistente("limite_ferramentas", f"mais de {self.max_rondas} rondas")

    def _executar(self, ferramentas: FerramentasViagem, nome: str, argumentos: Any, partilhar: bool,
                  usadas: list[str], recomendacao: list[Recomendacao]) -> dict[str, Any]:
        pedido_antes = ferramentas.resultado.pedido
        args, erro = validar_argumentos(nome, argumentos)
        if erro:
            return {"erro": erro}
        usadas.append(nome)
        resultado_antes = ferramentas.resultado
        try:
            saida = ferramentas.executar(nome, args)
        except ErroPiagetAI as exc:
            saida = {"erro": f"não foi possível executar «{nome}»: {exc.mensagem_utilizador}"}
        except Exception as exc:   # uma ferramenta com bug não pode matar a conversa
            log.exception("Falha na ferramenta %s", nome)
            saida = {"erro": f"falha inesperada ({exc.__class__.__name__})"}
        if ferramentas.resultado is not resultado_antes:   # percursos atualizados: recomendações antigas deixam de valer
            recomendacao.clear()
        elif nome == "recomendar_percurso" and "criterio" in saida:
            recomendacao.append(Recomendacao(saida["criterio"], saida.get("percurso_id"),
                                             saida.get("motivos", []), saida.get("limitacoes", [])))
        pedido = ferramentas.resultado.pedido
        if "origem" in saida and "passos" in saida:   # detalhe_percurso
            return proteger_percurso(saida, pedido, self._piaget, partilhar)
        # erros e avisos também podem conter a morada: tudo o que sai passa pelo filtro
        return proteger_saida(proteger_saida(saida, pedido_antes, self._piaget, partilhar), pedido, self._piaget, partilhar)

    def _atualizador(self, estado: dict[str, ResultadoRotas]) -> Callable[[Any, Any], ResultadoRotas]:
        def atualizar(_lat: Any, _lon: Any) -> ResultadoRotas:
            estado["resultado"] = self._atualizar(estado["resultado"])  # type: ignore[misc]
            return estado["resultado"]
        return atualizar

    # -- Ollama ------------------------------------------------------------ #
    def _pedir(self, mensagens: list[dict[str, Any]]) -> dict[str, Any]:
        corpo: dict[str, Any] = {
            "model": self.modelo, "messages": mensagens, "tools": esquemas_ollama(), "stream": False,
            "think": self.pensar, "keep_alive": self.manter_vivo,
            "options": {"temperature": self.temperatura, "num_ctx": self.num_ctx},
        }
        for _ in range(2):
            try:
                r = self._sessao.request("POST", f"{self.url}/api/chat", json=corpo, timeout=self._timeout_s)
            except requests.Timeout as exc:
                raise ErroAssistente("tempo_excedido", exc.__class__.__name__) from exc
            except requests.ConnectionError as exc:
                raise ErroAssistente("sem_ligacao", exc.__class__.__name__) from exc
            except requests.RequestException as exc:
                raise ErroAssistente("erro_api", exc.__class__.__name__) from exc
            if r.status_code < 400:
                try:
                    dados = r.json()
                except ValueError as exc:
                    raise ErroAssistente("resposta_invalida", "resposta do Ollama não é JSON") from exc
                if not isinstance(dados, dict):
                    raise ErroAssistente("resposta_invalida", "resposta do Ollama inesperada")
                return dados
            erro = self._erro_http(r)
            if erro.motivo == "pedido_invalido" and "think" in erro.detalhe.lower() and "think" in corpo:
                corpo.pop("think")      # este modelo não aceita o parâmetro: repete sem ele
                continue
            raise erro
        raise ErroAssistente("pedido_invalido")

    @staticmethod
    def _erro_http(r: Any) -> ErroAssistente:
        try:
            msg = str((r.json() or {}).get("error", ""))
        except (ValueError, AttributeError):
            msg = str(getattr(r, "text", ""))
        msg, baixo = msg[:300], msg.lower()
        if r.status_code == 404 or "not found" in baixo and "model" in baixo:
            return ErroAssistente("modelo_invalido", msg)
        if "does not support tools" in baixo or "support tool" in baixo:
            return ErroAssistente("modelo_sem_ferramentas", msg)
        if "memory" in baixo or "out of memory" in baixo:
            return ErroAssistente("memoria_insuficiente", msg)
        if r.status_code >= 500:
            return ErroAssistente("indisponivel", msg)
        return ErroAssistente("pedido_invalido", msg)


# --------------------------------------------------------------------------- #
# Reserva, conversa e fábrica
# --------------------------------------------------------------------------- #
class AssistenteComFallback:
    """Tenta o assistente principal; se falhar (Ollama desligado, memória…) responde com a reserva e põe ``aviso``."""

    def __init__(self, principal: AssistenteViagem, reserva: AssistenteViagem | None = None):
        self.principal = principal
        self.reserva = reserva or AssistenteSemIA()

    def responder(self, pergunta: str, resultado: ResultadoRotas,
                  historico: list[dict[str, str]] | None = None) -> RespostaIA:
        novo = None
        try:
            return self.principal.responder(pergunta, resultado, historico)
        except ErroPiagetAI as exc:
            aviso = exc.mensagem_utilizador
            log.warning("IA indisponível, a usar reserva: %s", getattr(exc, "detalhe", "") or str(exc))
            novo = getattr(exc, "resultado", None)
            if novo is not None:
                resultado = novo
        except Exception:   # bug inesperado: a app continua a funcionar
            log.exception("Erro inesperado no assistente de IA")
            aviso = ErroAssistente("erro_api").mensagem_utilizador
        resp = self.reserva.responder(pergunta, resultado, historico)
        resp.origem = "sem_ia"
        resp.aviso = f"{aviso} Resposta simples, sem IA."
        if novo is not None:
            resp.resultado = novo
        return resp


class Conversa:
    """Guarda o histórico (só em memória) e o resultado atual. É o que a interface deve usar."""

    def __init__(self, assistente: AssistenteViagem, resultado: ResultadoRotas):
        self.assistente = assistente
        self.resultado = resultado
        self.historico: list[dict[str, str]] = []

    def perguntar(self, texto: str) -> RespostaIA:
        resp = self.assistente.responder(texto, self.resultado, list(self.historico))
        if 0 < len(texto.strip()) <= MAX_PERGUNTA:
            self.historico += [{"role": "user", "content": texto.strip()},
                               {"role": "assistant", "content": resp.texto}]
            self.historico = self.historico[-2 * MAX_HISTORICO:]
        if resp.resultado is not None:
            self.resultado = resp.resultado
        return resp

    def novo_resultado(self, resultado: ResultadoRotas) -> None:
        """Chamar quando a interface recalcula os percursos por si (o histórico mantém-se)."""
        self.resultado = resultado

    def limpar(self) -> None:
        self.historico.clear()


def criar_assistente(config: Configuracao | None = None, servico: Any = None,
                     obter_posicao: Callable[[], tuple[float, float] | None] | None = None,
                     partilhar_morada: bool = False) -> AssistenteViagem:
    """Monta o assistente: Ollama local com reserva ``AssistenteSemIA`` (nunca precisa de chaves).

    :param servico: ``ServicoRotas``; ativa a ferramenta «atualizar percursos».
    :param obter_posicao: devolve ``(lat, lon)`` atuais do utilizador (GPS da interface) ou ``None``;
        se não existir, recalcula-se a partir da origem do pedido anterior.
    """
    cfg = config or Configuracao.carregar()

    def recalcular(res: ResultadoRotas) -> ResultadoRotas:
        pos = obter_posicao() if obter_posicao else None
        return servico.atualizar_posicao(res, pos if pos else res.pedido.origem)

    principal = AssistenteOllama(cfg.ollama_modelo, cfg.ollama_url,
                                 atualizar=recalcular if servico is not None else None,
                                 piaget=cfg.piaget, timeout_s=cfg.ollama_timeout_s, num_ctx=cfg.ollama_num_ctx,
                                 manter_vivo=cfg.ollama_manter_vivo, partilhar_morada=partilhar_morada)
    return AssistenteComFallback(principal, AssistenteSemIA())
