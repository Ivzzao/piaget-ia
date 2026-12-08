"""Testes do provedor OpenStreetMap/OSRM com respostas SIMULADAS no formato documentado do OSRM
(Route service v1). Não tocam na rede: o servidor real tem de ser validado com ``python main.py diagnostico``."""
import pytest

from piaget_ai.config import Configuracao
from piaget_ai.erros import ErroFonteExterna
from piaget_ai.fontes.estimativa import EstimativaAPe
from piaget_ai.fontes.osm_routes import RotasOSM, instrucao_pt
from piaget_ai.modelos import Modo, ModoPasso, QualidadeDados
from piaget_ai.rotas import ServicoRotas
from tests.conftest import SETE_RIOS, RespostaFalsa, SessaoFalsa, dt, pedido

# Valores de TESTE (não são medições reais), estrutura conforme o OSRM Route service v1.
ROTA = {"code": "Ok", "routes": [{
    "distance": 1500.0, "duration": 1080.0, "geometry": "_p~iF~ps|U_ulLnnqC",
    "legs": [{"steps": [
        {"distance": 400.0, "duration": 300.0, "name": "Avenida Jorge Peixinho",
         "maneuver": {"type": "depart", "location": [-9.1769, 38.6664]}},
        {"distance": 700.0, "duration": 500.0, "name": "Rua da Arreinela",
         "maneuver": {"type": "turn", "modifier": "left", "location": [-9.1700, 38.6690]}},
        {"distance": 400.0, "duration": 280.0, "name": "",
         "maneuver": {"type": "roundabout", "modifier": "right", "location": [-9.1650, 38.6700]}},
        {"distance": 0.0, "duration": 0.0, "name": "Rua X",
         "maneuver": {"type": "arrive", "location": [-9.1600, 38.6720]}},
    ]}],
}, {"distance": 1900.0, "duration": 1300.0, "geometry": "xyz", "legs": [{"steps": []}]}]}


def osm(*respostas, **kw):
    sessao = SessaoFalsa(list(respostas))
    relogio = kw.pop("relogio", lambda: dt(8, 0))
    return RotasOSM(sessao=sessao, relogio=relogio, dormir=lambda s: None, **kw), sessao


def test_url_e_cabecalhos():
    r, s = osm(RespostaFalsa(ROTA), user_agent="PiagetAI-teste/1.0")
    r.calcular(pedido(), Modo.A_PE)
    url = s.pedidos[0]["url"]
    assert url.startswith("https://routing.openstreetmap.de/routed-foot/route/v1/driving/")
    assert "steps=true" in url and "overview=full" in url and "geometries=polyline" in url
    assert s.headers["User-Agent"] == "PiagetAI-teste/1.0"        # a FOSSGIS exige User-Agent identificativo
    # lon,lat (e não lat,lon): a origem do pedido de teste é Sete Rios (38.7412, -9.1663)
    assert "-9.166300,38.741200;" in url


@pytest.mark.parametrize("modo,base", [(Modo.CARRO, "routed-car"), (Modo.BICICLETA, "routed-bike"), (Modo.A_PE, "routed-foot")])
def test_perfil_por_modo(modo, base):
    r, s = osm(RespostaFalsa(ROTA))
    r.calcular(pedido(), modo)
    assert f"/{base}/route/" in s.pedidos[0]["url"]


def test_url_personalizada_para_osrm_proprio():
    r, s = osm(RespostaFalsa(ROTA), urls={Modo.CARRO: "http://localhost:5000/"})
    r.calcular(pedido(), Modo.CARRO)
    assert s.pedidos[0]["url"].startswith("http://localhost:5000/route/v1/driving/")


def test_converte_percurso_a_pe():
    r, _ = osm(RespostaFalsa(ROTA))
    p = r.calcular(pedido(), Modo.A_PE)[0]
    assert p.fonte == "osm_osrm" and p.modo == Modo.A_PE and p.qualidade == QualidadeDados.CALCULADO
    assert p.duracao_s == 1080 and p.distancia_m == 1500 and p.polilinha == ROTA["routes"][0]["geometry"]
    assert p.hora_partida == dt(8, 0) and p.hora_chegada == dt(8, 18)
    assert len(p.passos) == 3 and all(x.modo == ModoPasso.A_PE for x in p.passos)         # o passo «arrive» sem distância sai
    assert p.passos[0].coord_origem.lat == 38.6664 and p.passos[0].coord_origem.lon == -9.1769
    assert p.passos[0].coord_destino == p.passos[1].coord_origem                          # passos encadeados
    assert p.passos[-1].coord_destino == pedido().destino.coordenada
    assert p.a_pe_m == 1500 and p.n_transbordos == 0 and p.preco_eur is None
    assert any("OpenStreetMap" in n for n in p.notas)


def test_carro_avisa_que_nao_ha_transito_nem_portagens():
    r, _ = osm(RespostaFalsa(ROTA))
    [p, *_] = r.calcular(pedido(), Modo.CARRO)
    assert p.qualidade == QualidadeDados.CALCULADO and p.duracao_sem_transito_s is None
    assert any("sem trânsito" in n and "portagens" in n for n in p.notas)
    assert all(x.modo == ModoPasso.CARRO for x in p.passos)


def test_alternativas_limitadas_ao_pedido():
    r, s = osm(RespostaFalsa(ROTA))
    ps = r.calcular(pedido(), Modo.CARRO)
    assert len(ps) == min(2, len(ROTA["routes"])) and ps[0].id == "osm:carro:0"
    assert "alternatives=" in s.pedidos[0]["url"]


def test_chegar_ate_calcula_a_partida():
    r, _ = osm(RespostaFalsa(ROTA))
    p = r.calcular(pedido(chegada_ate=dt(9, 0)), Modo.A_PE)[0]
    assert p.hora_chegada == dt(9, 0) and p.hora_partida == dt(8, 42)


def test_no_route_devolve_lista_vazia_e_outros_codigos_sao_erro():
    r, _ = osm(RespostaFalsa({"code": "NoRoute", "message": "Impossible route"}))
    assert r.calcular(pedido(), Modo.A_PE) == []
    r, _ = osm(RespostaFalsa({"code": "InvalidQuery", "message": "Coordinate is invalid"}))
    with pytest.raises(ErroFonteExterna, match="InvalidQuery"):
        r.calcular(pedido(), Modo.A_PE)
    r, _ = osm(RespostaFalsa(["lista"]))
    with pytest.raises(ErroFonteExterna):
        r.calcular(pedido(), Modo.A_PE)


def test_erros_http_e_de_rede_viram_erro_de_fonte(monkeypatch):
    monkeypatch.setattr("piaget_ai.http.time.sleep", lambda s: None)
    r, _ = osm(RespostaFalsa(None, status=429, texto="Too Many Requests"), RespostaFalsa(None, status=429, texto="x"))
    with pytest.raises(ErroFonteExterna) as e:
        r.calcular(pedido(), Modo.A_PE)
    assert e.value.status == 429
    import requests
    r, _ = osm(requests.ConnectionError("sem rede"), requests.ConnectionError("sem rede"))
    with pytest.raises(ErroFonteExterna, match="rede"):
        r.calcular(pedido(), Modo.CARRO)


def test_respeita_1_pedido_por_segundo_e_usa_cache():
    relogio = {"t": 100.0}
    dormidas: list[float] = []

    def dormir(s):
        dormidas.append(s)
        relogio["t"] += s

    sessao = SessaoFalsa([RespostaFalsa(ROTA), RespostaFalsa(ROTA)])
    r = RotasOSM(sessao=sessao, relogio=lambda: dt(8, 0), dormir=dormir, monotono=lambda: relogio["t"])
    r.calcular(pedido(), Modo.CARRO)          # 1.º: sem espera
    r.calcular(pedido(), Modo.A_PE)           # 2.º, logo a seguir: tem de esperar ~1 s
    assert dormidas and 0.9 <= dormidas[0] <= 1.2
    r.calcular(pedido(), Modo.CARRO)          # repetido: vem da cache, sem novo pedido
    assert len(sessao.pedidos) == 2


@pytest.mark.parametrize("passo,modo,esperado", [
    ({"maneuver": {"type": "depart"}, "name": "Rua A"}, Modo.A_PE, "Siga pela Rua A"),
    ({"maneuver": {"type": "turn", "modifier": "left"}, "name": "Rua B"}, Modo.CARRO, "Vire à esquerda na Rua B"),
    ({"maneuver": {"type": "turn", "modifier": "slight right"}, "name": ""}, Modo.A_PE, "Vire ligeiramente à direita"),
    ({"maneuver": {"type": "roundabout"}, "name": "Av. C"}, Modo.CARRO, "Na rotunda, siga pela Av. C"),
    ({"maneuver": {"type": "new name"}, "name": "Rua D"}, Modo.BICICLETA, "Continue pela Rua D"),
    ({"maneuver": {"type": "arrive"}, "name": ""}, Modo.A_PE, "Chegou a Piaget"),
    ({"maneuver": {"type": "tipo-novo"}, "name": ""}, Modo.CARRO, "Conduza"),
])
def test_instrucoes_em_portugues(passo, modo, esperado):
    assert instrucao_pt(passo, modo, "Piaget") == esperado


# --------------------------------------------------------------------------- #
# Integração com o ServicoRotas (sem chaves)
# --------------------------------------------------------------------------- #
def test_servico_usa_osm_e_cai_na_estimativa_a_pe_se_o_osrm_falhar(cfg, monkeypatch):
    monkeypatch.setattr("piaget_ai.http.time.sleep", lambda s: None)
    import requests
    mau = RotasOSM(sessao=SessaoFalsa([requests.ConnectionError("x")] * 4), dormir=lambda s: None)
    s = ServicoRotas([mau, EstimativaAPe()], cfg)
    r = s.ir_para_piaget(SETE_RIOS, modos=[Modo.A_PE, Modo.CARRO])
    por_modo = {p.modo: p for p in r.percursos}
    assert por_modo[Modo.A_PE].qualidade == QualidadeDados.ESTIMATIVA                  # reserva, marcada como estimativa
    assert Modo.CARRO not in por_modo and any("Sem percursos" in a and "carro" in a for a in r.avisos)
    assert any("OpenStreetMap/OSRM" in a for a in r.avisos)                             # falha visível, não escondida


def test_servico_criar_nao_precisa_de_chaves(cfg):
    s = ServicoRotas.criar(Configuracao(cache_dir=cfg.cache_dir, ficheiro_utilizador=cfg.ficheiro_utilizador,
                                        gtfs_fontes=(("cm", "https://api.carrismetropolitana.pt/v2/gtfs"),)))
    nomes = [p.nome for p in s._provedores]
    assert nomes == ["osm_osrm", "planeador_gtfs", "estimativa_linha_reta"]
    assert Modo.TRANSPORTE_PUBLICO in s._provedores[1].modos_suportados


def test_servico_criar_com_osrm_proprio_e_sem_gtfs(cfg):
    c = Configuracao(cache_dir=cfg.cache_dir, ficheiro_utilizador=cfg.ficheiro_utilizador, osrm_url_carro="http://localhost:5000")
    s = ServicoRotas.criar(c)
    assert [p.nome for p in s._provedores] == ["osm_osrm", "estimativa_linha_reta"]
    assert s._provedores[0]._urls[Modo.CARRO] == "http://localhost:5000"
    assert s._provedores[0]._urls[Modo.A_PE].endswith("routed-foot")
