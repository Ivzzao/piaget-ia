# Instalação e execução (100 % gratuito, sem chaves)

## 1. Python e dependências
Requer Python 3.10+. O `tzdata` está declarado nas dependências para garantir o fuso horário `Europe/Lisbon`, incluindo no Windows.
```bash
python -m venv .venv
source .venv/bin/activate          # Windows (PowerShell): .venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env               # Windows: copy .env.example .env   (tudo é opcional)
python -m pytest                   # 196 testes, sem rede e sem Ollama
```
Defina em `.env` o `NOMINATIM_USER_AGENT` (ex.: `PiagetAI-Grupo/1.0 (email@exemplo.pt)`), exigido pelos termos do Nominatim.

### Comandos equivalentes no Windows (PowerShell)
Se o comando `python` não estiver reconhecido, use `py`:
```powershell
py -m pip install -r requirements.txt
copy .env.example .env
py -m pytest -q
py main.py diagnostico
py main.py chat --de "Terminal Rodoviário de Sete Rios"
```

## 2. Ollama (IA local)
1. **Windows/macOS:** descarregue o instalador em <https://ollama.com/download>. **Linux:** `curl -fsSL https://ollama.com/install.sh | sh`.
2. Descarregue o modelo (uma vez, ~2,5 GB): `ollama pull qwen3:4b`
3. Teste: `ollama run qwen3:4b "Olá, responde em português de Portugal"` (sair: `/bye`).
4. O servidor fica em `http://localhost:11434` (em Windows/macOS arranca com a aplicação). Ver o que está carregado e se usa GPU: `ollama ps`.

### Que modelo escolher
Veja a VRAM da placa: `nvidia-smi` (a RTX 3050 existe com 4, 6 e 8 GB).

| Modelo | Tamanho aprox. | Quando usar | Notas |
|---|---|---|---|
| **`qwen3:4b`** (por omissão) | ~2,5 GB | 4–6 GB de VRAM, ou só CPU | Tem *tools*. Rápido. Português razoável |
| `qwen3:8b` | ~5,2 GB | 8 GB de VRAM | Melhor português e uso de ferramentas; com menos VRAM passa parte para CPU e fica lento |
| `llama3.1:8b` | ~4,9 GB | alternativa a 8 GB de VRAM | Tem *tools*; licença Meta (verifique condições) |
| `gemma3` | — | **não usar** | Sem suporte a *tools* no Ollama |

Mudar: `OLLAMA_MODEL=qwen3:8b` no `.env` (e `ollama pull qwen3:8b`). Licenças (Apache-2.0 nos Qwen3, segundo a página do modelo) devem ser confirmadas em ollama.com/library antes de uso fora do trabalho académico. Modelos mais recentes (qwen3.5, gemma4) não foram avaliados aqui.
Mesmo com `num_ctx=8192` o contexto usa mais memória; se houver erro de memória, baixe para 4096 (`OLLAMA_NUM_CTX`) ou use o modelo mais pequeno.

## 3. Executar
```bash
python main.py diagnostico     # estado do Ollama, OSRM, Carris e uma rota de teste
python main.py                 # menu A/B/C
python main.py chat --lat 38.7412 --lon -9.1663
```
Sem Ollama a aplicação continua a funcionar: as respostas passam a ser simples e determinísticas (`origem = "sem_ia"`).

## O que falta verificar no seu computador
Nada disto foi possível testar no ambiente de desenvolvimento (sem acesso a estes serviços; os testes usam respostas simuladas):
- `ollama pull`/execução real de `qwen3:4b` e a **qualidade, velocidade e uso de ferramentas** do modelo em português;
- resposta real do OSRM da FOSSGIS (`python main.py diagnostico`);
- API da Carris Metropolitana (GTFS, veículos, alertas) e descarga do GTFS (ficheiro grande, 1.ª vez demora);
- Nominatim (geocodificação de moradas).
Se algo falhar, o `diagnostico` indica qual serviço.

## OSRM/Nominatim próprios (opcional, não testado)
Para uso intensivo ou privacidade total, pode correr OSRM localmente (imagem `osrm/osrm-backend` com extrato de Portugal da Geofabrik) e apontar `OSRM_URL_CARRO`, `OSRM_URL_BICICLETA`, `OSRM_URL_A_PE` para ele (um motor por perfil).

## Problemas comuns
| Sintoma | Solução |
|---|---|
| «sem ligação ao Ollama» | abrir o Ollama / `ollama serve`; confirmar `OLLAMA_URL` |
| «modelo não instalado» | `ollama pull <modelo>` |
| «sem memória» | modelo mais pequeno ou `OLLAMA_NUM_CTX=4096` |
| 1.ª pergunta muito lenta | o modelo está a carregar; depois fica em memória (`OLLAMA_KEEP_ALIVE`) |
| Erro 429 do OSRM/Nominatim | demasiados pedidos; aguardar |
