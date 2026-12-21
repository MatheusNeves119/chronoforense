"""Relógio inteligente (Wear OS): batimentos, SpO2, corrida com GNSS, NFC, perda de link BT e sono."""

from __future__ import annotations

import re

from .base import Parser, register


@register
class SmartwatchParser(Parser):
    name = "smartwatch"
    label = "Smartwatch (Wear OS)"
    device_kind = "smartwatch"
    content_hints = re.compile(r"\b(?:Wear ?OS|HeartRate|bpm|SpO2|Workout\w*|Steps|Sleep|link (?:loss|lost)|NFC|WearableService|companion)\b", re.I)
    path_hints = re.compile(r"watch|relogio|wear|smartwatch|galaxy[_-]?watch|pixel[_-]?watch", re.I)
