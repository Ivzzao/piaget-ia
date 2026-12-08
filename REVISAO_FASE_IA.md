# Revisão técnica da Fase 2 — Inteligência Artificial

## Resultado da análise do código

A versão recebida já contém uma integração funcional em termos de arquitetura:
- `piaget_ai/assistente.py`: cliente Ollama (`/api/chat`), gestão de ferramentas, histórico de conversa e fallback.
- `piaget_ai/ia.py`: contexto estruturado dos percursos, instruções do modelo, recomendações determinísticas e auditoria de valores.
- `piaget_ai/privacidade.py`: filtragem de informação pessoal antes de enviar contexto, histórico e resultados de ferramentas ao modelo.
- `main.py`: comando `chat` que calcula primeiro os percursos e depois abre a conversa sobre esses resultados.

## Correção aplicada nesta revisão

- Adicionada a dependência `tzdata>=2024.1` ao `requirements.txt`. O projeto usa `zoneinfo.ZoneInfo("Europe/Lisbon")`; no Windows, a base de dados de fusos horários pode não estar disponível sem este pacote.
- Atualizada a documentação de instalação com comandos PowerShell usando `py`, para ambientes Windows em que `python` não está no PATH.

## Testes

- Testes automatizados: **196 passaram** nesta revisão.
- Os testes da integração HTTP com o Ollama usam respostas simuladas (mocks). Validam o comportamento do código, mas não comprovam por si só a qualidade das respostas do modelo real.
- Não foi possível executar neste ambiente uma sessão real com o Ollama do computador do utilizador, nem confirmar a qualidade/velocidade do `qwen3:4b` na RTX 3050.
- A ligação real a OSRM e Carris Metropolitana foi previamente verificada pelo utilizador através de `py main.py diagnostico`; essa verificação não foi repetida nesta revisão.

## Validação manual ainda necessária no computador do utilizador

Na pasta que contém `main.py`, executar:

```powershell
py -m pip install -r requirements.txt
py main.py diagnostico
py main.py chat --de "Terminal Rodoviário de Sete Rios"
```

No chat, testar:
1. «Qual é a opção mais rápida?»
2. «Quero evitar andar muito a pé. O que recomendas?»
3. «Compara as duas melhores opções.»
4. «Qual é a opção mais económica?» — se não houver preços reais, o assistente deve dizer que não consegue determinar isso.

Confirmar que:
- O assistente responde em português de Portugal.
- As durações, horas e preços coincidem com os dados apresentados.
- Não apresenta horários planeados como tempo real.
- Quando não existem preços, não inventa um preço.
- Se o Ollama for desligado, a aplicação apresenta a resposta de reserva e um aviso.

## Conclusão

A arquitetura da Fase 2 está implementada no código e os testes automatizados passam. A fase fica **tecnicamente preparada para integração com a interface**, mas a aceitação final da IA depende dos testes manuais com o Ollama real e da avaliação da qualidade das respostas no computador onde será apresentada a demonstração.
