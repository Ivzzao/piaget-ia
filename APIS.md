# Fontes de dados gratuitas – o que dão, o que não dão

Pesquisa feita em novembro de 2026. **Confirme os termos nas páginas oficiais**: mudam. O que não consegui verificar está marcado ⚠️. Nada neste projeto exige pagamento, cartão ou chave.

| Fonte | Para quê | Custo | Limites e condições |
|---|---|---|---|
| **OSRM sobre OpenStreetMap** (`routing.openstreetmap.de`, FOSSGIS) | rotas de **carro, bicicleta e a pé** com traçado e instruções | Grátis | User-Agent identificativo; **máx. 1 pedido/s** (cumprido por `RotasOSM`); sem uso intensivo; sem garantias; dados atualizados de ~2 em 2 dias; atribuição «© OpenStreetMap contributors». ⚠️ Não consegui ler os termos completos (a página alemã bloqueia leitores automáticos) |
| **Nominatim** (OSM) | morada ↔ coordenadas | Grátis | ≤ 1 pedido/s, User-Agent, cache, **sem autocompletar** |
| **Carris Metropolitana** (`api.carrismetropolitana.pt/v2`) | GTFS (`/gtfs`), chegadas em direto (`/arrivals/by_stop/{id}`), veículos (`/vehicles`, `/vehicles.pb`), alertas (`/alerts`, `/alerts.pb`) | Grátis, sem chave | Não encontrei limite de pedidos documentado ⚠️ → cache e sem *polling* agressivo. Licença dos dados: CC-BY-4.0 ⚠️ (indicada no repositório GTFS, não confirmada nesta sessão). Cobre **só** os autocarros da Carris Metropolitana |
| **Planeador GTFS + A\*** (código nosso) | percursos de **transportes públicos** | Grátis | Só horários **planeados**; troços a pé estimados em linha reta ×1,3; sem preços; sem «chegar até» |

## Decisões
* **Google Routes foi removida** (exigia chave e faturação). Não há serviço gratuito de rotas de TP para Portugal comparável: por isso os TP usam o planeador A* sobre o GTFS aberto da Carris Metropolitana.
* **OSRM demo oficial** (`router.project-osrm.org`) não é usado: a política dele é de uso leve e não indica perfis de a pé/bicicleta.

## Limitações dos serviços gratuitos (importante)
1. **Sem trânsito.** Nenhuma fonte gratuita fiável dá trânsito em direto. A duração de carro é de circulação livre (`calculado`) e pode ser bem maior na Ponte 25 de Abril em hora de ponta. Também **não há portagens**.
2. **Sem preços de bilhetes.** Nem o GTFS carregado nem a API trazem tarifas. Logo, «percurso mais económico» responde que não há dados (exceto custo de combustível do carro, se definir `CONSUMO_L_100KM` e `PRECO_COMBUSTIVEL_EUR_L`).
3. **Tempo real só dos autocarros Carris Metropolitana** (atrasos/ETAs/alertas). Fertagus, Metro Transportes do Sul, CP, Transtejo/Soflusa (barcos Cacilhas–Lisboa): ⚠️ nenhuma API pública verificada; só entram se descarregar os GTFS (dados.gov.pt, NAP/IMT, Transitland) e os pôr em `GTFS_FONTES`, e ficam `planeado`.
4. **Troços a pé dos TP são estimados** (linha reta ×1,3 a 4,5 km/h) e marcados `estimativa`; a rota a pé a sério (OSRM) só se pede para o modo «a pé».
5. **Servidores públicos:** podem ficar lentos ou indisponíveis, e recebem as coordenadas do percurso (privacidade). Para uso real/intensivo: OSRM e Nominatim próprios (`docs/INSTALACAO.md`).
6. **GTFS pesado:** a primeira consulta do dia descarrega e processa o feed (fica em `.cache/`).
7. **Metro de Lisboa** não serve Almada e não está integrado.

Linhas que o guia de acolhimento do Piaget indica para o Pragal/campus: 3017, 3024, 3025, 3009, 3022, 3601, 3708 (confirmar no site da Carris Metropolitana).

## Campos usados da Carris Metropolitana (do código público da API)
Chegadas `line_id, headsign, scheduled_arrival_unix, estimated_arrival_unix, observed_arrival_unix, vehicle_id`; veículos `id, lat, lon, line_id, trip_id, speed, bearing, timestamp`; alertas em GTFS-RT JSON. ⚠️ Não testado contra a API real nesta sessão → `python main.py diagnostico`.
