from __future__ import annotations

import shutil
import uuid
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile

from .. import TOOL_NAME, __version__
from .. import database as dbm
from ..config import DEFAULT_TZ, DISPLAY_TIMEZONES, Settings
from ..core import pipeline
from ..core.classifier import TAG_LABELS
from ..core.ingestion import InputItem, safe_member_name
from ..core.jobs import JobManager
from ..core.translator import CATEGORIES
from ..database import Database
from ..models import CaseCreate, CasePatch, DevicePatch
from ..presenters import time_fields
from .deps import Conn, Tz, get_db, get_jobs, get_settings

router = APIRouter(prefix="/api", tags=["casos"])

UPLOAD_CHUNK = 1024 * 1024


@router.get("/meta")
def meta() -> dict[str, Any]:
    return {
        "tool": TOOL_NAME,
        "version": __version__,
        "default_tz": DEFAULT_TZ,
        "timezones": [{"id": tz, "label": label} for tz, label in DISPLAY_TIMEZONES],
        "tags": [{"bit": int(t), "name": label} for t, label in TAG_LABELS.items()],
        "categories": list(CATEGORIES),
    }


@router.get("/cases")
def list_cases(conn: Conn) -> list[dict[str, Any]]:
    return dbm.list_cases(conn)


@router.post("/cases", status_code=201)
def create_case(body: CaseCreate, conn: Conn) -> dict[str, Any]:
    return dbm.create_case(conn, body.name, body.description, body.source_tz)


@router.get("/cases/{case_id}")
def get_case(case_id: int, conn: Conn, tz: Tz) -> dict[str, Any]:
    s = dbm.summary(conn, case_id)
    s["first"], s["last"] = time_fields(s.pop("first_ms"), tz), time_fields(s.pop("last_ms"), tz)
    return s


@router.patch("/cases/{case_id}")
def patch_case(case_id: int, body: CasePatch, conn: Conn, db: Annotated[Database, Depends(get_db)]) -> dict[str, Any]:
    case = dbm.update_case(conn, case_id, name=body.name, description=body.description)
    conn.commit()
    recalculated = 0
    if body.source_tz and body.source_tz != case["source_tz"]:
        recalculated = pipeline.change_source_tz(db, case_id, source_tz=body.source_tz)
    return {"case": dbm.get_case(conn, case_id), "recalculated": recalculated}


@router.delete("/cases/{case_id}", status_code=204)
def delete_case(case_id: int, conn: Conn) -> Response:
    dbm.delete_case(conn, case_id)
    return Response(status_code=204)


@router.patch("/cases/{case_id}/devices/{device_id}")
def patch_device(case_id: int, device_id: int, body: DevicePatch, db: Annotated[Database, Depends(get_db)]) -> dict[str, Any]:
    recalculated = pipeline.change_source_tz(db, case_id, device_id=device_id, device_tz=body.source_tz, clear_device=body.source_tz is None)
    return {"recalculated": recalculated}


@router.get("/cases/{case_id}/tree")
def case_tree(case_id: int, conn: Conn) -> dict[str, Any]:
    dbm.get_case(conn, case_id)
    return dbm.tree(conn, case_id)


@router.get("/cases/{case_id}/alerts")
def case_alerts(case_id: int, conn: Conn) -> list[dict[str, Any]]:
    return dbm.list_alerts(conn, case_id)


@router.get("/cases/{case_id}/sources")
def case_sources(case_id: int, conn: Conn) -> list[dict[str, Any]]:
    return dbm.list_sources(conn, case_id)


@router.get("/cases/{case_id}/facts")
def case_facts(case_id: int, conn: Conn, device_id: int | None = None) -> list[dict[str, Any]]:
    return dbm.list_facts(conn, case_id, device_id)


def _stage_upload(upload: UploadFile, logical: str, staging: Path, index: int, limit: int) -> InputItem:
    target = staging / f"{index:05d}{Path(logical).suffix.lower()[:10]}"
    written = 0
    with target.open("wb") as out:
        while chunk := upload.file.read(UPLOAD_CHUNK):
            written += len(chunk)
            if written > limit:
                raise HTTPException(413, f"arquivo '{logical}' excede o limite de upload")
            out.write(chunk)
    return InputItem(target, logical)


@router.post("/cases/{case_id}/ingest", status_code=202)
def ingest_upload(
    case_id: int,
    conn: Conn,
    db: Annotated[Database, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    jobs: Annotated[JobManager, Depends(get_jobs)],
    files: Annotated[list[UploadFile], File(description="arquivos, .zip ou conteúdo de pastas")],
    paths: Annotated[list[str] | None, Form(description="caminho relativo de cada arquivo (mesma ordem)")] = None,
) -> dict[str, Any]:
    dbm.get_case(conn, case_id)
    settings.ensure_dirs()
    staging = settings.staging_dir / uuid.uuid4().hex
    staging.mkdir(parents=True)
    names = paths or []
    items: list[InputItem] = []
    try:
        for i, upload in enumerate(files):
            raw_name = names[i] if i < len(names) and names[i] else (upload.filename or f"arquivo_{i}")
            logical = safe_member_name(raw_name)
            if logical is None:
                raise HTTPException(400, f"caminho inseguro no upload: {raw_name!r}")
            items.append(_stage_upload(upload, logical, staging, i, settings.max_archive_total_bytes))
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    def work(progress: pipeline.ProgressFn) -> dict[str, Any]:
        return pipeline.ingest(db, settings, case_id, items, progress).as_dict()

    job = jobs.submit(case_id, "ingestao", work, cleanup=lambda: shutil.rmtree(staging, ignore_errors=True))
    return job.as_dict()


@router.get("/jobs/{job_id}")
def job_status(job_id: str, jobs: Annotated[JobManager, Depends(get_jobs)]) -> dict[str, Any]:
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(404, "tarefa não encontrada")
    return job.as_dict()
