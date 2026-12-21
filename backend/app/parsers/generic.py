from __future__ import annotations

from .base import Parser


class GenericParser(Parser):
    """Fallback para qualquer log de texto com carimbo de tempo reconhecível."""

    name = "generic"
    label = "Texto genérico com carimbo de tempo"

    @classmethod
    def detect(cls, path: str, head: str) -> float:
        return 0.01
