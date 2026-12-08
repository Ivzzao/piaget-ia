"""GTFS sintético (apenas para testes): 4 paragens em linha ~ Sete Rios → Pragal → Piaget."""
from datetime import date

import pytest

from piaget_ai.erros import ErroFonteExterna, ErroSemPercurso
from piaget_ai.fontes.gtfs import carregar_varios, modo_passo_gtfs, parse_hora_gtfs
from piaget_ai.fontes.planeador_gtfs import PlaneadorGTFS
from piaget_ai.modelos import Coordenada, Local, Modo, ModoPasso, PedidoRota
from tests.conftest import dt, gtfs_zip

QUINTA = date(2026, 11, 26)   # quinta-feira
DOMINGO = date(2026, 11, 29)

PARAGENS = """stop_id,stop_name,stop_lat,stop_lon
S1,Origem Norte,38.7412,-9.1663
S2,Pragal,38.6770,-9.1860
S3,Meio da Linha B,38.6700,-9.1800
S4,Perto do Piaget,38.6668,-9.1772
LONGE,Fora da area,41.0,-8.0
"""
ROTAS = """route_id,agency_id,route_short_name,route_long_name,route_type
A,F,Comboio A,Linha A,2
B,CM,3017,Autocarro B,3
"""
VIAGENS = """route_id,service_id,trip_id,trip_headsign
A,SEMANA,A1,Sul
A,SEMANA,A2,Sul
B,SEMANA,B1,Piaget
B,SEMANA,B2,Piaget
B,FDS,BFDS,Piaget
"""
HORARIOS = """trip_id,arrival_time,departure_time,stop_id,stop_sequence
A1,08:00:00,08:00:00,S1,1
A1,08:12:00,08:12:00,S2,2
A2,08:30:00,08:30:00,S1,1
A2,08:42:00,08:42:00,S2,2
B1,08:20:00,08:20:00,S2,1
B1,08:25:00,08:25:00,S3,2
B1,08:30:00,08:30:00,S4,3
B2,08:50:00,08:50:00,S2,1
B2,08:55:00,08:55:00,S3,2
B2,09:00:00,09:00:00,S4,3
BFDS,08:00:00,08:00:00,S2,1
BFDS,08:05:00,08:05:00,S4,2
"""
CALENDARIO = """service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date
SEMANA,1,1,1,1,1,0,0,20260101,20261231
FDS,0,0,0,0,0,1,1,20260101,20261231
"""


@pytest.fixture
def feed(tmp_path):
    z = gtfs_zip(tmp_path / "t.zip", {
        "stops.txt": PARAGENS, "routes.txt": ROTAS, "trips.txt": VIAGENS,
        "stop_times.txt": HORARIOS, "calendar.txt": CALENDARIO,
    })
    return carregar_varios([("t", z)], QUINTA, Coordenada(38.6664, -9.1769), 25_000)


def pedido_s1_piaget(partida):
    return PedidoRota(Local("Origem", Coordenada(38.7413, -9.1663)), Local("Piaget", Coordenada(38.6664, -9.1769)),
                      partida=partida)


def test_carregamento_filtra_area_e_servicos(feed):
    assert "t:LONGE" not in feed.paragens                      # fora do raio
    ids_viagem = {v for p in feed.padroes for v in p.viagens}
    assert "t:BFDS" not in ids_viagem and "t:A1" in ids_viagem   # serviço de fim de semana excluído à quinta
    assert feed.n_paragens == 4


def test_calendario_domingo(tmp_path):
    z = gtfs_zip(tmp_path / "t.zip", {"stops.txt": PARAGENS, "routes.txt": ROTAS, "trips.txt": VIAGENS,
                                      "stop_times.txt": HORARIOS, "calendar.txt": CALENDARIO})
    f = carregar_varios([("t", z)], DOMINGO, None, 1e9)
    assert {v for p in f.padroes for v in p.viagens} == {"t:BFDS"}


def test_calendar_dates_remove_servico(tmp_path):
    z = gtfs_zip(tmp_path / "t.zip", {
        "stops.txt": PARAGENS, "routes.txt": ROTAS, "trips.txt": VIAGENS, "stop_times.txt": HORARIOS,
        "calendar.txt": CALENDARIO, "calendar_dates.txt": "service_id,date,exception_type\nSEMANA,20261126,2\n"})
    f = carregar_varios([("t", z)], QUINTA, None, 1e9)
    assert f.padroes == []  # feriado: nenhuma viagem


def test_modos_gtfs():
    assert modo_passo_gtfs(3) == ModoPasso.AUTOCARRO and modo_passo_gtfs(700) == ModoPasso.AUTOCARRO
    assert modo_passo_gtfs(2) == ModoPasso.COMBOIO and modo_passo_gtfs(0) == ModoPasso.ELETRICO_LIGEIRO
    assert modo_passo_gtfs(1) == ModoPasso.METRO and modo_passo_gtfs(4) == ModoPasso.BARCO


def test_hora_apos_meia_noite():
    assert parse_hora_gtfs("25:10:00") == 25 * 3600 + 600 and parse_hora_gtfs("") is None


def test_percurso_com_transbordo(feed):
    [p, *_] = PlaneadorGTFS(feed).calcular(pedido_s1_piaget(dt(7, 55)), Modo.TRANSPORTE_PUBLICO)
    tp = [s for s in p.passos if s.e_transporte_publico]
    assert [s.linha for s in tp] == ["Comboio A", "3017"]
    assert tp[0].hora_partida == dt(8, 0) and tp[1].hora_partida == dt(8, 20)  # apanha o B1 das 08:20
    assert dt(8, 30) < p.hora_chegada < dt(8, 32)                               # 08:30 + ~1 min a pé até ao destino
    assert p.n_transbordos == 1
    assert p.passos[0].estimativa and p.passos[0].modo == ModoPasso.A_PE
    assert p.duracao_s == pytest.approx((p.hora_chegada - dt(7, 55)).total_seconds(), abs=0.01)


def test_perde_a_ligacao_apanha_a_seguinte(feed):
    # sai às 08:15 → perde A1 (08:00); apanha A2 (08:30→08:42) e depois B2 (08:50)
    [p, *_] = PlaneadorGTFS(feed).calcular(pedido_s1_piaget(dt(8, 15)), Modo.TRANSPORTE_PUBLICO)
    tp = [s for s in p.passos if s.e_transporte_publico]
    assert tp[0].hora_partida == dt(8, 30) and tp[1].hora_partida == dt(8, 50)
    assert dt(9, 0) < p.hora_chegada < dt(9, 2)


def test_apos_ultimo_servico_nao_ha_percurso_e_nao_rebenta(feed):
    assert PlaneadorGTFS(feed).calcular(pedido_s1_piaget(dt(22, 0)), Modo.TRANSPORTE_PUBLICO) == []


def test_origem_sem_paragens_por_perto(feed):
    ped = PedidoRota(Local("Ermo", Coordenada(38.9, -8.9)), Local("Piaget", Coordenada(38.6664, -9.1769)), partida=dt(8))
    assert PlaneadorGTFS(feed).calcular(ped, Modo.TRANSPORTE_PUBLICO) == []


def test_alternativas_usam_rotas_diferentes(feed):
    ps = PlaneadorGTFS(feed).calcular(pedido_s1_piaget(dt(7, 55)), Modo.TRANSPORTE_PUBLICO)
    # só existem 2 rotas encadeadas; a 2.ª alternativa (sem rota A) não tem percurso → só 1 resultado
    assert len(ps) == 1


def test_modos_nao_suportados_devolvem_vazio(feed):
    assert PlaneadorGTFS(feed).calcular(pedido_s1_piaget(dt(8)), Modo.CARRO) == []


def test_chegar_ate_nao_suportado(feed):
    ped = PedidoRota(Local("O", Coordenada(38.7413, -9.1663)), Local("P", Coordenada(38.6664, -9.1769)), chegada_ate=dt(9))
    with pytest.raises(ErroSemPercurso):
        PlaneadorGTFS(feed).calcular(ped, Modo.TRANSPORTE_PUBLICO)


def test_data_diferente_do_feed_levanta_erro_claro(feed):
    with pytest.raises(ErroFonteExterna):
        PlaneadorGTFS(feed).calcular(pedido_s1_piaget(dt(8, dia=(2026, 12, 1))), Modo.TRANSPORTE_PUBLICO)


def test_carregador_preguicoso_por_data(feed):
    chamadas = []
    def carregador(dia):
        chamadas.append(dia)
        return feed
    pl = PlaneadorGTFS(carregador=carregador)
    pl.calcular(pedido_s1_piaget(dt(7, 55)), Modo.TRANSPORTE_PUBLICO)
    pl.calcular(pedido_s1_piaget(dt(8, 15)), Modo.TRANSPORTE_PUBLICO)
    assert chamadas == [QUINTA]  # carrega uma vez por dia


def test_feed_invalido(tmp_path):
    mau = tmp_path / "mau.zip"
    mau.write_text("isto não é um zip")
    with pytest.raises(ErroFonteExterna):
        carregar_varios([("x", mau)], QUINTA, None, 1e9)
