"""Conversão de registros internos para JSON da API/relatórios (datas já no fuso solicitado)."""

from __future__ import annotations

import sqlite3
from typing import Any

from . import database as dbm
from .core.classifier import tag_names
from .core.correlation import Link, device_matrix, links_from_rows
from .core.timestamps import format_local, iso_utc, offset_label
from .models import TimeSource


def time_fields(ms: int | None, tz: str) -> dict[str, Any]:
    if ms is None:
        return {"utc": None, "local": None, "offset": None}
    return {"utc": iso_utc(ms), "local": format_local(ms, tz), "offset": offset_label(ms, tz)}


def event_dict(e: dict[str, Any], tz: str) -> dict[str, Any]:
    return {
        "id": e["id"],
        "ts_utc": e["ts_utc"],
        "ts_local": format_local(e["ts_utc"], tz),
        "device_id": e["device_id"],
        "device": e["device"],
        "is_user": bool(e["is_user"]),
        "category": e["category"],
        "tags": tag_names(e["tags"]),
        "translation": e["translation"],
        "generic": bool(e["generic"]),
        "raw": e["raw"],
        "source_id": e["source_id"],
        "source": e["source_path"],
        "line": e["line_no"] + 1,
        "year_inferred": bool(e["year_inferred"]),
        "time_source": e["time_source"],
        "lat": e["lat"],
        "lon": e["lon"],
        "bookmark_id": e.get("bookmark_id"),
    }


def event_detail(e: dict[str, Any], tz: str, case_tz: str) -> dict[str, Any]:
    out = event_dict(e, tz)
    effective = e["device_source_tz"] or e["device_detected_tz"] or case_tz
    out.update(
        time=time_fields(e["ts_utc"], tz),
        time_source_label=TimeSource(e["time_source"]).label,
        interpreted_tz=effective if e["time_source"] == TimeSource.NAIVE else None,
        wall=format_local(e["wall"], "UTC") if e["wall"] is not None else None,
        source_sha256=e["source_sha256"],
        source_size=e["source_size"],
        source_modified=e["source_modified"],
        encoding=e["encoding"],
        parser=e["parser"],
        year_basis=e["year_basis"],
        device_kind=e["device_kind"],
        bookmark_label=e["bookmark_label"],
        bookmark_note=e["bookmark_note"],
        entities=e["entities"],
    )
    return out


def link_dict(link: Link, names: dict[int, str], tz: str) -> dict[str, Any]:
    return {
        "entity_id": link.entity_id,
        "kind": link.kind,
        "value": link.value,
        "strength": link.strength.value,
        "score": link.score,
        "devices": [{"id": d, "name": names.get(d, str(d))} for d in link.devices],
        "hits": link.hits,
        "first": time_fields(link.first_ms, tz),
        "last": time_fields(link.last_ms, tz),
        "min_gap_ms": link.min_gap_ms,
        "justification": link.justification,
        "reasons": link.reasons,
    }


def case_links(conn: sqlite3.Connection, case_id: int, window_min: float, tz: str) -> dict[str, Any]:
    links = links_from_rows(dbm.entity_hits(conn, case_id), window_min)
    devices = dbm.list_devices(conn, case_id)
    names = {d["id"]: d["name"] for d in devices}
    matrix = device_matrix(links)
    return {
        "window_min": window_min,
        "devices": [{"id": d["id"], "name": d["name"], "kind": d["kind"]} for d in devices],
        "links": [link_dict(link, names, tz) for link in links],
        "matrix": [
            {"a": a, "b": b, "strength": cell.strength.value, "count": cell.count, "kinds": sorted(cell.kinds)} for (a, b), cell in sorted(matrix.items())
        ],
    }
