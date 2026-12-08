import pytest

from piaget_ai.config import Configuracao
from piaget_ai.erros import ErroFonteExterna, ErroLocalizacao
from piaget_ai.fontes.base import ProvedorRotas
from piaget_ai.fontes.estimativa import EstimativaAPe
from piaget_ai.localizacao import ArmazemMoradas, LocalizadorUtilizador
from piaget_ai.modelos import Cenario, Coordenada, Local, Modo, QualidadeDados
from piaget_ai.rotas import ServicoRotas
from tests.conftest import PIAGET, SETE_RIOS, percurso


class Falso(ProvedorRotas):
    def __init__(self, nome, modos, resultado=None, erro=None):
        self.nome, self.modos_suportados, self._r, self._e = nome, frozenset(modos), resultado, erro
        self.chamadas = 0

    def calcular(self, pedido, modo):
        self.chamadas += 1
        if self._e:
            raise self._e
        return list(self._r or [])


class GeoFalso:
    def __init__(self, local=None):
        self.local = local or Local("Cacilhas", Coordenada(38.6877, -9.1482))

    def procurar_um(self, texto):
        return self.local

    def inverso(self, c):
        return Local("A minha localização", c)


@pytest.fixture
def cfg(tmp_path):
    return Configuracao(piaget=PIAGET, ficheiro_utilizador=tmp_path / "u.json", cache_dir=tmp_path)


def servico(provedores, cfg, **kw):
    loc = LocalizadorUtilizador(GeoFalso(), ArmazemMoradas(cfg.ficheiro_utilizador), cfg)
    return ServicoRotas(provedores, cfg, loc, **kw)


def test_ir_para_piaget_usa_destino_predefinido(cfg):
    tp = Falso("g", [Modo.TRANSPORTE_PUBLICO], [percurso("a", 30)])
    r = servico([tp], cfg).ir_para_piaget((38.7412, -9.1663), modos=[Modo.TRANSPORTE_PUBLICO])
    assert r.pedido.destino == PIAGET and r.pedido.cenario == Cenario.IR_PARA_PIAGET
    assert len(r.percursos) == 1 and not r.avisos


def test_regressar_a_casa_inverte_sentido(cfg):
    s = servico([Falso("g", [Modo.CARRO], [percurso("a", 20, Modo.CARRO)])], cfg)
    with pytest.raises(ErroLocalizacao):          # ainda sem casa
        s.regressar_a_casa(modos=[Modo.CARRO])
    casa = s.localizador.definir_casa("Cacilhas")
    r = s.regressar_a_casa(modos=[Modo.CARRO])
    assert r.pedido.origem == PIAGET and r.pedido.destino == casa and r.pedido.cenario == Cenario.REGRESSAR_CASA


def test_casa_persiste_em_disco(cfg):
    servico([], cfg).localizador.definir_casa("Cacilhas")
    assert servico([], cfg).localizador.casa().nome == "Cacilhas"  # novo serviço, mesmo ficheiro


def test_outro_percurso_aceita_texto_coordenadas_e_local(cfg):
    s = servico([Falso("g", [Modo.A_PE], [percurso("a", 10, Modo.CARRO)])], cfg)
    r = s.outro_percurso("Cacilhas", Coordenada(38.64, -9.23), modos=[Modo.A_PE])
    assert r.pedido.origem.nome == "Cacilhas" and r.pedido.destino.nome == "Local selecionado"
    assert s.outro_percurso(SETE_RIOS, PIAGET, modos=[Modo.A_PE]).pedido.origem == SETE_RIOS


def test_fonte_a_falhar_passa_a_reserva_e_regista_aviso(cfg):
    mau = Falso("fonte_a", [Modo.TRANSPORTE_PUBLICO], erro=ErroFonteExterna("Fonte A", "sem rede"))
    bom = Falso("gtfs", [Modo.TRANSPORTE_PUBLICO], [percurso("b", 40)])
    r = servico([mau, bom], cfg).ir_para_piaget(SETE_RIOS, modos=[Modo.TRANSPORTE_PUBLICO])
    assert [p.id for p in r.percursos] == ["b"]
    assert any("fonte_a" in a for a in r.avisos)


def test_sem_percurso_nao_rebenta(cfg):
    r = servico([Falso("g", [Modo.TRANSPORTE_PUBLICO], [])], cfg).ir_para_piaget(
        SETE_RIOS, modos=[Modo.TRANSPORTE_PUBLICO])
    assert r.vazio and r.mais_rapido() is None and any("Sem percursos" in a for a in r.avisos)
    r.to_dict()  # serializável mesmo vazio


def test_erro_inesperado_numa_fonte_nao_derruba_o_pedido(cfg):
    r = servico([Falso("bug", [Modo.CARRO], erro=KeyError("x")), Falso("ok", [Modo.CARRO], [percurso("c", 9, Modo.CARRO)])],
                cfg).ir_para_piaget(SETE_RIOS, modos=[Modo.CARRO])
    assert len(r.percursos) == 1 and any("inesperado" in a for a in r.avisos)


def test_origem_igual_ao_destino(cfg):
    r = servico([Falso("g", [Modo.A_PE], [percurso("a", 1)])], cfg).ir_para_piaget(PIAGET.coordenada)
    assert r.vazio and "mesmo sítio" in r.avisos[0]


def test_ordenado_por_duracao_e_criterios(cfg):
    ps = [percurso("lento", 50, transbordos=0), percurso("rapido", 20, transbordos=2), percurso("medio", 30, transbordos=1)]
    r = servico([Falso("g", [Modo.TRANSPORTE_PUBLICO], ps)], cfg).ir_para_piaget(SETE_RIOS, modos=[Modo.TRANSPORTE_PUBLICO])
    assert [p.id for p in r.percursos] == ["rapido", "medio", "lento"]
    assert r.ordenados("transbordos")[0].id == "lento" and r.mais_rapido().id == "rapido"
    with pytest.raises(ValueError):
        r.ordenados("xpto")


def test_custo_de_combustivel_so_com_valores_do_utilizador(cfg, tmp_path):
    carro = lambda: [percurso("c", 20, Modo.CARRO)]
    r = servico([Falso("g", [Modo.CARRO], carro())], cfg).ir_para_piaget(SETE_RIOS, modos=[Modo.CARRO])
    assert r.percursos[0].custo_estimado_eur is None
    cfg2 = Configuracao(piaget=PIAGET, consumo_l_100km=6.0, preco_combustivel_eur_l=1.8,
                        ficheiro_utilizador=tmp_path / "u2.json", cache_dir=tmp_path)
    r = servico([Falso("g", [Modo.CARRO], carro())], cfg2).ir_para_piaget(SETE_RIOS, modos=[Modo.CARRO])
    assert r.percursos[0].custo_estimado_eur == pytest.approx(5.0 * 6 / 100 * 1.8, abs=0.01)  # 5 km


def test_reserva_a_pe_marcada_como_estimativa(cfg):
    r = servico([EstimativaAPe()], cfg).ir_para_piaget((38.6700, -9.1769), modos=[Modo.A_PE])
    p = r.percursos[0]
    assert p.qualidade == QualidadeDados.ESTIMATIVA and p.passos[0].estimativa and p.notas


def test_atualizar_posicao_recalcula_a_partir_de_agora(cfg):
    prov = Falso("g", [Modo.CARRO], [percurso("c", 9, Modo.CARRO)])
    s = servico([prov], cfg)
    r1 = s.ir_para_piaget(SETE_RIOS, modos=[Modo.CARRO])
    r2 = s.atualizar_posicao(r1, (38.70, -9.15))
    assert r2.pedido.origem.coordenada == Coordenada(38.70, -9.15) and r2.pedido.destino == PIAGET and prov.chamadas == 2


def test_serializacao_json_completa(cfg):
    import json
    r = servico([Falso("g", [Modo.TRANSPORTE_PUBLICO], [percurso("a", 30)])], cfg).ir_para_piaget(
        SETE_RIOS, modos=[Modo.TRANSPORTE_PUBLICO])
    json.dumps(r.to_dict())


def test_chegar_ate_e_partida_sao_exclusivos():
    from tests.conftest import dt, pedido
    with pytest.raises(ValueError):
        pedido(partida=dt(8), chegada_ate=dt(9))
