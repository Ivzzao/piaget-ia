# Guia para a Fase 3 – Interface gráfica

> **Estado:** existe uma interface web básica em `piaget_ai/web.py` + `piaget_ai/static/index.html` (`python main.py web`).
> Usa Flask (servidor local, só `127.0.0.1` por omissão) e uma página sem *framework*. O mapa usa Leaflet/OpenStreetMap
> carregado do `unpkg.com`; sem internet a página mostra um esquema SVG do trajeto. `python main.py web --demo` usa
> percursos fictícios (`web_demo.py`). Este guia continua válido para quem preferir Streamlit/outro *frontend*.

A interface **não calcula nada**: chama `ServicoRotas` (no *backend*) e desenha `resultado.to_dict()`. Streamlit serve; também FastAPI + frontend web.

## Mapeamento requisitos → API
| Requisito | Como |
|---|---|
| Botão «Ir para o Piaget» | `servico.ir_para_piaget((lat, lon))` |
| Botão «Regressar a casa» | `servico.regressar_a_casa()` (pode levantar `ErroLocalizacao` → pedir para definir casa) |
| «Outro percurso» | `servico.outro_percurso(origem, destino)` (texto, `(lat, lon)` ou `Local`) |
| Guardar casa | `servico.localizador.definir_casa("morada")` |
| Localização atual | O **navegador** pede permissão (`navigator.geolocation`; em Streamlit, um componente de geolocalização) e passa `lat/lon` |
| Mapa interativo | `percurso["polilinha"]` (*encoded polyline* de precisão 5; existe nos percursos de carro/a pé/bicicleta (OSRM); decodificar com `polyline` e desenhar em Leaflet/Folium). Nos percursos de TP (GTFS) não há polilinha: unir `passo["coord_origem"]` → `passo["coord_destino"]` de cada passo |
| Alternativas | `resultado.percursos` (já ordenados por duração); `ordenados("chegada"\|"transbordos"\|"a_pe")` |
| Hora de chegada | `percurso["hora_chegada"]` (ISO-8601, fuso Lisboa) |
| Trânsito | `atraso_transito_s`, `duracao_sem_transito_s` (carro) |
| Transportes/alertas | `passos[].linha`, `tempo_real.atraso_s`, `alertas[]` |
| Chat IA | `Conversa.perguntar(texto)` — ver a secção «Como usar a IA» abaixo |
| Atualizar durante a viagem | A cada 30–60 s: `servico.atualizar_posicao(resultado, (lat, lon))` |

## Regras de apresentação
- Mostrar `qualidade_dados` ao utilizador (ex.: etiqueta «horário planeado» vs «em direto»). Só chamar «tempo real» a `tempo_real_tp`/`transito_atual`.
- Mostrar `resultado.avisos` (ex.: «OpenStreetMap/OSRM: falha de rede») e `percurso.notas`.
- `preco_eur` e `custo_estimado_eur` podem ser `null`: mostrar «preço indisponível».
- Tratar `ErroPiagetAI` (`exc.mensagem_utilizador`) em vez de mostrar *tracebacks*.
- Não há chaves. O Ollama corre no computador do utilizador; o *frontend* deve falar sempre com o *backend* Python, não com o Ollama diretamente.
- **Atribuição obrigatória no mapa:** «© OpenStreetMap contributors» (condição do OSM/OSRM e do Nominatim) e a licença dos dados da Carris Metropolitana.
- Streamlit: chamar `ServicoRotas.criar()` uma vez (`st.cache_resource`) para reaproveitar caches; correr cálculos só com botão/temporizador (o servidor OSRM público aceita ~1 pedido/s e o GTFS é pesado).
- Autocompletar de moradas **não** pode usar o Nominatim público (política): usar um botão «Procurar» (1 pedido por clique) ou uma instância própria de Photon/Nominatim.

## Como usar a IA (chat, recomendações, atualizações)
Não é preciso conhecer o Ollama. Criar **uma** `Conversa` por utilizador/sessão (em Streamlit: `st.session_state`) e uma vez o assistente:
```python
from piaget_ai import ServicoRotas, Conversa, criar_assistente

servico = ServicoRotas.criar()
assistente = criar_assistente(servico=servico, obter_posicao=lambda: (lat, lon))  # GPS atual; pode ser None
conversa = Conversa(assistente, resultado)           # resultado = o que mostra no ecrã

resp = conversa.perguntar("Qual é o percurso mais barato?")   # nunca levanta erro do Ollama (cai no AssistenteSemIA)
```
| O que mostrar | Onde está |
|---|---|
| Texto da resposta | `resp.texto` |
| Histórico do chat | `conversa.historico` → `[{"role": "user"/"assistant", "content": "…"}]` |
| Destacar o percurso recomendado | `resp.percurso_recomendado_id` (`None` = não há recomendação) e `resp.recomendacao.motivos/limitacoes` |
| Aviso (ex.: «sem ligação, resposta simples sem IA») | `resp.aviso` se não for `None` |
| Se foi IA ou reserva | `resp.origem` = `"ollama"` / `"sem_ia"` |
| Percursos atualizados pela IA | `conversa.resultado` (já substituído) e `resp.resultado` não `None` → **redesenhar mapa e lista** |
| Detalhes de um percurso | `conversa.resultado.percursos[i].to_dict()` (a IA não os devolve; a interface tem-nos) |
| Tudo em JSON (para um *backend* web) | `resp.to_dict()` |

Regras:
* Se a interface recalcular os percursos (botão «atualizar», GPS novo), chamar `conversa.novo_resultado(novo)`. Para recomeçar o chat: `conversa.limpar()`.
* Um modelo local é mais lento que uma API na nuvem: a **1.ª pergunta carrega o modelo** (pode demorar dezenas de segundos) e as seguintes demoram alguns segundos. Usar *spinner*, correr a pergunta fora do fio principal da interface, e mostrar `resp.aviso` se houver reserva. Dica: chamar uma vez `conversa.perguntar("olá")` ao abrir a app para «aquecer» o modelo.
* A interface pode usar `AssistenteSemIA()` em vez de `criar_assistente(...)` durante o desenvolvimento: mesma interface, sem chave nem custos.
* O contrato original mantém-se: `responder(pergunta, resultado, historico)` devolve `RespostaIA`; os campos novos têm valores por omissão.
* Só há *streaming* de texto se for acrescentado mais tarde (hoje a resposta chega completa).

## Exemplo mínimo (não é a interface, só a ligação)
```python
servico = ServicoRotas.criar()
res = servico.ir_para_piaget((lat, lon))
dados = res.to_dict()   # JSON-serializável: enviar ao frontend
```
Ver `exemplos/exemplo_uso.py` e o formato completo em `piaget_ai/modelos.py`.
