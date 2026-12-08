"""Exceções do projeto. Todas herdam de ``ErroPiagetAI`` para a interface
poder apanhar um único tipo e mostrar uma mensagem amigável."""


class ErroPiagetAI(Exception):
    """Erro base do projeto."""

    #: Mensagem curta, em português, adequada para mostrar ao utilizador.
    @property
    def mensagem_utilizador(self) -> str:
        return str(self)


class ErroConfiguracao(ErroPiagetAI):
    """Falta uma chave/variável de ambiente ou a configuração é inválida."""


class ErroFonteExterna(ErroPiagetAI):
    """Uma API/fonte externa falhou (rede, HTTP != 2xx, resposta inesperada)."""

    def __init__(self, fonte: str, detalhe: str, status: int | None = None):
        self.fonte = fonte
        self.status = status
        super().__init__(f"[{fonte}] {detalhe}" + (f" (HTTP {status})" if status else ""))

    @property
    def mensagem_utilizador(self) -> str:
        return f"Não foi possível obter dados de {self.fonte} neste momento."


class ErroGeocodificacao(ErroPiagetAI):
    """Não foi possível converter uma morada em coordenadas (ou vice-versa)."""


class ErroLocalizacao(ErroPiagetAI):
    """Falta a localização do utilizador (GPS não autorizado, casa não guardada…)."""


class ErroSemPercurso(ErroPiagetAI):
    """Nenhuma fonte devolveu percursos para o pedido."""


class ErroAssistente(ErroPiagetAI):
    """O assistente de IA (Ollama, local) não conseguiu responder.

    ``motivo`` permite à interface decidir o que fazer sem conhecer o Ollama:
    ``sem_ligacao`` (Ollama não está a correr) · ``modelo_invalido`` (modelo não descarregado) ·
    ``modelo_sem_ferramentas`` · ``memoria_insuficiente`` · ``tempo_excedido`` · ``indisponivel`` ·
    ``pedido_invalido`` · ``resposta_invalida`` · ``limite_ferramentas`` · ``erro_api``.
    ``detalhe`` é para logs; ``mensagem_utilizador`` é para mostrar ao utilizador.
    """

    _MENSAGENS = {
        "sem_ligacao": "O Ollama não está a correr neste computador. Abra a aplicação Ollama (ou execute «ollama serve»).",
        "modelo_invalido": "O modelo de IA ainda não foi descarregado. Execute «ollama pull» com o modelo configurado em OLLAMA_MODEL.",
        "modelo_sem_ferramentas": "O modelo configurado não suporta ferramentas. Use um modelo com essa capacidade (ex.: qwen3:4b).",
        "memoria_insuficiente": "O computador não tem memória suficiente para este modelo. Use um modelo mais pequeno (ex.: qwen3:4b).",
        "tempo_excedido": "O modelo demorou demasiado a responder (o primeiro pedido carrega o modelo). Tente de novo.",
        "indisponivel": "O Ollama devolveu um erro interno.",
        "pedido_invalido": "O Ollama recusou o pedido.",
        "resposta_invalida": "A resposta da IA não pôde ser validada.",
        "limite_ferramentas": "A IA não conseguiu concluir a resposta a tempo.",
        "erro_api": "Ocorreu um erro ao contactar o Ollama.",
    }

    def __init__(self, motivo: str, detalhe: str = ""):
        self.motivo = motivo
        self.detalhe = detalhe
        #: se a IA já tinha atualizado os percursos antes de falhar, o novo ``ResultadoRotas``
        self.resultado = None
        super().__init__(f"[{motivo}] {detalhe}" if detalhe else f"[{motivo}]")

    @property
    def mensagem_utilizador(self) -> str:
        return self._MENSAGENS.get(self.motivo, self._MENSAGENS["erro_api"])
