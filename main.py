#!/usr/bin/env python3
"""Linha de comandos do Piaget AI (Fases 1 e 2).

Exemplos
--------
    python main.py piaget --lat 38.7069 --lon -9.1360      # A) GPS → Piaget
    python main.py piaget --de "Sete Rios, Lisboa"         # A) por morada
    python main.py casa --definir "Rua X, Seixal"          # guardar casa
    python main.py casa                                    # B) Piaget → casa
    python main.py rota --de "Cacilhas" --para "Costa da Caparica"   # C)
    python main.py piaget --lat 38.70 --lon -9.13 --json   # saída JSON (para a interface/IA)
    python main.py diagnostico                             # testar ligações às APIs
    python main.py chat --lat 38.7069 --lon -9.1360        # conversar com a IA sobre os percursos
    python main.py chat --casa                             # idem, a partir do Piaget até casa
    python main.py web                                     # interface gráfica no navegador
    python main.py web --demo                              # idem, com dados fictícios (sem internet)
    python main.py                                         # menu interativo
"""

from __future__ import annotations

import argparse
import json
import sys

from piaget_ai.config import Configuracao
from piaget_ai.erros import ErroPiagetAI
from piaget_ai.formatar import texto_resultado
from piaget_ai.modelos import Local, Modo, ResultadoRotas
from piaget_ai.rotas import ServicoRotas

_MODOS = {"tp": Modo.TRANSPORTE_PUBLICO, "carro": Modo.CARRO, "pe": Modo.A_PE, "bicicleta": Modo.BICICLETA}


def _modos(valor: str | None) -> tuple[Modo, ...]:
    if not valor:
        return (Modo.TRANSPORTE_PUBLICO, Modo.CARRO, Modo.A_PE)
    try:
        return tuple(_MODOS[m.strip()] for m in valor.split(","))
    except KeyError as exc:
        raise SystemExit(f"Modo inválido {exc}. Use: {', '.join(_MODOS)}")


def _mostrar(res: ResultadoRotas, como_json: bool) -> None:
    if como_json:
        print(json.dumps(res.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(texto_resultado(res))


def _origem_de_args(args, servico: ServicoRotas) -> Local | str:
    if args.lat is not None and args.lon is not None:
        # Na aplicação final estas coordenadas vêm do GPS do navegador/telemóvel.
        return servico.localizador.de_gps(args.lat, args.lon)  # type: ignore[union-attr]
    if args.de:
        return args.de
    raise SystemExit("Indique --lat/--lon (GPS) ou --de «morada».")


def diagnostico(cfg: Configuracao) -> int:
    """Testa as ligações reais às APIs e mostra a estrutura dos dados (para validar campos)."""
    from piaget_ai.fontes.carris_metropolitana import ClienteCarrisMetropolitana

    print("== Configuração ==")
    print("Rotas carro/a pé/bici: OpenStreetMap/OSRM (grátis, sem chave)")
    print(f"GTFS (transportes):    {', '.join(n for n, _ in cfg.gtfs_fontes) or 'desligado'}")
    from piaget_ai.assistente import AssistenteOllama
    ok, msg = AssistenteOllama(cfg.ollama_modelo, cfg.ollama_url).verificar()
    print(f"IA local (Ollama):     {'✅' if ok else '❌'} {msg}")
    print(f"Destino predefinido:   {cfg.piaget.nome} {cfg.piaget.coordenada}")

    print("\n== OpenStreetMap/OSRM (rota a pé de teste: Piaget → ~1 km) ==")
    try:
        from piaget_ai.fontes.osm_routes import RotasOSM
        from piaget_ai.modelos import Coordenada, Local, Modo, PedidoRota
        outro = Local("Teste", Coordenada(cfg.piaget.coordenada.lat + 0.005, cfg.piaget.coordenada.lon + 0.005))
        [p] = RotasOSM(user_agent=cfg.nominatim_user_agent, timeout=cfg.timeout_s).calcular(
            PedidoRota(cfg.piaget, outro, (Modo.A_PE,), max_alternativas=1), Modo.A_PE)[:1]
        print(f"✅ {round(p.duracao_s / 60)} min, {round(p.distancia_m or 0)} m, {len(p.passos)} passos")
    except Exception as exc:  # diagnóstico: mostra qualquer falha
        print(f"❌ {exc}")

    print("\n== Carris Metropolitana (API aberta, sem chave) ==")
    cm = ClienteCarrisMetropolitana(cfg.carris_api_base, timeout=cfg.timeout_s)
    codigo = 0
    for nome, fn in (("paragens", cm.paragens), ("veículos", cm.veiculos), ("alertas", cm.alertas)):
        try:
            dados = fn()
            print(f"[OK] {nome}: {len(dados)} registos")
        except ErroPiagetAI as exc:
            print(f"[FALHA] {nome}: {exc}")
            codigo = 1
    try:
        perto = cm.paragem_mais_proxima(cfg.piaget.coordenada, 600)
        if perto:
            cheg = cm.chegadas_paragem(perto.id)
            print(f"[OK] chegadas em «{perto.nome}» ({perto.id}): {len(cheg)} registos")
            em_direto = [c for c in cheg if c.estimado]
            print(f"     com previsão em tempo real: {len(em_direto)}")
        else:
            print("[AVISO] nenhuma paragem a ≤600 m do Piaget")
    except (ErroPiagetAI, ValueError) as exc:
        print(f"[FALHA] chegadas: {exc}")
        codigo = 1
    return codigo


def conversar(servico: ServicoRotas, resultado: ResultadoRotas, cfg: Configuracao) -> None:
    """Chat de texto com o assistente (a interface gráfica fará o equivalente com ``Conversa``)."""
    from piaget_ai.assistente import Conversa, criar_assistente

    assistente = criar_assistente(cfg, servico=servico)
    conversa = Conversa(assistente, resultado)
    modo = f"IA local ({cfg.ollama_modelo}; se o Ollama não estiver a correr, responde sem IA)"
    print(texto_resultado(resultado))
    print(f"\n💬 Assistente: {modo}. Escreva a pergunta (linha vazia ou «sair» termina).")
    while True:
        try:
            pergunta = input("\nTu> ").strip()
        except (EOFError, KeyboardInterrupt):
            return
        if not pergunta or pergunta.lower() == "sair":
            return
        resp = conversa.perguntar(pergunta)
        if resp.aviso:
            print(f"⚠️  {resp.aviso}")
        print(f"Piaget AI> {resp.texto}")


def interativo(servico: ServicoRotas, como_json: bool) -> None:
    print("=== 🎓 Piaget AI – como chegar ao Instituto Piaget (Almada) ===")
    while True:
        print("\nA) Ir para o Piaget   B) Regressar a casa   C) Outro percurso   D) Definir casa   S) Sair")
        op = input("> ").strip().lower()
        try:
            if op == "a":
                res = servico.ir_para_piaget(input("A tua localização (morada): ").strip())
            elif op == "b":
                res = servico.regressar_a_casa()
            elif op == "c":
                res = servico.outro_percurso(input("Origem: ").strip(), input("Destino: ").strip())
            elif op == "d":
                casa = servico.localizador.definir_casa(input("Morada de casa: ").strip())  # type: ignore[union-attr]
                print(f"Casa guardada: {casa.nome}")
                continue
            elif op == "s":
                return
            else:
                continue
            _mostrar(res, como_json)
        except ErroPiagetAI as exc:
            print(f"❌ {exc.mensagem_utilizador}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Piaget AI – rotas até ao Instituto Piaget de Almada")
    ap.add_argument("--json", action="store_true", help="saída em JSON")
    # permite também «main.py piaget ... --json» (depois do subcomando)
    comum = argparse.ArgumentParser(add_help=False)
    comum.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="saída em JSON")
    sub = ap.add_subparsers(dest="cmd")

    p_piaget = sub.add_parser("piaget", help="A) ir para o Piaget", parents=[comum])
    p_piaget.add_argument("--lat", type=float)
    p_piaget.add_argument("--lon", type=float)
    p_piaget.add_argument("--de", help="morada de origem")
    p_piaget.add_argument("--modos", help="lista: tp,carro,pe,bicicleta")

    p_casa = sub.add_parser("casa", help="B) regressar a casa (ou --definir)", parents=[comum])
    p_casa.add_argument("--definir", metavar="MORADA")
    p_casa.add_argument("--modos")

    p_rota = sub.add_parser("rota", help="C) outro percurso", parents=[comum])
    p_rota.add_argument("--de", required=True)
    p_rota.add_argument("--para", required=True)
    p_rota.add_argument("--modos")

    p_chat = sub.add_parser("chat", help="conversar com a IA sobre os percursos")
    p_chat.add_argument("--lat", type=float)
    p_chat.add_argument("--lon", type=float)
    p_chat.add_argument("--de", help="morada de origem")
    p_chat.add_argument("--casa", action="store_true", help="percurso Piaget → casa (em vez de ir para o Piaget)")
    p_chat.add_argument("--modos")

    sub.add_parser("diagnostico", help="testa as APIs configuradas")

    p_web = sub.add_parser("web", help="interface gráfica no navegador")
    p_web.add_argument("--host", default="127.0.0.1", help="endereço (por omissão só este computador)")
    p_web.add_argument("--porta", type=int, default=8000)
    p_web.add_argument("--demo", action="store_true", help="dados fictícios, sem rede nem Ollama")

    args = ap.parse_args(argv)

    if args.cmd == "web":   # a interface cria o seu próprio ServicoRotas
        try:
            from piaget_ai.web import executar
        except ImportError:
            print("❌ Falta o Flask. Instale com: pip install -r requirements.txt", file=sys.stderr)
            return 1
        executar(args.host, args.porta, args.demo)
        return 0

    cfg = Configuracao.carregar()

    if args.cmd == "diagnostico":
        return diagnostico(cfg)

    servico = ServicoRotas.criar(cfg)
    try:
        if args.cmd is None:
            interativo(servico, args.json)
        elif args.cmd == "piaget":
            _mostrar(servico.ir_para_piaget(_origem_de_args(args, servico), modos=_modos(args.modos)), args.json)
        elif args.cmd == "casa":
            if args.definir:
                casa = servico.localizador.definir_casa(args.definir)  # type: ignore[union-attr]
                print(f"Casa guardada: {casa.nome} ({casa.coordenada.lat:.5f}, {casa.coordenada.lon:.5f})")
            else:
                _mostrar(servico.regressar_a_casa(modos=_modos(args.modos)), args.json)
        elif args.cmd == "chat":
            if args.casa:
                res = servico.regressar_a_casa(modos=_modos(args.modos))
            else:
                res = servico.ir_para_piaget(_origem_de_args(args, servico), modos=_modos(args.modos))
            conversar(servico, res, cfg)
        elif args.cmd == "rota":
            _mostrar(servico.outro_percurso(args.de, args.para, modos=_modos(args.modos)), args.json)
    except ErroPiagetAI as exc:
        print(f"❌ {exc.mensagem_utilizador}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
