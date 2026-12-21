from __future__ import annotations

import re
import unicodedata
import uuid
from pathlib import Path
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from .. import database as dbm
from ..config import Settings
from ..core.hashing import sha256_bytes
from ..exporters import csv_exporter, kml_exporter, report_exporter
from .deps import Conn, Filter, Tz, get_settings

router = APIRouter(prefix="/api", tags=["exportação"])


def _slug(name: str) -> str:
    return re.sub(r"[^\w-]+", "_", name, flags=re.UNICODE).strip("_")[:60] or "caso"


def content_disposition(filename: str) -> str:
    """Cabeçalho seguro para nomes com acentos (RFC 6266): ASCII em ``filename`` e UTF-8 em ``filename*``."""
    ascii_name = unicodedata.normalize("NFKD", filename).encode("ascii", "ignore").decode() or "arquivo"
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"


def _temp(settings: Settings, suffix: str) -> Path:
    out = settings.data_dir / "exports"
    out.mkdir(parents=True, exist_ok=True)
    return out / f"{uuid.uuid4().hex}{suffix}"


def _file(path: Path, filename: str, media: str, sha: str, rows: int) -> FileResponse:
    return FileResponse(
        path,
        media_type=media,
        filename=filename,
        headers={"X-Content-SHA256": sha, "X-Rows": str(rows)},
        background=BackgroundTask(lambda: path.unlink(missing_ok=True)),
    )


@router.get("/cases/{case_id}/export/csv")
def export_csv(case_id: int, conn: Conn, f: Filter, tz: Tz, settings: Annotated[Settings, Depends(get_settings)]) -> FileResponse:
    case = dbm.get_case(conn, case_id)
    path = _temp(settings, ".csv")
    rows, sha = csv_exporter.export_csv(path, dbm.iter_events(conn, case_id, f), tz)
    return _file(path, f"{_slug(case['name'])}_linha_do_tempo.csv", "text/csv; charset=utf-8", sha, rows)


@router.get("/cases/{case_id}/export/kml")
def export_kml(case_id: int, conn: Conn, f: Filter, tz: Tz, settings: Annotated[Settings, Depends(get_settings)]) -> FileResponse:
    case = dbm.get_case(conn, case_id)
    points = dbm.geo_points(conn, case_id, f, limit=200_000)
    if not points:
        raise HTTPException(404, "nenhum evento com coordenadas no filtro atual")
    path = _temp(settings, ".kml")
    rows, sha = kml_exporter.export_kml(path, points, case["name"], tz)
    return _file(path, f"{_slug(case['name'])}_posicoes.kml", "application/vnd.google-earth.kml+xml", sha, rows)


@router.get("/cases/{case_id}/export/report.{fmt}")
def export_report(case_id: int, fmt: str, conn: Conn, tz: Tz, window: Annotated[float, Query(gt=0, le=1440)] = 5) -> Response:
    if fmt not in ("html", "json"):
        raise HTTPException(404, "formato de relatório desconhecido")
    case = dbm.get_case(conn, case_id)
    report = report_exporter.collect(conn, case_id, tz, window)
    body = report_exporter.to_html(report).encode("utf-8") if fmt == "html" else report_exporter.to_json(report)
    media = "text/html; charset=utf-8" if fmt == "html" else "application/json"
    name = f"{_slug(case['name'])}_relatorio.{fmt}"
    return Response(
        body,
        media_type=media,
        headers={
            "Content-Disposition": content_disposition(name),
            "X-Content-SHA256": sha256_bytes(body),
        },
    )


@router.get("/cases/{case_id}/manifests/{ingest_id}")
def manifest(case_id: int, ingest_id: int, conn: Conn) -> FileResponse:
    row = conn.execute("SELECT manifest_path, manifest_sha256 FROM ingests WHERE id = ? AND case_id = ?", (ingest_id, case_id)).fetchone()
    if row is None or not row["manifest_path"] or not Path(row["manifest_path"]).exists():
        raise HTTPException(404, "manifesto não encontrado")
    path = Path(row["manifest_path"])
    return FileResponse(path, media_type="application/json", filename=path.name, headers={"X-Content-SHA256": row["manifest_sha256"]})
