"""Respostas simuladas com os nomes de campos do código-fonte da API v2 (valores de TESTE)."""
from datetime import timedelta

import pytest

from piaget_ai.erros import ErroFonteExterna
from piaget_ai.fontes.carris_metropolitana import ClienteCarrisMetropolitana, EnriquecedorTempoReal
from piaget_ai.modelos import Coordenada, ModoPasso, Passo, QualidadeDados
from tests.conftest import RespostaFalsa, SessaoFalsa, dt, percurso

BASE = "https://api.carrismetropolitana.pt/v2"
T0 = dt(8, 20)
UNIX = lambda d: int(d.timestamp())

PARAGENS = [
    {"id": "060001", "long_name": "Pragal", "lat": 38.6770, "lon": -9.1860, "line_ids": ["3017"]},
    {"id": "060002", "long_name": "Piaget", "lat": 38.6664, "lon": -9.1769, "line_ids": ["3017"]},
    {"id": "x", "lat": "lixo", "lon": 1},  # inválida: ignorada
]


def cliente(rotas: dict):
    def f(metodo, url, **kw):
        caminho = url.replace(BASE, "")
        if caminho not in rotas:
            return RespostaFalsa({}, status=404)
        r = rotas[caminho]
        return r if isinstance(r, RespostaFalsa) else RespostaFalsa(r)
    s = SessaoFalsa(funcao=f)
    return ClienteCarrisMetropolitana(BASE, sessao=s), s


def chegada(linha="3017", prev=T0, est=None, veic="41|1234"):
    return {"line_id": linha, "headsign": "Piaget", "scheduled_arrival_unix": UNIX(prev),
            "estimated_arrival_unix": UNIX(est) if est else None, "vehicle_id": veic}


def passo_bus(hora=T0, linha="3017", **kw):
    return Passo(ModoPasso.AUTOCARRO, 600, linha=linha, hora_partida=hora, hora_chegada=hora + timedelta(minutes=10),
                 coord_origem=Coordenada(38.6770, -9.1860), **kw)


def test_paragens_e_proxima():
    c, _ = cliente({"/stops": PARAGENS})
    assert len(c.paragens()) == 2
    assert c.paragem_mais_proxima(Coordenada(38.67702, -9.18601)).id == "060001"
    assert c.paragem_mais_proxima(Coordenada(38.0, -9.0)) is None


def test_chegadas_atraso_e_cache():
    c, s = cliente({"/arrivals/by_stop/060001": [chegada(est=T0 + timedelta(minutes=4))]})
    [a] = c.chegadas_paragem("060001")
    assert a.atraso_s == 240 and a.linha == "3017" and a.veiculo_id == "41|1234"
    c.chegadas_paragem("060001")
    assert len(s.pedidos) == 1  # 2.ª chamada vem da cache


def test_chegada_sem_veiculo_nao_tem_estimativa():
    c, _ = cliente({"/arrivals/by_stop/060001": [chegada()]})
    assert c.chegadas_paragem("060001")[0].estimado is None


def test_stop_id_invalido_nao_chega_a_chamar_a_api():
    c, s = cliente({})
    with pytest.raises(ValueError):
        c.chegadas_paragem("12")
    assert s.pedidos == []


def test_resposta_inesperada():
    c, _ = cliente({"/stops": {"erro": 1}})
    with pytest.raises(ErroFonteExterna):
        c.paragens()


def test_veiculos_filtra_por_linha():
    c, _ = cliente({"/vehicles": [
        {"id": "a", "lat": 38.67, "lon": -9.18, "line_id": "3017", "timestamp": UNIX(T0), "speed": 30},
        {"id": "b", "lat": 38.68, "lon": -9.18, "line_id": "3022", "timestamp": UNIX(T0)},
        {"id": "c", "lat": None, "lon": -9.18}]})
    assert [v.id for v in c.veiculos("3017")] == ["a"] and len(c.veiculos()) == 2


def test_alertas_gtfs_rt():
    c, _ = cliente({"/alerts": [{
        "alert_id": "A1", "header_text": {"translation": [{"text": "Desvio", "language": "pt"}]},
        "description_text": {"translation": [{"text": "Obras", "language": "pt"}]},
        "active_period": [{"start": UNIX(dt(7)), "end": UNIX(dt(23))}],
        "informed_entity": [{"route_id": "3017_0"}, {"stop_id": "060001"}], "effect": "DETOUR"}]})
    [a] = c.alertas()
    assert a.titulo == "Desvio" and a.linhas == ["3017"] and a.paragens == ["060001"]
    assert a.ativo_em(dt(8)) and not a.ativo_em(dt(23, 30))


def test_enriquecedor_aplica_atraso_e_marca_tempo_real():
    c, _ = cliente({"/stops": PARAGENS, "/alerts": [],
                    "/arrivals/by_stop/060001": [chegada(est=T0 + timedelta(minutes=5))]})
    p = percurso("p", 20)
    p.passos = [passo_bus()]
    p.hora_chegada = T0 + timedelta(minutes=10)
    EnriquecedorTempoReal(c).aplicar(p, instante=T0)
    assert p.passos[0].tempo_real.atraso_s == 300
    assert p.passos[0].hora_partida == T0 + timedelta(minutes=5)
    assert p.hora_chegada == T0 + timedelta(minutes=15) and p.duracao_s == 20 * 60 + 300
    assert p.qualidade == QualidadeDados.TEMPO_REAL_TP


def test_enriquecedor_sem_correspondencia_nao_inventa():
    c, _ = cliente({"/stops": PARAGENS, "/alerts": [],
                    "/arrivals/by_stop/060001": [chegada(linha="9999", est=T0 + timedelta(minutes=5)),
                                                 chegada(prev=T0 + timedelta(hours=2), est=T0 + timedelta(hours=2))]})
    p = percurso("p", 20)
    p.passos = [passo_bus()]
    EnriquecedorTempoReal(c).aplicar(p, instante=T0)
    assert p.passos[0].tempo_real is None and p.qualidade == QualidadeDados.PLANEADO
    assert p.passos[0].hora_partida == T0


def test_enriquecedor_falha_da_api_nao_rebenta():
    c, _ = cliente({"/stops": PARAGENS, "/alerts": RespostaFalsa({}, status=500),
                    "/arrivals/by_stop/060001": RespostaFalsa({}, status=404)})
    p = percurso("p", 20)
    p.passos = [passo_bus()]
    EnriquecedorTempoReal(c).aplicar(p, instante=T0)
    assert p.qualidade == QualidadeDados.PLANEADO
    assert any("indispon" in n.lower() for n in p.notas)


def test_alerta_ativo_anexado_ao_percurso():
    c, _ = cliente({"/stops": PARAGENS, "/arrivals/by_stop/060001": [], "/alerts": [{
        "alert_id": "A1", "header_text": "Greve", "informed_entity": [{"line_id": "3017"}],
        "active_period": [{"start": UNIX(dt(0)), "end": UNIX(dt(23))}]}]})
    p = percurso("p", 20)
    p.passos = [passo_bus()]
    EnriquecedorTempoReal(c).aplicar(p, instante=T0)
    assert [a.titulo for a in p.alertas] == ["Greve"]


def test_aviso_de_ligacao_perdida():
    c, _ = cliente({"/stops": PARAGENS, "/alerts": [],
                    "/arrivals/by_stop/060001": [chegada(est=T0 + timedelta(minutes=8))]})
    p = percurso("p", 30)
    seguinte = Passo(ModoPasso.COMBOIO, 600, linha="X", hora_partida=T0 + timedelta(minutes=11),
                     hora_chegada=T0 + timedelta(minutes=21))
    p.passos = [passo_bus(), seguinte]
    EnriquecedorTempoReal(c).aplicar(p, instante=T0)
    assert any("ligação" in n for n in p.notas)
