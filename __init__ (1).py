"""Piaget AI – motor de rotas para chegar ao Instituto Piaget de Almada.

Fase 1 (esta): rotas, localização e dados dinâmicos.
Fase 2: IA (``piaget_ai.assistente``: ``criar_assistente`` e ``Conversa``; núcleo em ``piaget_ai.ia``).
Fase 3: interface gráfica (consome ``ServicoRotas`` e ``ResultadoRotas.to_dict()``).
"""

from .modelos import (
    Alerta,
    Cenario,
    ChegadaTempoReal,
    Coordenada,
    Local,
    Modo,
    ModoPasso,
    Passo,
    Percurso,
    PedidoRota,
    QualidadeDados,
    ResultadoRotas,
)
from .assistente import Conversa, criar_assistente
from .ia import RespostaIA
from .rotas import ServicoRotas

__all__ = [
    "Alerta",
    "Cenario",
    "ChegadaTempoReal",
    "Coordenada",
    "Local",
    "Modo",
    "ModoPasso",
    "Passo",
    "Percurso",
    "PedidoRota",
    "QualidadeDados",
    "ResultadoRotas",
    "ServicoRotas",
    "Conversa",
    "RespostaIA",
    "criar_assistente",
]
__version__ = "0.2.0"
