"""Pequeno wrapper de HTTP: timeouts, repetição em falhas temporárias e
conversão de qualquer falha em ``ErroFonteExterna`` (a interface só precisa de
apanhar um tipo de erro)."""

from __future__ import annotations

import time
from typing import Any

import requests

from .erros import ErroFonteExterna

_ESTADOS_TEMPORARIOS = {429, 500, 502, 503, 504}


def pedir(
    sessao: requests.Session,
    metodo: str,
    url: str,
    *,
    fonte: str,
    timeout: float = 10.0,
    tentativas: int = 2,
    espera_s: float = 1.0,
    **kwargs: Any,
) -> requests.Response:
    """Faz um pedido HTTP; repete em erros temporários; levanta ``ErroFonteExterna``."""
    ultimo: Exception | None = None
    for n in range(1, tentativas + 1):
        try:
            resp = sessao.request(metodo, url, timeout=timeout, **kwargs)
        except requests.RequestException as exc:  # rede, DNS, timeout, SSL…
            ultimo = ErroFonteExterna(fonte, f"falha de rede: {exc.__class__.__name__}")
        else:
            if resp.status_code < 400:
                return resp
            if resp.status_code in _ESTADOS_TEMPORARIOS and n < tentativas:
                ultimo = ErroFonteExterna(fonte, "erro temporário", resp.status_code)
            else:
                corpo = resp.text[:300].replace("\n", " ")
                raise ErroFonteExterna(fonte, f"pedido recusado: {corpo}", resp.status_code)
        if n < tentativas:
            time.sleep(espera_s * n)
    assert ultimo is not None
    raise ultimo


def pedir_json(sessao: requests.Session, metodo: str, url: str, *, fonte: str, **kwargs: Any) -> Any:
    resp = pedir(sessao, metodo, url, fonte=fonte, **kwargs)
    try:
        return resp.json()
    except ValueError as exc:
        raise ErroFonteExterna(fonte, "resposta não é JSON válido") from exc
