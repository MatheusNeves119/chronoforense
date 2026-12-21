"""Central multimídia / TCU veicular: Bluetooth (HFP/PBAP), GNSS, ignição, USB e comandos remotos."""

from __future__ import annotations

import re

from .base import Parser, register


@register
class VehicleParser(Parser):
    name = "vehicle"
    label = "Veículo (central multimídia / TCU)"
    device_kind = "veiculo"
    content_hints = re.compile(
        r"\b(?:TCU|IVI|HU|infotainment|Ignition|PBAP|HFP|Phonebook|Remote command|Door (?:un)?lock|Route SET|Arrived|CAN|VIN)\b",
        re.I,
    )
    path_hints = re.compile(r"veic|vehicle|carro|car[_-]|tcu|ivi|multimidia|infotain|headunit", re.I)
