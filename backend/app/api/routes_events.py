from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query

from .. import database as dbm
from ..config import Settings
from ..core.pipeline import context_lines
from ..core.timestamps import format_local, iso_utc
from ..presenters import event_detail, event_dict
from .deps import Conn, Filter, Tz, get_settings

router = APIRouter(prefix="/api", tags=["eventos"])


@router.get("/cases/{case_id}/events")
def list_events(
    case_id: int,
    conn: Conn,
    f: Filter,
    tz: Tz,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    sort: Literal["ts", "device", "kind", "category", "translation", "source"] = "ts",
    order: Literal["asc", "desc"] = "asc",
) -> dict[str, Any]:
    dbm.get_case(conn, case_id)
    counts = dbm.count_events(conn, case_id, f)
    items = dbm.query_events(conn, case_id, f, sort, order, offset, limit)
    return {**counts, "offset": offset, "limit": limit, "items": [event_dict(e, tz) for e in items]}


@router.get("/cases/{case_id}/events/position")
def event_position(case_id: int, event_id: int, conn: Conn, f: Filter) -> dict[str, int | None]:
    return {"position": dbm.event_position(conn, case_id, f, event_id)}


@router.get("/cases/{case_id}/histogram")
def histogram(case_id: int, conn: Conn, f: Filter, tz: Tz, bins: Annotated[int, Query(ge=5, le=500)] = 120) -> dict[str, Any]:
    h = dbm.histogram(conn, case_id, f, bins)
    if h["start"] is None:
        return {**h, "start_local": None, "end_local": None}
    for i, b in enumerate(h["bins"]):
        lo = h["start"] + i * h["width"]
        b["start"], b["end"] = lo, lo + h["width"] - 1
    return {
        **h,
        "start_local": format_local(h["start"], tz, millis=False),
        "end_local": format_local(h["end"], tz, millis=False),
        "start_utc": iso_utc(h["start"]),
        "end_utc": iso_utc(h["end"]),
    }


@router.get("/events/{event_id}")
def get_event(
    event_id: int,
    conn: Conn,
    tz: Tz,
    settings: Annotated[Settings, Depends(get_settings)],
    context: Annotated[int, Query(ge=0, le=200)] = 8,
) -> dict[str, Any]:
    e = dbm.get_event(conn, event_id)
    case = dbm.get_case(conn, e["case_id"])
    out = event_detail(e, tz, case["source_tz"])
    out["context"] = context_lines(settings, e["source_sha256"], e["encoding"] or "utf-8", e["line_no"], context)
    return out


@router.get("/events/{event_id}/neighbors")
def neighbors(event_id: int, conn: Conn, tz: Tz, minutes: Annotated[float, Query(gt=0, le=1440)] = 5) -> dict[str, Any]:
    center = dbm.get_event(conn, event_id)
    items = sorted(dbm.neighbors(conn, event_id, minutes), key=lambda e: (e["ts_utc"], e["id"]))
    other_devices = sorted({e["device"] for e in items if e["device_id"] != center["device_id"]})
    out = []
    for e in items:
        d = event_dict(e, tz)
        d["delta_ms"] = e["ts_utc"] - center["ts_utc"]
        out.append(d)
    return {"minutes": minutes, "center_id": event_id, "other_devices": other_devices, "items": out}


@router.get("/cases/{case_id}/geo")
def geo(case_id: int, conn: Conn, f: Filter, tz: Tz) -> list[dict[str, Any]]:
    return [{**p, "ts_local": format_local(p["ts_utc"], tz)} for p in dbm.geo_points(conn, case_id, f)]
