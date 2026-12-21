"""CSV auditável: UTF-8 com BOM (Excel), separador ';', origem e hash por linha."""

from __future__ import annotations

import csv
from collections.abc import Iterable
from pathlib import Path
from typing import Any, TextIO

from ..core.classifier import tag_names
from ..core.hashing import sha256_file
from ..core.timestamps import format_local, iso_utc, offset_label
from ..models import TimeSource

COLUMNS = (
    "id_evento",
    "data_hora_local",
    "fuso_exibicao",
    "deslocamento_utc",
    "data_hora_utc",
    "dispositivo",
    "tipo",
    "categoria",
    "marcadores",
    "traducao",
    "evento_original",
    "arquivo_origem",
    "sha256_origem",
    "linha",
    "ano_inferido",
    "fonte_do_horario",
    "latitude",
    "longitude",
    "favorito",
)
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def neutralize(value: str) -> str:
    """Impede que planilhas interpretem o texto do log como fórmula (CSV injection)."""
    return "'" + value if value.startswith(_FORMULA_START) else value


def row_for(event: dict[str, Any], tz: str) -> list[str]:
    ts = event["ts_utc"]
    return [
        str(event["id"]),
        format_local(ts, tz),
        tz,
        offset_label(ts, tz),
        iso_utc(ts),
        neutralize(event["device"]),
        "Usuário" if event["is_user"] else "Sistema",
        neutralize(event["category"]),
        "|".join(tag_names(event["tags"])),
        neutralize(event["translation"]),
        neutralize(event["raw"]),
        neutralize(event["source_path"]),
        event["source_sha256"],
        str(event["line_no"] + 1),
        "sim" if event["year_inferred"] else "não",
        TimeSource(event["time_source"]).label,
        "" if event["lat"] is None else f"{event['lat']:.6f}",
        "" if event["lon"] is None else f"{event['lon']:.6f}",
        "sim" if event.get("bookmark_id") else "não",
    ]


def write_csv(fp: TextIO, events: Iterable[dict[str, Any]], tz: str) -> int:
    writer = csv.writer(fp, delimiter=";", quoting=csv.QUOTE_MINIMAL, lineterminator="\r\n")
    writer.writerow(COLUMNS)
    n = 0
    for event in events:
        writer.writerow(row_for(event, tz))
        n += 1
    return n


def export_csv(path: Path, events: Iterable[dict[str, Any]], tz: str) -> tuple[int, str]:
    """Grava o CSV e devolve (linhas, SHA-256 do arquivo gerado)."""
    with path.open("w", encoding="utf-8-sig", newline="") as fp:
        n = write_csv(fp, events, tz)
    return n, sha256_file(path)
