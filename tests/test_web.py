"""Testes da interface web. Sem rede, sem Ollama: usa o serviço de demonstração e fontes simuladas.

Escritos com ``unittest`` para correrem com ``python -m pytest`` e com ``python -m unittest``.
"""
from __future__ import annotations

import json
import unittest

from piaget_ai.assistente import AssistenteSemIA
from piaget_ai.config import Configuracao
from piaget_ai.erros import ErroFonteExterna
from piaget_ai.fontes.estimativa import EstimativaAPe
from piaget_ai.rotas import ServicoRotas
from piaget_ai.web import PASTA_ESTATICA, criar_app
from piaget_ai.web_demo import LocalizadorDemo, ServicoDemo, codificar_polilinha, criar_app_demo

GPS = {"lat": 38.7412, "lon": -9.1663}


def post(client, url, corpo, **kw):
    return client.post(url, data=json.dumps(corpo), content_type="application/json", **kw)


class TestPolilinha(unittest.TestCase):
    def test_vetor_canonico(self):
        # exemplo da documentação do formato «encoded polyline»
        self.assertEqual(codificar_polilinha([(38.5, -120.2), (40.7, -120.95), (43.252, -126.453)]),
                         "_p~iF~ps|U_ulLnnqC_mqNvxq`@")


class TestPagina(unittest.TestCase):
    def setUp(self):
        self.c = criar_app_demo().test_client()

    def test_index_e_cabecalhos(self):
        with self.c.get("/") as r:
            self.assertEqual(r.status_code, 200)
            self.assertIn("text/html", r.content_type)
            self.assertIn("Piaget AI", r.get_data(as_text=True))
            self.assertIn("default-src 'self'", r.headers["Content-Security-Policy"])
            self.assertEqual(r.headers["X-Content-Type-Options"], "nosniff")

    def test_index_nao_usa_innerhtml(self):
        # dados vindos de APIs externas (alertas, moradas) nunca podem ser injetados como HTML
        html = (PASTA_ESTATICA / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("innerHTML", html)
        self.assertNotIn("insertAdjacentHTML", html)
        self.assertNotIn("document.write", html)

    def test_atribuicao_osm_presente(self):
        self.assertIn("OpenStreetMap contributors", (PASTA_ESTATICA / "index.html").read_text(encoding="utf-8"))

    def test_saude_e_404_json(self):
        self.assertTrue(self.c.get("/api/saude").get_json()["ok"])
        r = self.c.get("/api/nao-existe")
        self.assertEqual(r.status_code, 404)
        self.assertIn("erro", r.get_json())

    def test_host_estranho_recusado(self):
        r = self.c.get("/api/saude", headers={"Host": "evil.example.com"})
        self.assertEqual(r.status_code, 400)

    def test_host_localhost_com_porta_aceite(self):
        self.assertEqual(self.c.get("/api/saude", headers={"Host": "localhost:8000"}).status_code, 200)
        self.assertEqual(self.c.get("/api/saude", headers={"Host": "127.0.0.1:8000"}).status_code, 200)
        self.assertEqual(self.c.get("/api/saude", headers={"Host": "[::1]:8000"}).status_code, 200)

    def test_verificacao_de_host_pode_ser_desligada(self):
        s = ServicoDemo()
        app = criar_app(servico=s, config=s.config, hosts_permitidos=None,
                        assistente_factory=lambda _s: AssistenteSemIA())
        self.assertEqual(app.test_client().get("/api/saude", headers={"Host": "192.168.1.5:8000"}).status_code, 200)


class TestEstadoECasa(unittest.TestCase):
    def setUp(self):
        self.c = criar_app_demo().test_client()

    def test_estado_inicial(self):
        d = self.c.get("/api/estado").get_json()
        self.assertIsNone(d["casa"])
        self.assertTrue(d["demo"])
        self.assertIn("Piaget", d["piaget"]["nome"])
        self.assertAlmostEqual(d["piaget"]["lat"], 38.6664, places=4)

    def test_guardar_casa(self):
        r = post(self.c, "/api/casa", {"morada": "Rua X, Seixal"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("Seixal", r.get_json()["casa"]["nome"])
        self.assertIsNotNone(self.c.get("/api/estado").get_json()["casa"])

    def test_casa_sem_morada(self):
        self.assertEqual(post(self.c, "/api/casa", {"morada": "   "}).status_code, 400)
        self.assertEqual(post(self.c, "/api/casa", {}).status_code, 400)
        self.assertEqual(post(self.c, "/api/casa", {"morada": 123}).status_code, 400)

    def test_casa_morada_demasiado_longa(self):
        self.assertEqual(post(self.c, "/api/casa", {"morada": "x" * 301}).status_code, 400)


class TestRotas(unittest.TestCase):
    def setUp(self):
        self.c = criar_app_demo().test_client()

    def test_ir_para_piaget_por_gps(self):
        r = post(self.c, "/api/rotas", {"cenario": "piaget", **GPS})
        self.assertEqual(r.status_code, 200)
        res = r.get_json()["resultado"]
        self.assertEqual({p["modo"] for p in res["percursos"]}, {"transporte_publico", "carro", "a_pe"})
        duracoes = [p["duracao_s"] for p in res["percursos"]]
        self.assertEqual(duracoes, sorted(duracoes))
        self.assertEqual(res["pedido"]["cenario"], "ir_para_piaget")
        self.assertAlmostEqual(res["pedido"]["origem"]["lat"], GPS["lat"], places=4)
        self.assertTrue(res["avisos"])  # o aviso de demonstração chega à interface

    def test_ir_para_piaget_por_morada(self):
        r = post(self.c, "/api/rotas", {"cenario": "piaget", "de": "Sete Rios, Lisboa"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["resultado"]["pedido"]["origem"]["nome"], "Sete Rios")

    def test_piaget_sem_origem(self):
        r = post(self.c, "/api/rotas", {"cenario": "piaget"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("localização", r.get_json()["erro"])

    def test_regressar_a_casa_sem_casa_pede_para_definir(self):
        r = post(self.c, "/api/rotas", {"cenario": "casa"})
        self.assertEqual(r.status_code, 422)
        self.assertIn("casa", r.get_json()["erro"].lower())

    def test_regressar_a_casa_com_casa(self):
        post(self.c, "/api/casa", {"morada": "Seixal"})
        r = post(self.c, "/api/rotas", {"cenario": "casa"})
        self.assertEqual(r.status_code, 200)
        res = r.get_json()["resultado"]
        self.assertEqual(res["pedido"]["destino"]["nome"], "Seixal")
        self.assertIn("Piaget", res["pedido"]["origem"]["nome"])

    def test_outro_percurso(self):
        r = post(self.c, "/api/rotas", {"cenario": "outro", "de": "Cacilhas", "para": "Costa da Caparica", "modos": ["pe"]})
        self.assertEqual(r.status_code, 200)
        ps = r.get_json()["resultado"]["percursos"]
        self.assertEqual([p["modo"] for p in ps], ["a_pe"])

    def test_outro_percurso_incompleto(self):
        self.assertEqual(post(self.c, "/api/rotas", {"cenario": "outro", "de": "Cacilhas"}).status_code, 400)
        self.assertEqual(post(self.c, "/api/rotas", {"cenario": "outro", "para": "Cacilhas"}).status_code, 400)

    def test_cenario_invalido(self):
        self.assertEqual(post(self.c, "/api/rotas", {"cenario": "voar"}).status_code, 400)
        self.assertEqual(post(self.c, "/api/rotas", {}).status_code, 400)

    def test_modos_invalidos(self):
        for modos in (["helicoptero"], "tp", [1], ["tp", None]):
            r = post(self.c, "/api/rotas", {"cenario": "piaget", **GPS, "modos": modos})
            self.assertEqual(r.status_code, 400, modos)

    def test_modos_vazios_usam_os_predefinidos(self):
        r = post(self.c, "/api/rotas", {"cenario": "piaget", **GPS, "modos": []})
        self.assertEqual(len(r.get_json()["resultado"]["percursos"]), 3)

    def test_gps_invalido(self):
        casos = [{"lat": "38.7", "lon": "-9.1"}, {"lat": 95, "lon": 0}, {"lat": 0, "lon": 200},
                 {"lat": 38.7}, {"lat": True, "lon": False}, {"lat": None, "lon": -9.1}]
        for gps in casos:
            r = post(self.c, "/api/rotas", {"cenario": "piaget", **gps})
            self.assertEqual(r.status_code, 400, gps)

    def test_gps_nan_recusado(self):
        r = self.c.post("/api/rotas", data='{"cenario":"piaget","lat":NaN,"lon":-9.1}', content_type="application/json")
        self.assertEqual(r.status_code, 400)

    def test_corpo_nao_json(self):
        self.assertEqual(self.c.post("/api/rotas", data="olá", content_type="text/plain").status_code, 400)
        self.assertEqual(self.c.post("/api/rotas", data="[1,2]", content_type="application/json").status_code, 400)
        self.assertEqual(self.c.post("/api/rotas", data="{mau", content_type="application/json").status_code, 400)

    def test_corpo_demasiado_grande(self):
        r = self.c.post("/api/rotas", data="x" * 70_000, content_type="application/json")
        self.assertEqual(r.status_code, 413)

    def test_get_em_rota_post(self):
        self.assertEqual(self.c.get("/api/rotas").status_code, 405)


class TestChat(unittest.TestCase):
    def setUp(self):
        self.c = criar_app_demo().test_client()

    def test_chat_sem_percurso(self):
        r = post(self.c, "/api/chat", {"texto": "olá"})
        self.assertEqual(r.status_code, 409)

    def test_chat_recomenda(self):
        post(self.c, "/api/rotas", {"cenario": "piaget", **GPS})
        r = post(self.c, "/api/chat", {"texto": "Qual é a maneira mais rápida?"})
        self.assertEqual(r.status_code, 200)
        resp = r.get_json()["resposta"]
        self.assertEqual(resp["origem"], "sem_ia")
        self.assertEqual(resp["percurso_recomendado_id"], "demo-carro")  # o mais curto dos fictícios
        self.assertIn("Recomendo", resp["texto"])

    def test_chat_preco_nao_inventa(self):
        post(self.c, "/api/rotas", {"cenario": "piaget", **GPS})
        resp = post(self.c, "/api/chat", {"texto": "Qual é o mais barato?"}).get_json()["resposta"]
        self.assertIsNone(resp["percurso_recomendado_id"])  # sem preços → não há recomendação

    def test_chat_texto_invalido(self):
        post(self.c, "/api/rotas", {"cenario": "piaget", **GPS})
        self.assertEqual(post(self.c, "/api/chat", {"texto": ""}).status_code, 400)
        self.assertEqual(post(self.c, "/api/chat", {"texto": "a" * 1001}).status_code, 400)
        self.assertEqual(post(self.c, "/api/chat", {"texto": 5}).status_code, 400)

    def test_limpar_chat_mantem_resultado(self):
        post(self.c, "/api/rotas", {"cenario": "piaget", **GPS})
        post(self.c, "/api/chat", {"texto": "olá"})
        self.assertEqual(post(self.c, "/api/chat/limpar", {}).status_code, 200)
        self.assertEqual(post(self.c, "/api/chat", {"texto": "olá"}).status_code, 200)

    def test_limpar_sem_conversa_nao_falha(self):
        self.assertEqual(post(self.c, "/api/chat/limpar", {}).status_code, 200)

    def test_sessoes_isoladas(self):
        outro = self.c.application.test_client()
        post(self.c, "/api/rotas", {"cenario": "piaget", **GPS})
        self.assertEqual(post(self.c, "/api/chat", {"texto": "olá"}).status_code, 200)
        self.assertEqual(post(outro, "/api/chat", {"texto": "olá"}).status_code, 409)

    def test_cookie_de_sessao_seguro(self):
        r = self.c.get("/api/estado")
        cookie = r.headers.get("Set-Cookie", "")
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)


class _ServicoComFalha(ServicoDemo):
    def __init__(self, erro):
        super().__init__()
        self._erro = erro

    def ir_para_piaget(self, *a, **k):
        raise self._erro


class TestErros(unittest.TestCase):
    def _cliente(self, erro):
        s = _ServicoComFalha(erro)
        app = criar_app(servico=s, config=s.config, assistente_factory=lambda _s: AssistenteSemIA())
        app.testing = False  # queremos o comportamento de produção (handlers), não a propagação
        return app.test_client()

    def test_erro_de_fonte_externa_nao_mostra_detalhes_tecnicos(self):
        c = self._cliente(ErroFonteExterna("OSRM", "ligação recusada em 10.0.0.5", 503))
        r = post(c, "/api/rotas", {"cenario": "piaget", **GPS})
        self.assertEqual(r.status_code, 502)
        msg = r.get_json()["erro"]
        self.assertIn("OSRM", msg)
        self.assertNotIn("10.0.0.5", msg)

    def test_erro_inesperado_nao_expoe_traceback(self):
        c = self._cliente(RuntimeError("segredo interno /home/x"))
        with self.assertLogs("piaget_ai.web", level="ERROR"):
            r = post(c, "/api/rotas", {"cenario": "piaget", **GPS})
        self.assertEqual(r.status_code, 500)
        self.assertNotIn("segredo", r.get_data(as_text=True))
        self.assertNotIn("Traceback", r.get_data(as_text=True))


class TestComServicoRotasReal(unittest.TestCase):
    """A interface ligada ao ``ServicoRotas`` verdadeiro (só com a fonte «a pé» offline)."""

    def test_fim_a_fim(self):
        cfg = Configuracao()
        servico = ServicoRotas([EstimativaAPe()], cfg, LocalizadorDemo(cfg), None)
        app = criar_app(servico=servico, assistente_factory=lambda _s: AssistenteSemIA())
        c = app.test_client()

        r = post(c, "/api/rotas", {"cenario": "piaget", **GPS, "modos": ["pe", "carro"]})
        self.assertEqual(r.status_code, 200)
        res = r.get_json()["resultado"]
        self.assertEqual([p["modo"] for p in res["percursos"]], ["a_pe"])
        self.assertEqual(res["percursos"][0]["qualidade_dados"], "estimativa")  # nunca passa por tempo real
        self.assertTrue(any("carro" in a for a in res["avisos"]))                # falha parcial → aviso
        json.dumps(res)                                                          # serializável

        resp = post(c, "/api/chat", {"texto": "Qual é a maneira mais rápida?"}).get_json()["resposta"]
        self.assertEqual(resp["percurso_recomendado_id"], res["percursos"][0]["id"])

    def test_origem_igual_ao_destino(self):
        cfg = Configuracao()
        servico = ServicoRotas([EstimativaAPe()], cfg, LocalizadorDemo(cfg), None)
        c = criar_app(servico=servico, assistente_factory=lambda _s: AssistenteSemIA()).test_client()
        r = post(c, "/api/rotas", {"cenario": "piaget", "lat": cfg.piaget.coordenada.lat, "lon": cfg.piaget.coordenada.lon})
        self.assertEqual(r.status_code, 200)
        res = r.get_json()["resultado"]
        self.assertEqual(res["percursos"], [])
        self.assertTrue(res["avisos"])


if __name__ == "__main__":
    unittest.main()
