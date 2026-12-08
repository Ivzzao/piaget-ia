import pytest

from piaget_ai.erros import ErroGeocodificacao, ErroLocalizacao
from piaget_ai.localizacao import ArmazemMoradas, GeocodificadorNominatim, LocalizadorUtilizador
from piaget_ai.modelos import Coordenada, Local
from tests.conftest import RespostaFalsa, SessaoFalsa

RESULTADO = [{"lat": "38.6877", "lon": "-9.1482", "name": "Cacilhas", "display_name": "Cacilhas, Almada, Portugal"}]


@pytest.fixture
def geo(cfg, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    s = SessaoFalsa([RespostaFalsa(RESULTADO)])
    return GeocodificadorNominatim(cfg, sessao=s), s


def test_procurar_e_user_agent(geo):
    g, s = geo
    [l] = g.procurar("Cacilhas")
    assert l.nome == "Cacilhas" and l.coordenada == Coordenada(38.6877, -9.1482)
    assert "PiagetAI" in s.headers["User-Agent"]
    assert s.pedidos[0]["params"]["countrycodes"] == "pt"


def test_cache_evita_segundo_pedido_mesmo_apos_reiniciar(geo, cfg):
    g, s = geo
    g.procurar("Cacilhas")
    g.procurar("  cacilhas ")
    assert len(s.pedidos) == 1
    g2 = GeocodificadorNominatim(cfg, sessao=SessaoFalsa([]))  # cache em disco
    assert g2.procurar("Cacilhas")[0].nome == "Cacilhas"


def test_limitador_de_ritmo(cfg, monkeypatch):
    esperas = []
    monkeypatch.setattr("time.sleep", esperas.append)
    g = GeocodificadorNominatim(cfg, sessao=SessaoFalsa([RespostaFalsa(RESULTADO), RespostaFalsa(RESULTADO)]))
    g.procurar("a")
    g.procurar("b")
    assert esperas and 0 < esperas[-1] <= g.INTERVALO_MIN_S


def test_sem_resultados(cfg, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    g = GeocodificadorNominatim(cfg, sessao=SessaoFalsa([RespostaFalsa([])]))
    with pytest.raises(ErroGeocodificacao):
        g.procurar_um("sítio que não existe")
    with pytest.raises(ErroGeocodificacao):
        g.procurar("   ")


def test_inverso_falha_devolve_local_com_coordenadas(cfg, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    g = GeocodificadorNominatim(cfg, sessao=SessaoFalsa([RespostaFalsa({}, status=500)] * 2))
    l = g.inverso(Coordenada(38.7, -9.1))
    assert l.nome == "A minha localização" and l.coordenada.lat == 38.7


def test_gps_valido_e_invalido(cfg, tmp_path):
    class G:
        def inverso(self, c): return Local("Rua X", c)
    loc = LocalizadorUtilizador(G(), ArmazemMoradas(tmp_path / "x.json"), cfg)
    assert loc.de_gps(38.7, -9.1).nome == "Rua X"
    assert loc.de_gps(38.7, -9.1, resolver_nome=False).nome == "A minha localização"
    for lat, lon in ((200, 0), ("abc", 1), (None, None)):
        with pytest.raises(ErroLocalizacao):
            loc.de_gps(lat, lon)


def test_armazem_casa(tmp_path):
    a = ArmazemMoradas(tmp_path / "c.json")
    assert a.casa() is None
    a.guardar_casa(Local("Casa", Coordenada(38.6, -9.1), "Rua Y"))
    assert a.casa().morada == "Rua Y"
    a.apagar_casa()
    assert a.casa() is None
    (tmp_path / "c.json").write_text("{corrompido")
    assert a.casa() is None  # ficheiro estragado não rebenta
