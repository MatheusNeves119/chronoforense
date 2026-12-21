from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Query, Response

from .. import database as dbm
from ..core.timestamps import format_local
from ..models import BookmarkCreate, BookmarkPatch
from ..presenters import case_links
from .deps import Conn, Tz

router = APIRouter(prefix="/api", tags=["vínculos e favoritos"])


@router.get("/cases/{case_id}/links")
def links(case_id: int, conn: Conn, tz: Tz, window: Annotated[float, Query(gt=0, le=1440)] = 5) -> dict[str, Any]:
    dbm.get_case(conn, case_id)
    return case_links(conn, case_id, window, tz)


@router.get("/cases/{case_id}/bookmarks")
def list_bookmarks(case_id: int, conn: Conn, tz: Tz) -> list[dict[str, Any]]:
    return [{**b, "ts_local": format_local(b["ts_utc"], tz)} for b in dbm.list_bookmarks(conn, case_id)]


@router.post("/cases/{case_id}/bookmarks", status_code=201)
def add_bookmark(case_id: int, body: BookmarkCreate, conn: Conn) -> dict[str, Any]:
    return dbm.add_bookmark(conn, case_id, body.event_id, body.label, body.note)


@router.patch("/bookmarks/{bookmark_id}")
def patch_bookmark(bookmark_id: int, body: BookmarkPatch, conn: Conn) -> dict[str, Any]:
    return dbm.update_bookmark(conn, bookmark_id, body.label, body.note)


@router.delete("/bookmarks/{bookmark_id}", status_code=204)
def delete_bookmark(bookmark_id: int, conn: Conn) -> Response:
    dbm.delete_bookmark(conn, bookmark_id)
    return Response(status_code=204)
