# Piaget AI – rotas, transportes e assistente de IA local (100 % gratuito)

Assistente de viagens até ao **Instituto Piaget de Almada** (Av. Jorge Peixinho, n.º 30, Quinta da Arreinela).
Não precisa de chaves API, subscrições nem cartão: rotas com **OpenStreetMap/OSRM**, transportes com os dados abertos da **Carris Metropolitana**, e uma IA que corre **no seu computador** com o **Ollama**.
**Fases 1 (rotas) e 2 (IA) estão implementadas e há uma interface web básica (Fase 3):** `python main.py web`. Detalhes em [`docs/INTEGRACAO_INTERFACE.md`](docs/INTEGRACAO_INTERFACE.md).

## Estado real das funcionalidades (leia isto primeiro)

| Funcionalidade | Estado | Fonte (grátis) |
|---|---|---|
| Rotas a pé, de bicicleta e de carro (traçado + passos) | ✅ implementado | OpenStreetMap/OSRM (FOSSGIS). **Sem trânsito nem portagens** |
| Rotas de transportes públicos | ✅ implementado (**horários planeados**) | Planeador A* sobre o GTFS da Carris Metropolitana |
| Atrasos/previsões dos autocarros, alertas | ✅ implementado | Carris Metropolitana (sem chave) |
| Fertagus / Metro Sul do Tejo / CP / barcos em tempo real | ❌ não existe API pública verificada | só horários se descarregar os GTFS |
| Preços de bilhetes | ❌ não existem dados gratuitos → «mais barato» diz que não sabe | — |
| GPS | ✅ lido pelo **navegador** (botão «Usar a minha localização») e enviado ao Python | Interface web |
| Interface web básica (percursos, mapa, casa, chat) | ✅ implementada; testada com navegador real **só em modo demo** | Flask + Leaflet/OpenStreetMap |
| IA: conversa, comparação, recomendação, explicação de atrasos/alertas, atualização de percursos | ✅ implementado (Ollama + *function calling*) | Ollama local. Sem Ollama: respostas simples sem IA |

> **Importante:** o ambiente onde isto foi desenvolvido **não conseguia aceder** ao Ollama, ao OSRM, ao Nominatim nem à Carris. Os **196 testes usam respostas simuladas** no formato documentado: provam o código, **não** o funcionamento com os serviços reais nem a qualidade do modelo na sua máquina. O que falta verificar está em [`docs/INSTALACAO.md`](docs/INSTALACAO.md#o-que-falta-verificar-no-seu-computador). Cada percurso tem `qualidade_dados` (`estimativa`, `calculado`, `planeado`, `transito_atual`, `tempo_real_tp`): nunca se apresenta como tempo real o que não o é.

## Instalar e executar (resumo; passo a passo em [`docs/INSTALACAO.md`](docs/INSTALACAO.md))

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env

# IA local (uma vez): instalar o Ollama (ollama.com/download) e descarregar o modelo
ollama pull qwen3:4b

python main.py diagnostico                              # testa Ollama, OSRM e Carris
python main.py web                                      # INTERFACE: abrir http://127.0.0.1:8000 no navegador
python main.py web --demo                               # idem com dados fictícios (sem internet nem Ollama)
python main.py                                          # menu interativo (A/B/C)
python main.py piaget --lat 38.7412 --lon -9.1663       # A) a partir de coordenadas GPS
python main.py piaget --de "Sete Rios, Lisboa"          # A) a partir de uma morada
python main.py casa --definir "Rua X, Seixal"           # guardar casa
python main.py casa                                     # B) Piaget → casa
python main.py rota --de "Cacilhas" --para "Costa da Caparica" --modos tp,pe   # C)
python main.py chat --lat 38.7412 --lon -9.1663         # conversar com a IA (--casa: Piaget → casa)
python -m pytest                                        # testes (sem rede, sem Ollama)
```

**Modelo recomendado (RTX 3050 + 16 GB RAM): `qwen3:4b`** (~2,5 GB, tem «tools»). Se a sua 3050 tiver 8 GB de VRAM (`nvidia-smi`), experimente `OLLAMA_MODEL=qwen3:8b` (~5,2 GB) para melhor português. Justificação e alternativas em `docs/INSTALACAO.md`.

## Exemplos de perguntas
«Qual é a maneira mais rápida de chegar ao Piaget?» · «Qual é o percurso mais barato?» (responde que não há preços) · «Prefiro não andar muito a pé. Qual recomendas?» · «Qual tem menos mudanças de transporte?» · «Porque é que recomendas esse?» · «Há algum atraso no meu autocarro?» · «Se perder este autocarro, que alternativa tenho?» · «Quanto tempo demoro a chegar a casa?» · «Compara o percurso de carro com o de transportes públicos.» · «Explica-me os passos até ao Piaget.» · «Atualiza os percursos.»

A IA só usa os dados do sistema de rotas: se não há preço diz que não sabe; se o horário é planeado não lhe chama tempo real; os valores da resposta são auditados e, se a IA inventar, a resposta é substituída pela determinística. Detalhes: [`docs/INTEGRACAO_IA.md`](docs/INTEGRACAO_IA.md).

## Configuração (`.env`, tudo opcional)

| Variável | Para quê | Por omissão |
|---|---|---|
| `OLLAMA_MODEL` / `OLLAMA_URL` | modelo e endereço do Ollama | `qwen3:4b` · `http://localhost:11434` |
| `OLLAMA_NUM_CTX`, `OLLAMA_KEEP_ALIVE`, `OLLAMA_TIMEOUT_S` | contexto (tokens), tempo em memória, limite de espera | 8192 · 10m · 180 s |
| `OSRM_URL_CARRO` / `_BICICLETA` / `_A_PE` | usar OSRM próprio | servidores públicos da FOSSGIS |
| `GTFS_FONTES` | feeds de transportes (`nome=url;nome=caminho`; `desligado`) | Carris Metropolitana |
| `NOMINATIM_USER_AGENT` / `NOMINATIM_EMAIL` | identificação exigida pelo Nominatim | recomendado definir |
| `CONSUMO_L_100KM` / `PRECO_COMBUSTIVEL_EUR_L` | custo estimado de combustível | desligado |

## Estrutura

```
main.py                    CLI (A/B/C, chat, --json, diagnostico)
piaget_ai/
  modelos.py               CONTRATO entre fases: Percurso, Passo, PedidoRota, ResultadoRotas… (to_dict → JSON)
  rotas.py                 ServicoRotas: 3 cenários + cadeia de reserva por fonte (único ponto de entrada)
  localizacao.py           GPS → Local, morada de casa persistente, geocodificação Nominatim (limitador + cache)
  algoritmo.py             A* genérico (dependente do tempo)
  fontes/
    osm_routes.py          carro / bicicleta / a pé com OSRM (1 pedido/s, cache)
    gtfs.py, planeador_gtfs.py   transportes públicos: A* sobre GTFS reais
    carris_metropolitana.py      chegadas, veículos, alertas + EnriquecedorTempoReal
    estimativa.py          reserva a pé (marcada «estimativa»)
  web.py, web_demo.py      interface web (Flask): API JSON + modo demonstração
  static/index.html        página única (formulário, resultados, mapa, chat)
  ia.py                    núcleo da IA: contexto, regras, ferramentas, auditoria, recomendação, contrato AssistenteViagem
  assistente.py            AssistenteOllama (function calling), fallback, Conversa, criar_assistente
  privacidade.py           remove GPS/morada antes de enviar ao modelo
  config.py, erros.py, geo.py, http.py, formatar.py
tests/                     testes (inclui test_web.py: interface) (Ollama, OSRM, Carris e Nominatim sempre simulados)
docs/                      INSTALACAO.md · APIS.md · INTEGRACAO_IA.md · INTEGRACAO_INTERFACE.md · ALTERACOES.md
exemplos/exemplo_uso.py
```

## Limitações dos serviços gratuitos
Sem trânsito nem portagens no carro; sem preços; tempo real só dos autocarros da Carris Metropolitana; troços a pé dos TP estimados; servidores públicos com limite de ~1 pedido/s e sem garantias (e que recebem as coordenadas dos percursos). Lista completa e justificada: [`docs/APIS.md`](docs/APIS.md).

Documentação: [`docs/INSTALACAO.md`](docs/INSTALACAO.md) · [`docs/APIS.md`](docs/APIS.md) · [`docs/INTEGRACAO_IA.md`](docs/INTEGRACAO_IA.md) · [`docs/INTEGRACAO_INTERFACE.md`](docs/INTEGRACAO_INTERFACE.md) · [`docs/ALTERACOES.md`](docs/ALTERACOES.md)


## Publicar no Render (versão de alojamento)

Esta versão inclui `wsgi.py`, `render.yaml` e Gunicorn para alojar a interface Flask.
No GitHub, o conteúdo da pasta `piaget_ai` deve ficar na raiz do repositório
(`main.py`, `requirements.txt`, `wsgi.py`, `render.yaml`, `piaget_ai/`, etc.).
No Render, criar um **Web Service** ligado a esse repositório. O `render.yaml`
configura o plano gratuito, instalação e arranque.

**Limitação importante:** este serviço não instala nem executa Ollama/Qwen3:4b.
A configuração atual do projeto aponta por omissão para `http://localhost:11434`;
num servidor Render isso não é o computador do utilizador. A interface e as rotas
podem ser publicadas, mas a conversa não terá o modelo Qwen disponível até ser
configurado um serviço de inferência remoto compatível. O Render gratuito também
suspende o serviço após 15 minutos sem pedidos e pode reiniciá-lo.
