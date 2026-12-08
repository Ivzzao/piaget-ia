# Fase 2 – Inteligência Artificial local (Ollama)

**Regra de ouro:** a IA explica e conversa; **todos os números vêm do sistema de rotas**. O modelo nunca calcula percursos. Corre no próprio computador, sem chave e sem custos por pedido.

## Módulos
| Ficheiro | Papel |
|---|---|
| `piaget_ai/ia.py` | Núcleo: `construir_contexto`, `PROMPT_SISTEMA`, ferramentas (`FerramentasViagem`), `recomendar`, `auditar_resposta`, contrato `AssistenteViagem`, `RespostaIA`, `AssistenteSemIA` |
| `piaget_ai/assistente.py` | `AssistenteOllama` (`/api/chat` + *function calling*), `AssistenteComFallback`, `Conversa`, `criar_assistente` |
| `piaget_ai/privacidade.py` | Remove dados pessoais antes de enviar ao modelo |
| `piaget_ai/erros.py` | `ErroAssistente` (com `motivo` e `mensagem_utilizador`) |

## Fluxo de uma pergunta
1. A interface chama `Conversa.perguntar(texto)` (ou `responder(pergunta, resultado, historico)`).
2. Constrói-se um **contexto JSON resumido** (percursos sem passos, **recomendações já calculadas** — rápido/económico/conveniente —, atrasos em direto, avisos; sem coordenadas, polilinhas nem morada) e envia-se com as regras (`PROMPT_SISTEMA`) a `POST {OLLAMA_URL}/api/chat` com `stream: false`, `think: false` e `num_ctx` fixado (o Ollama usa 4096 por omissão em placas pequenas).
3. O modelo decide se precisa de ferramentas. Para cada pedido: **valida os argumentos** → executa → devolve uma mensagem `role: "tool"` com `tool_name` → repete. Máximo de 6 rondas e 12 chamadas por pergunta (orçamento partilhado com a ronda de correção).
4. **Auditoria**: `auditar_resposta` confere horas, minutos e euros do texto com os dados. Se houver valores inventados, faz-se **um** pedido de correção; se persistirem, a resposta é substituída pela do `AssistenteSemIA` (`origem="sem_ia"`, `suspeitos` preenchido, `aviso` explicativo).

Porque o contexto já traz as recomendações e os atrasos: **modelos pequenos (4B) nem sempre chamam ferramentas quando devem**. Assim as respostas mais comuns não dependem disso; as ferramentas servem para detalhes (passos, linhas, alertas) e para atualizar.

## Ferramentas (as mesmas da Fase 1)
| Ferramenta | Faz |
|---|---|
| `listar_percursos` | resumo: duração, chegada, transbordos, qualidade dos dados, preço (ou `null`) |
| `detalhe_percurso(percurso_id)` | passos, linhas, horas, **atrasos em tempo real**, alertas, notas |
| `recomendar_percurso(criterio)` | `rapido` / `economico` / `conveniente` — determinístico; recusa «económico» se não houver preços |
| `atualizar_percursos()` | recalcula agora. **Sem argumentos**: o modelo não conhece nem pode inventar a posição do utilizador; quem integra fornece-a (`obter_posicao`). Só existe se `criar_assistente(servico=...)` for usado |

Limitações do *function calling* local: depende do modelo. Os modelos com selo «tools» no Ollama (ex.: `qwen3`, `llama3.1`) usam o mecanismo nativo; o `gemma3` **não** tem essa capacidade e o Ollama recusa-o (`modelo_sem_ferramentas`). Se um modelo escrever a chamada como JSON no texto, o código também a aceita.

## Privacidade (o que vai para o modelo)
* Vai: tempos, linhas, paragens, alertas, avisos, nome do destino, perguntas e histórico (últimas 12 mensagens, só `user`/`assistant`).
* **Não vai**: coordenadas, polilinhas, a morada de casa e a rua do GPS (o `Nominatim` converte o GPS em rua). Aparecem como «Casa do utilizador» / «Localização do utilizador». A morada só é enviada se a pergunta a exigir («qual é a minha morada…») ou se `partilhar_morada=True`.
* Os resultados de **todas** as ferramentas, os erros, os avisos e o histórico passam pelo mesmo filtro.
* Nada é guardado pelo projeto: o histórico vive só na memória de `Conversa`. Com o Ollama local, as perguntas não saem do computador.
* **Atenção, fora do modelo:** as coordenadas de origem/destino são enviadas ao servidor OSRM público (FOSSGIS) para calcular rotas, e a morada/GPS ao Nominatim para geocodificar. Para evitar isso, use OSRM/Nominatim próprios (`docs/INSTALACAO.md`).
* Limites (melhor esforço): texto que o utilizador escreve; ruas escritas de forma muito diferente (ex.: «Av.» vs «Avenida»); no cenário «outro percurso» os nomes dos locais seguem (só se retiram coordenadas e moradas).

## Erros e reserva
| `ErroAssistente.motivo` | Causa |
|---|---|
| `sem_ligacao` | Ollama não está a correr |
| `modelo_invalido` | modelo não descarregado (`ollama pull …`) |
| `modelo_sem_ferramentas` | modelo sem capacidade «tools» |
| `memoria_insuficiente` | o modelo não cabe na memória |
| `tempo_excedido` | demorou mais que `OLLAMA_TIMEOUT_S` |
| `indisponivel` · `pedido_invalido` · `resposta_invalida` · `limite_ferramentas` · `erro_api` | erro interno do Ollama, pedido recusado, resposta vazia/cortada, ciclo longo, outro |

`criar_assistente()` devolve `AssistenteComFallback`: se a IA falhar por **qualquer** razão, responde o `AssistenteSemIA` com `resp.aviso` preenchido. `python main.py diagnostico` mostra se o Ollama e o modelo estão prontos.

## O que NÃO foi validado
Os testes (`tests/test_assistente.py`) usam uma **sessão HTTP simulada** com respostas no formato documentado de `/api/chat`: validam o nosso código, **não** o Ollama real, nem a qualidade/português do modelo, nem a velocidade na sua placa. Isso só se vê no seu computador: `ollama pull qwen3:4b`, `python main.py diagnostico` e `python main.py chat …` com as perguntas do `README.md`.
