"""Exemplo de utilização (precisa de internet para rotas; o Ollama é opcional).

    python exemplos/exemplo_uso.py
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from piaget_ai import Modo, ServicoRotas                      # noqa: E402
from piaget_ai.erros import ErroPiagetAI                       # noqa: E402
from piaget_ai.formatar import texto_resultado                 # noqa: E402
from piaget_ai import Conversa, criar_assistente               # noqa: E402
from piaget_ai.ia import construir_contexto                    # noqa: E402

servico = ServicoRotas.criar()   # lê o .env; tudo gratuito e sem chaves

try:
    # A) «GPS» – na app final estas coordenadas vêm do navegador/telemóvel
    origem = servico.localizador.de_gps(38.7412, -9.1663)
    resultado = servico.ir_para_piaget(origem, modos=[Modo.TRANSPORTE_PUBLICO, Modo.CARRO, Modo.A_PE])
    print(texto_resultado(resultado))

    # Dados estruturados para a interface (Fase 3) e para a IA (Fase 2)
    print(json.dumps(resultado.to_dict(), ensure_ascii=False)[:400], "...")
    contexto = construir_contexto(resultado)
    print("\nContexto para a IA:", list(contexto))

    # Chat: usa o Ollama local se estiver a correr; senão (ou se falhar) responde sem IA
    conversa = Conversa(criar_assistente(servico=servico), resultado)
    for pergunta in ("Qual é a maneira mais rápida de chegar ao Piaget?", "E o mais barato?"):
        resp = conversa.perguntar(pergunta)
        print(f"\n> {pergunta}\n{resp.texto}" + (f"\n(aviso: {resp.aviso})" if resp.aviso else ""))

    # B) Regressar a casa (depois de guardar a morada)
    # servico.localizador.definir_casa("Rua ..., Seixal")
    # print(texto_resultado(servico.regressar_a_casa()))
except ErroPiagetAI as exc:
    print("Erro:", exc.mensagem_utilizador)
