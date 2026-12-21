"""Registro automático de parsers: cada módulo registra sua classe com ``@register`` e a escolha é
feita pela maior pontuação de ``detect(caminho, início do conteúdo)``."""

from __future__ import annotations

from . import android, drone, ios, smartwatch, vehicle, windows  # noqa: F401  (registro via import)
from .base import ParseOutput, Parser, SourceText, registered
from .generic import GenericParser

HEAD_CHARS = 16_384


def select_parser(path: str, text: str) -> Parser:
    head = text[:HEAD_CHARS]
    best: type[Parser] = GenericParser
    best_score = GenericParser.detect(path, head)
    for cls in registered():
        score = cls.detect(path, head)
        if score > best_score:
            best, best_score = cls, score
    return best()


__all__ = ["GenericParser", "ParseOutput", "Parser", "SourceText", "registered", "select_parser"]
