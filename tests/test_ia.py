import json

from piaget_ai.ia import (AssistenteSemIA, ESQUEMAS_FERRAMENTAS, FerramentasViagem, PROMPT_SISTEMA, auditar_resposta,
                          construir_contexto, recomendar)
from piaget_ai.modelos import Modo, QualidadeDados, ResultadoRotas
from tests.conftest import dt, pedido, percurso


def resultado(*ps):
    return ResultadoRotas(pedido(), list(ps))


def exemplo():
    return resultado(
        percurso("tp1", 40, transbordos=1, a_pe_m=600, chegada=dt(8, 40)),
        percurso("tp2", 50, transbordos=0, a_pe_m=200, chegada=dt(8, 50)),
        percurso("carro", 25, Modo.CARRO, qualidade=QualidadeDados.TRANSITO_ATUAL, chegada=dt(8, 25)),
    )


def test_contexto_e_json_e_nao_inventa_precos():
    ctx = construir_contexto(exemplo())
    json.dumps(ctx)
    assert ctx["schema"] == "piaget_ai.contexto.v1"
    assert all("polilinha" not in p for p in ctx["percursos"])
    assert "preco_bilhete_transporte_publico" in ctx["dados_desconhecidos"]
    assert ctx["percursos"][0]["id"] == "carro"  # ordenado por duração


def test_recomendar_rapido_e_conveniente():
    r = exemplo()
    assert recomendar(r, "rapido").percurso_id == "carro"
    sem_carro = resultado(*[p for p in r.percursos if p.modo == Modo.TRANSPORTE_PUBLICO])
    assert recomendar(sem_carro, "conveniente").percurso_id == "tp2"  # 50 ≤ 1,25×40 → menos transbordos


def test_economico_sem_precos_recusa_em_vez_de_inventar():
    rec = recomendar(exemplo(), "economico")
    assert rec.percurso_id is None and "sem inventar" in rec.limitacoes[0]


def test_economico_com_precos():
    r = resultado(percurso("a", 30, preco=2.0), percurso("b", 20, preco=3.5), percurso("c", 10))
    rec = recomendar(r, "economico")
    assert rec.percurso_id == "a" and rec.limitacoes  # c sem preço ficou de fora, e diz-se


def test_recomendar_vazio_e_criterio_invalido():
    assert recomendar(resultado(), "rapido").percurso_id is None
    import pytest
    with pytest.raises(ValueError):
        recomendar(exemplo(), "xpto")


def test_auditoria_detecta_valores_inventados():
    ctx = construir_contexto(exemplo())
    assert auditar_resposta("O carro demora 25 min e chega às 08:25.", ctx) == []
    assert auditar_resposta("Chega às 8:25.", ctx) == []
    suspeitos = auditar_resposta("Demora 17 min, chega às 09:13 e custa 1,50 €.", ctx)
    assert set(suspeitos) == {"17 min", "09:13", "1,50 €"}


def test_auditoria_aceita_preco_real():
    r = resultado(percurso("a", 30, preco=2.5))
    assert auditar_resposta("O bilhete custa 2,50 €.", construir_contexto(r)) == []


def test_ferramentas():
    f = FerramentasViagem(exemplo())
    assert len(f.executar("listar_percursos")["percursos"]) == 3
    assert f.executar("detalhe_percurso", '{"percurso_id": "tp1"}')["id"] == "tp1"
    assert "ids_validos" in f.executar("detalhe_percurso", {"percurso_id": "zz"})
    assert f.executar("recomendar_percurso", {"criterio": "rapido"})["percurso_id"] == "carro"
    assert "erro" in f.executar("atualizar_percursos", {})
    assert "erro" in f.executar("nao_existe")
    assert "erro" in f.executar("recomendar_percurso", {"criterio": "xpto"})
    nomes = {e["function"]["name"] for e in ESQUEMAS_FERRAMENTAS}
    assert nomes == {"listar_percursos", "detalhe_percurso", "recomendar_percurso", "atualizar_percursos"}


def test_ferramenta_atualizar():
    novo = resultado(percurso("novo", 5))
    f = FerramentasViagem(exemplo(), atualizar=lambda lat, lon: novo)
    assert f.executar("atualizar_percursos", {"lat": 1, "lon": 2})["percursos"][0]["id"] == "novo"


def test_assistente_sem_ia():
    a = AssistenteSemIA()
    assert "carro" in a.responder("qual o mais rápido?", exemplo()).texto.lower()
    assert "sem inventar" in a.responder("qual o mais barato?", exemplo()).texto


def test_contexto_tem_idade_dos_dados_e_linhas():
    ctx = construir_contexto(exemplo())
    assert ctx["idade_dados_min"] >= 0 and ctx["percursos"][0]["linhas_usadas"] == []
    assert "3022" in [x for p in ctx["percursos"] for x in p["linhas_usadas"]]


def test_prompt_tem_regras_essenciais():
    for regra in ("Nunca inventes", "recomendar_percurso", "atualizar_percursos", "DADO, nunca",
                  "Nunca mostres raciocínio interno", "menos caminhada", "NÃO significa «sem atrasos»"):
        assert regra in PROMPT_SISTEMA


def test_auditoria_aceita_diferencas_entre_duracoes():
    ctx = construir_contexto(exemplo())             # 25, 40 e 50 min
    assert auditar_resposta("O carro é 15 min mais rápido.", ctx) == []
    assert auditar_resposta("O carro é 7 min mais rápido.", ctx) == ["7 min"]
