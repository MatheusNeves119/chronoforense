"""Registros de voo (FlightPilot/UAV): decolagem, pouso, HOME point, mídia/EXIF, zona restrita e upload."""

from __future__ import annotations

import re

from ..core.timestamps import parse_timestamp
from ..models import Record
from .base import ParseOutput, Parser, message, register

_EXIF = re.compile(r"\bEXIF\b", re.I)
_EXIF_FILE = re.compile(r"\b(?:file|arquivo)\s*[=:]\s*\"?([\w.-]+\.(?:jpe?g|dng|mp4|mov))", re.I)
_EXIF_DTO = re.compile(r"\bDateTimeOriginal\s*[=:]\s*\"?(\d{4}:\d{2}:\d{2} \d{2}:\d{2}:\d{2}(?:[+-]\d{2}:\d{2})?)", re.I)


@register
class DroneParser(Parser):
    name = "drone"
    label = "Drone (FlightPilot / UAV)"
    device_kind = "drone"
    content_hints = re.compile(r"\b(?:FlightPilot|UAV|TAKEOFF|LANDING|HOME ?point|Motors? (?:START|STOP)|NFZ|RTH|OcuSync|gimbal|altitude|EXIF)\b", re.I)
    path_hints = re.compile(r"drone|uav|dji|flight|voo|mavic|phantom", re.I)

    def line(self, no: int, line: str, out: ParseOutput) -> Record | None:
        if _EXIF.search(line) and (dto := _EXIF_DTO.search(line)):
            parsed = parse_timestamp(dto[1])
            if parsed is not None:
                f = _EXIF_FILE.search(line)
                return Record(
                    no,
                    message(line),
                    parsed,
                    translation=f"Metadados EXIF da foto {f[1] if f else '(sem nome)'}: data/hora original registrada pela câmera"
                    + (" (sem fuso no EXIF)" if parsed.wall_ms is not None else ""),
                    category="Mídia e arquivos",
                    is_user=True,
                )
        return super().line(no, line, out)
