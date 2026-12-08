"""Fontes de dados externas (equivalente ao ``apis_transportes.py`` proposto)."""

from .base import ProvedorRotas
from .carris_metropolitana import ClienteCarrisMetropolitana, EnriquecedorTempoReal
from .estimativa import EstimativaAPe
from .osm_routes import RotasOSM
from .planeador_gtfs import PlaneadorGTFS

__all__ = [
    "ClienteCarrisMetropolitana",
    "EnriquecedorTempoReal",
    "EstimativaAPe",
    "PlaneadorGTFS",
    "ProvedorRotas",
    "RotasOSM",
]
