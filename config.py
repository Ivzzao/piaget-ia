"""Configuração: lê variáveis de ambiente (e ``.env`` se existir).

Nenhuma chave está no código. Copie ``.env.example`` para ``.env`` (que está no
``.gitignore``) e preencha os valores.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from .modelos import Coordenada, Local

# --------------------------------------------------------------------------- #
# Destino predefinido
# --------------------------------------------------------------------------- #
# Fonte: «Almada – Guia de Acolhimento a Estudantes do Piaget» (portal do
# estudante do Instituto Piaget): Avenida Jorge Peixinho, n.º 30, Quinta da
# Arreinela, 2805-059 Almada; GPS 38.6664, -9.1769.
# É a ÚNICA coordenada fixa do projeto (destino predefinido). Pode ser
# sobreposta por PIAGET_LAT / PIAGET_LON no .env.
PIAGET_MORADA = "Avenida Jorge Peixinho, n.º 30, Quinta da Arreinela, 2805-059 Almada"
PIAGET_LAT_PADRAO = 38.6664
PIAGET_LON_PADRAO = -9.1769


# IA local (Ollama): qwen3:4b tem a capacidade «tools» e ocupa ~2,5 GB (cabe em qualquer RTX 3050).
# Com 8 GB de VRAM pode experimentar OLLAMA_MODEL=qwen3:8b (~5,2 GB). Ver docs/INSTALACAO.md.
OLLAMA_URL_PADRAO = "http://localhost:11434"
MODELO_OLLAMA_PADRAO = "qwen3:4b"


def _carregar_dotenv() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:  # python-dotenv é opcional
        return
    load_dotenv()


def _float(nome: str) -> float | None:
    valor = os.getenv(nome, "").strip()
    if not valor:
        return None
    try:
        return float(valor.replace(",", "."))
    except ValueError:
        from .erros import ErroConfiguracao

        raise ErroConfiguracao(f"A variável {nome} deve ser um número (valor atual: {valor!r}).")


@dataclass(frozen=True)
class Configuracao:
    # IA local (Ollama): grátis, corre no próprio computador, sem chave
    ollama_url: str = OLLAMA_URL_PADRAO
    ollama_modelo: str = MODELO_OLLAMA_PADRAO
    ollama_timeout_s: float = 180.0      # o 1.º pedido carrega o modelo para a memória (pode demorar)
    ollama_num_ctx: int = 8192           # o Ollama usa 4096 por omissão em placas pequenas: fixamos de propósito
    ollama_manter_vivo: str = "10m"      # quanto tempo o modelo fica carregado entre perguntas

    # Rotas a pé/bicicleta/carro (OSRM sobre OpenStreetMap). None = servidor público da FOSSGIS.
    osrm_url_carro: str | None = None
    osrm_url_bicicleta: str | None = None
    osrm_url_a_pe: str | None = None

    # Nominatim (geocodificação): a política exige User-Agent identificativo
    nominatim_user_agent: str = "PiagetAI-ProjetoAcademico/0.1"
    nominatim_email: str | None = None

    # Carris Metropolitana (API aberta, sem chave)
    carris_api_base: str = "https://api.carrismetropolitana.pt/v2"

    # GTFS: lista de «nome=url_ou_caminho» (ver .env.example)
    gtfs_fontes: tuple[tuple[str, str], ...] = ()
    gtfs_raio_m: float = 20_000.0
    cache_dir: Path = field(default_factory=lambda: Path(".cache"))

    # Destino predefinido
    piaget: Local = field(
        default_factory=lambda: Local(
            "Instituto Piaget – Almada",
            Coordenada(PIAGET_LAT_PADRAO, PIAGET_LON_PADRAO),
            PIAGET_MORADA,
        )
    )

    # Ficheiro onde se guarda a morada de casa do utilizador
    ficheiro_utilizador: Path = field(default_factory=lambda: Path(".dados_utilizador.json"))

    # Custo estimado de carro (só calculado se AMBOS estiverem definidos)
    consumo_l_100km: float | None = None
    preco_combustivel_eur_l: float | None = None

    timeout_s: float = 10.0

    @classmethod
    def carregar(cls) -> "Configuracao":
        _carregar_dotenv()
        gtfs: list[tuple[str, str]] = []
        bruto = os.getenv("GTFS_FONTES", "").strip()
        carris_base = os.getenv("CARRIS_API_BASE", cls.carris_api_base).rstrip("/")
        if not bruto:   # por omissão: feed GTFS aberto da Carris Metropolitana (sem chave)
            bruto = f"cm={carris_base}/gtfs"
        elif bruto.lower() in ("desligado", "off", "nenhum"):
            bruto = ""
        for item in bruto.split(";"):
            item = item.strip()
            if not item:
                continue
            if "=" not in item:
                from .erros import ErroConfiguracao

                raise ErroConfiguracao("GTFS_FONTES: use o formato nome=url_ou_caminho;nome2=…")
            nome, destino = item.split("=", 1)
            gtfs.append((nome.strip(), destino.strip()))

        lat = _float("PIAGET_LAT")
        lon = _float("PIAGET_LON")
        piaget = Local(
            "Instituto Piaget – Almada",
            Coordenada(lat if lat is not None else PIAGET_LAT_PADRAO, lon if lon is not None else PIAGET_LON_PADRAO),
            PIAGET_MORADA,
        )
        return cls(
            ollama_url=os.getenv("OLLAMA_URL", "").strip().rstrip("/") or OLLAMA_URL_PADRAO,
            ollama_modelo=os.getenv("OLLAMA_MODEL", "").strip() or MODELO_OLLAMA_PADRAO,
            ollama_timeout_s=_float("OLLAMA_TIMEOUT_S") or cls.ollama_timeout_s,
            ollama_num_ctx=int(_float("OLLAMA_NUM_CTX") or cls.ollama_num_ctx),
            ollama_manter_vivo=os.getenv("OLLAMA_KEEP_ALIVE", "").strip() or cls.ollama_manter_vivo,
            osrm_url_carro=os.getenv("OSRM_URL_CARRO", "").strip().rstrip("/") or None,
            osrm_url_bicicleta=os.getenv("OSRM_URL_BICICLETA", "").strip().rstrip("/") or None,
            osrm_url_a_pe=os.getenv("OSRM_URL_A_PE", "").strip().rstrip("/") or None,
            nominatim_user_agent=os.getenv("NOMINATIM_USER_AGENT", cls.nominatim_user_agent),
            nominatim_email=os.getenv("NOMINATIM_EMAIL") or None,
            carris_api_base=carris_base,
            gtfs_fontes=tuple(gtfs),
            gtfs_raio_m=_float("GTFS_RAIO_M") or cls.gtfs_raio_m,
            cache_dir=Path(os.getenv("CACHE_DIR", ".cache")),
            piaget=piaget,
            ficheiro_utilizador=Path(os.getenv("FICHEIRO_UTILIZADOR", ".dados_utilizador.json")),
            consumo_l_100km=_float("CONSUMO_L_100KM"),
            preco_combustivel_eur_l=_float("PRECO_COMBUSTIVEL_EUR_L"),
            timeout_s=_float("TIMEOUT_S") or cls.timeout_s,
        )
