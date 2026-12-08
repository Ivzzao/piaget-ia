"""Entrada WSGI para alojamento no Render.

O Render define RENDER_EXTERNAL_HOSTNAME e PORT. O Ollama não é executado
neste serviço; sem um Ollama remoto, o assistente usa a reserva sem IA.
"""
import os

from piaget_ai.web import criar_app

hostname = os.getenv("RENDER_EXTERNAL_HOSTNAME")
permitidos = frozenset({hostname}) if hostname else None
app = criar_app(hosts_permitidos=permitidos)
