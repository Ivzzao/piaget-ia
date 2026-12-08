# Alterações face ao código original (`mapa_base.py`)

## Análise do original
Um único ficheiro com grafo, coordenadas e tempos escritos à mão, geocodificação e `input()` ao nível do módulo.

### Problemas encontrados (verificados por cálculo)
| # | Problema | Consequência |
|---|---|---|
| 1 | Coordenada do Piaget (38.6592, −9.1931) está **≈1,6 km** da oficial (38.6664, −9.1769; guia de acolhimento do Instituto) | Todas as distâncias ao destino estavam erradas |
| 2 | Aresta «Pragal → Piaget: 400 m / 5 min a pé» mas, com as coordenadas do próprio código, a distância é **≈2,3 km** | Dados internamente contraditórios |
| 3 | Linhas de autocarro (3001/3011/3523…) e ligações de metro/comboio escritas à mão; as linhas que o guia do Piaget indica são outras (3017, 3024, 3025…) | Informação não confirmada |
| 4 | Grafo **dirigido sem arestas de volta** | Impossível «regressar a casa» |
| 5 | Sem percurso → `caminho` é `None` e o `for` rebenta | Falha em vez de mensagem |
| 6 | `grafo[no]` com nós em falta → `KeyError`; erros de rede (`ConnectionError`) não tratados | Falhas de execução |
| 7 | Reconstrução do caminho copiando listas em cada expansão (O(n²)) | Ineficiente |
| 8 | Estimativa de autocarro a velocidade fixa e «duas estações mais próximas» em linha reta | Resultados arbitrários |
| 9 | Nominatim sem limitador, cache nem User-Agent identificativo | Viola a política de uso |
| 10 | Código executa ao importar (sem `if __name__`) | Não reutilizável |

### O que estava certo e foi mantido
A fórmula de haversine (matematicamente correta) e a ideia de heurística `distância/velocidade` (admissível se a velocidade for ≥ a máxima possível). O A* em si estava correto na lógica de fila de prioridade.

## O A* continua a fazer sentido?
**Sim, e agora é o motor de transportes públicos.** Carro/a pé/bicicleta vêm do OSRM; para TP não há serviço gratuito de rotas, por isso o A* corre sobre o GTFS aberto da Carris Metropolitana. Antes era só **motor de reserva e de comparação** (`fontes/planeador_gtfs.py`), com o grafo **construído a partir de GTFS reais** (nada escrito à mão), útil quando não há chave Google, a quota acaba, ou se quer validar a Google. O A* foi reescrito (`algoritmo.py`): genérico, sem estado global, com custos dependentes do tempo, devolve `None` sem caminho, rejeita arestas negativas, e continua ótimo com heurísticas inconsistentes.

## Integração API ↔ código existente
Todas as fontes implementam `ProvedorRotas` e devolvem o mesmo `Percurso`. `ServicoRotas` tenta OSM/OSRM (carro, a pé, bicicleta) · GTFS/A* (TP) · estimativa a pé, e regista falhas em `resultado.avisos` sem lançar exceções.

## O que mudou
Estrutura modular em `piaget_ai/`; 3 cenários (A/B/C) com percursos nos dois sentidos; destino predefinido mas não obrigatório; erros tipados (`ErroPiagetAI`); `qualidade_dados` em cada percurso; tempo real da Carris sobre os passos de autocarro; contrato JSON para IA e interface.

## Fase 2 – Inteligência Artificial
* **Novo** `assistente.py`: `AssistenteOllama` (`/api/chat` com `tools`), ciclo de *function calling* com validação de argumentos e limite de rondas, auditoria com 1 correção, `AssistenteComFallback`, `Conversa` (histórico) e `criar_assistente`.
* **Novo** `privacidade.py`: GPS, rua do GPS, morada de casa e coordenadas não vão para o modelo (o Nominatim converte o GPS em nome de rua).
* **Novo** `ErroAssistente` (falhas do Ollama traduzidas, com mensagem de ação para o utilizador).
* `ia.py`: prompt reforçado; contexto com `idade_dados_min`, `linhas_usadas`, **`recomendacoes`** e **`tempo_real`** por percurso (modelos pequenos nem sempre chamam ferramentas); `atualizar_percursos` deixou de aceitar `lat/lon`; auditoria aceita diferenças entre durações e valores escritos pelo utilizador; `RespostaIA` ganhou campos opcionais (retrocompatível).

## Fase 2b – Versão 100 % gratuita (esta versão)
* **OpenAI removida** (`AssistenteOpenAI`, dependência `openai`, `OPENAI_*`): substituída por `AssistenteOllama` local. Mesmo contrato `responder(pergunta, resultado, historico)`.
* **Google Routes removida** (`google_routes.py`, teste e `GOOGLE_ROUTES_API_KEY`): substituída por `fontes/osm_routes.py` (OSRM/OpenStreetMap) para carro, a pé e bicicleta; limitador de 1 pedido/s, User-Agent, cache de 5 min.
* **GTFS da Carris Metropolitana por omissão** (`{CARRIS_API_BASE}/gtfs`): os transportes públicos já não dependem de configuração manual. `GTFS_FONTES=desligado` desativa.
* `config.py`: sem campos de chaves; novos `OLLAMA_*` e `OSRM_URL_*`. `requirements.txt`: só `requests` e `python-dotenv` (+ `pytest`).
* `main.py`: `diagnostico` testa Ollama, OSRM e Carris.
* Removido código morto (`data_de`, `somar_segundos`) e referências a serviços pagos nos comentários.

## O que ainda NÃO está feito / não foi validado
Interface (Fase 3); tempo real de Fertagus/MTS/CP; preços e trânsito (não existem gratuitamente). **Nada foi validado contra os serviços reais** (Ollama, OSRM, Carris, Nominatim): o ambiente de desenvolvimento não os alcançava; os testes usam respostas simuladas no formato documentado.
