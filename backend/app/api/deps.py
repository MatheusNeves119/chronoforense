from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from typing import Annotated, Literal

from fastapi import Depends, HTTPException, Query, Request

from ..config import DEFAULT_TZ, Settings
from ..core.jobs import JobManager
from ..core.timestamps import is_valid_tz, parse_user_datetime
from ..database import Database
from ..models import EventFilter


def get_db(request: Request) -> Database:
    return request.app.state.db


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_jobs(request: Request) -> JobManager:
    return request.app.state.jobs


def get_conn(db: Annotated[Database, Depends(get_db)]) -> Iterator[sqlite3.Connection]:
    with db.connect() as conn:
        yield conn


def display_tz(tz: Annotated[str, Query(description="Fuso IANA de exibição")] = DEFAULT_TZ) -> str:
    if not is_valid_tz(tz):
        raise HTTPException(400, f"fuso IANA inválido: {tz}")
    return tz


def _ids(text: str | None) -> list[int]:
    if not text:
        return []
    try:
        return [int(x) for x in text.split(",") if x.strip()]
    except ValueError as exc:
        raise HTTPException(400, "lista de ids inválida") from exc


def event_filter(
    tz: Annotated[str, Depends(display_tz)],
    q: str | None = None,
    kind: Literal["all", "user", "system"] = "all",
    devices: Annotated[str | None, Query(description="ids separados por vírgula")] = None,
    sources: Annotated[str | None, Query(description="ids separados por vírgula")] = None,
    tags: Annotated[int, Query(ge=0, description="máscara de marcadores (OU)")] = 0,
    category: str | None = None,
    start: Annotated[str | None, Query(description="ISO 8601; sem fuso = fuso de exibição")] = None,
    end: str | None = None,
    bookmarked: bool = False,
    entity: int | None = None,
) -> EventFilter:
    try:
        start_ms, end_ms = parse_user_datetime(start, tz), parse_user_datetime(end, tz)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return EventFilter(
        q=q.strip() if q else None,
        kind=kind,
        device_ids=_ids(devices),
        source_ids=_ids(sources),
        tags=tags,
        category=category or None,
        start_ms=start_ms,
        end_ms=end_ms,
        bookmarked=bookmarked,
        entity_id=entity,
    )


Conn = Annotated[sqlite3.Connection, Depends(get_conn)]
Tz = Annotated[str, Depends(display_tz)]
Filter = Annotated[EventFilter, Depends(event_filter)]
