"""Elos entre dispositivos e escala de força probatória (FORTE / MODERADO / FRACO).

Pontuação = peso do tipo de identificador + 1 se houver co-ocorrência temporal entre dispositivos
distintos dentro da janela. FORTE >= 3, MODERADO = 2, FRACO <= 1. A justificativa textual acompanha
cada elo para que o perito possa reproduzir e contestar o raciocínio.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from . import entities as ent


class Strength(StrEnum):
    FORTE = "FORTE"
    MODERADO = "MODERADO"
    FRACO = "FRACO"


RANK = {Strength.FORTE: 3, Strength.MODERADO: 2, Strength.FRACO: 1}

BASE_WEIGHT: dict[str, int] = {
    ent.IMEI: 3,
    ent.UDID: 3,
    ent.USB_SERIAL: 3,
    ent.MAC: 3,
    ent.EMAIL: 2,
    ent.PHONE: 2,
    ent.NAME: 1,
    ent.IP: 1,
    ent.COORD: 1,
}

BASE_REASON: dict[str, str] = {
    ent.IMEI: "IMEI válido (dígito verificador Luhn) identifica um aparelho celular específico",
    ent.UDID: "UDID identifica um iPhone/iPad específico",
    ent.USB_SERIAL: "número de série de dispositivo USB é atribuído pelo fabricante e tende a ser único",
    ent.MAC: "endereço de hardware (MAC/BD_ADDR) administrado globalmente pelo fabricante",
    ent.EMAIL: "conta de e-mail associa usuários/contas, mas pode ser usada em vários aparelhos",
    ent.PHONE: "número de telefone associa a linha/usuário, mas não um aparelho específico",
    ent.NAME: "nome de aparelho é editável pelo usuário e pode se repetir",
    ent.IP: "endereço IP privado/NAT é reutilizado por muitos aparelhos",
    ent.COORD: "coincidência de posição (~11 m) indica presença próxima, não identidade",
}


@dataclass(slots=True, frozen=True)
class Hit:
    device_id: int
    ts_utc: int | None


@dataclass(slots=True)
class Link:
    kind: str
    value: str
    devices: list[int]
    hits: int
    first_ms: int | None
    last_ms: int | None
    min_gap_ms: int | None
    score: int
    strength: Strength
    reasons: list[str] = field(default_factory=list)
    entity_id: int | None = None

    @property
    def justification(self) -> str:
        return "; ".join(self.reasons)


def min_cross_device_gap(hits: Iterable[Hit]) -> int | None:
    """Menor distância temporal entre ocorrências em dispositivos diferentes (O(n log n))."""
    timed = sorted((h.ts_utc, h.device_id) for h in hits if h.ts_utc is not None)
    best: int | None = None
    last_by_device: dict[int, int] = {}
    for ts, dev in timed:
        for other, other_ts in last_by_device.items():
            if other != dev:
                gap = ts - other_ts
                if best is None or gap < best:
                    best = gap
        last_by_device[dev] = ts
    return best


def _fmt_gap(ms: int) -> str:
    s = ms / 1000
    if s < 60:
        return f"{s:.0f} s"
    if s < 3600:
        return f"{s / 60:.1f} min"
    return f"{s / 3600:.1f} h"


def assess(kind: str, value: str, hits: list[Hit], window_min: float) -> Link | None:
    devices = sorted({h.device_id for h in hits})
    if len(devices) < 2:
        return None
    score = BASE_WEIGHT.get(kind, 1)
    reasons = [BASE_REASON.get(kind, "identificador comum")]
    if kind == ent.MAC and ent.is_randomized_mac(value):
        score = 1
        reasons[0] = "MAC administrado localmente (bit LAA): possivelmente aleatório/privado, identificador instável"
    if kind == ent.IP and ent.is_public_ip(value):
        score = 2
        reasons[0] = "endereço IP público compartilhado (mesma saída de rede em algum momento)"
    gap = min_cross_device_gap(hits)
    if gap is not None and gap <= window_min * 60_000:
        score += 1
        reasons.append(f"co-ocorrência temporal: registrado em dispositivos distintos com {_fmt_gap(gap)} de diferença (janela ±{window_min:g} min)")
    elif gap is not None:
        reasons.append(f"sem co-ocorrência na janela (menor distância entre dispositivos: {_fmt_gap(gap)})")
    else:
        reasons.append("visto apenas em metadados/inventário (sem carimbo de tempo)")
    if len(devices) >= 3:
        reasons.append(f"presente em {len(devices)} dispositivos")
    strength = Strength.FORTE if score >= 3 else Strength.MODERADO if score == 2 else Strength.FRACO
    times = [h.ts_utc for h in hits if h.ts_utc is not None]
    return Link(kind, value, devices, len(hits), min(times, default=None), max(times, default=None), gap, score, strength, reasons)


def correlate(hits_by_entity: Mapping[tuple[str, str], list[Hit]], window_min: float = 5) -> list[Link]:
    links = [link for (kind, value), hits in hits_by_entity.items() if (link := assess(kind, value, hits, window_min))]
    links.sort(key=lambda link: (-RANK[link.strength], -len(link.devices), -link.score, -link.hits, link.kind, link.value))
    return links


def links_from_rows(hit_rows: Iterable[Mapping[str, Any]], window_min: float = 5) -> list[Link]:
    """``hit_rows``: dicionários com entity_id, kind, value, device_id e ts_utc (None para metadados)."""
    grouped: dict[tuple[str, str], list[Hit]] = defaultdict(list)
    ids: dict[tuple[str, str], int] = {}
    for r in hit_rows:
        key = (r["kind"], r["value"])
        grouped[key].append(Hit(r["device_id"], r["ts_utc"]))
        ids[key] = r["entity_id"]
    links = correlate(grouped, window_min)
    for link in links:
        link.entity_id = ids.get((link.kind, link.value))
    return links


@dataclass(slots=True)
class MatrixCell:
    strength: Strength
    count: int = 0
    kinds: set[str] = field(default_factory=set)


def device_matrix(links: Iterable[Link]) -> dict[tuple[int, int], MatrixCell]:
    """Para cada par de dispositivos (a < b): elo mais forte, quantidade de elos e tipos envolvidos."""
    matrix: dict[tuple[int, int], MatrixCell] = {}
    for link in links:
        for i, a in enumerate(link.devices):
            for b in link.devices[i + 1 :]:
                cell = matrix.setdefault((a, b), MatrixCell(link.strength))
                cell.count += 1
                cell.kinds.add(link.kind)
                if RANK[link.strength] > RANK[cell.strength]:
                    cell.strength = link.strength
    return matrix
