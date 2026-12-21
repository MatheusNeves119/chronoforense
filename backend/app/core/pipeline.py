"""Orquestra a ingestão: leitura segura, hash e cópia de trabalho, parser, normalização temporal,
classificação/tradução/entidades, gravação em lote e manifesto de custódia.

Uma ingestão inteira ocorre numa única transação: ou entra completa, ou não entra.
"""

from __future__ import annotations

import re
import threading
import time
import zipfile
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from functools import lru_cache
from itertools import pairwise
from pathlib import Path
from typing import Any

from .. import database as dbm
from ..config import Settings
from ..models import Alert, AlertLevel
from ..parsers import ParseOutput, SourceText, select_parser
from .classifier import is_user_action, tags_of
from .entities import extract_coordinate, extract_entities
from .hashing import ManifestEntry, build_manifest, sha256_bytes, utc_now_iso, write_manifest
from .ingestion import (
    IngestionError,
    InputItem,
    Limits,
    Member,
    decode_text,
    device_of,
    dirty_hive_alerts,
    iter_inputs,
    sniff_binary,
    strip_common_root,
)
from .timestamps import infer_year, resolve_partial, wall_to_utc_ms
from .translator import translate

ProgressFn = Callable[[float, str], None]

_WRITE_LOCK = threading.Lock()
_PATH_YEAR = re.compile(r"(?:^|[^\d])((?:19|20)\d{2})[-_]?\d{2}[-_]?\d{2}")


@dataclass(slots=True)
class IngestSummary:
    ingest_id: int
    files: int
    parsed: int
    skipped: int
    events: int
    alerts: int
    devices: list[str]
    manifest_path: str
    manifest_sha256: str
    seconds: float

    def as_dict(self) -> dict[str, Any]:
        return {k: getattr(self, k) for k in self.__slots__}


@dataclass(slots=True)
class _Parsed:
    source_id: int
    device_id: int
    device: str
    path: str
    output: ParseOutput
    mtime_year: int | None
    entry: ManifestEntry
    years: Counter[int] = field(default_factory=Counter)


def evidence_path(settings: Settings, sha256: str) -> Path:
    return settings.evidence_dir / sha256[:2] / sha256


def store_evidence(settings: Settings, sha256: str, data: bytes) -> Path:
    """Cópia de trabalho endereçada pelo hash (somente leitura após gravada)."""
    path = evidence_path(settings, sha256)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)
        path.chmod(0o444)
    return path


@lru_cache(maxsize=16)
def _evidence_lines(path: str, encoding: str) -> tuple[str, ...]:
    data = Path(path).read_bytes()
    codec = "utf-8-sig" if encoding in ("utf-8", "utf-8-sig") else encoding
    return tuple(data.decode(codec, errors="replace").splitlines())


def context_lines(settings: Settings, sha256: str, encoding: str, line_no: int, radius: int) -> dict[str, Any]:
    path = evidence_path(settings, sha256)
    if not path.exists():
        return {"first_line": line_no, "lines": [], "missing": True}
    lines = _evidence_lines(str(path), encoding or "utf-8")
    a, b = max(0, line_no - radius), min(len(lines), line_no + radius + 1)
    return {"first_line": a, "lines": [ln[:2000] for ln in lines[a:b]], "missing": False, "total_lines": len(lines)}


def _collect(items: Iterable[InputItem], limits: Limits, alerts: list[Alert]) -> list[Member]:
    members: list[Member] = []
    try:
        for member in iter_inputs(items, limits, alerts):
            members.append(member)
    except IngestionError as exc:
        alerts.append(Alert(AlertLevel.CRITICO, "limite_excedido", f"Leitura interrompida: {exc}."))
    return members


def ingest(
    db: dbm.Database,
    settings: Settings,
    case_id: int,
    items: Iterable[InputItem],
    progress: ProgressFn | None = None,
) -> IngestSummary:
    report = progress or (lambda _p, _m: None)
    t0 = time.perf_counter()
    started = utc_now_iso()
    settings.ensure_dirs()
    alerts: list[Alert] = []
    report(0.01, "Listando arquivos…")
    members = _collect(items, Limits.from_settings(settings), alerts)
    root = strip_common_root([m.path for m in members])
    for alert in dirty_hive_alerts(members):
        if alert.path and root and alert.path.startswith(root):
            alert = replace(alert, path=alert.path[len(root) :])
        alerts.append(alert)

    with _WRITE_LOCK, db.connect() as conn:
        case = dbm.get_case(conn, case_id)
        ingest_id = dbm.create_ingest(conn, case_id)
        parsed: list[_Parsed] = []
        entries: list[ManifestEntry] = []
        total = max(len(members), 1)

        for i, member in enumerate(members):
            rel = member.path[len(root) :] if root else member.path
            device = device_of(rel, root.rstrip("/"))
            modified = member.mtime.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ") if member.mtime else None
            report(0.02 + 0.55 * i / total, f"Lendo {i + 1}/{len(members)}: {rel}")
            try:
                data = member.read()
            except (IngestionError, OSError, zipfile.BadZipFile, RuntimeError) as exc:
                alerts.append(Alert(AlertLevel.AVISO, "leitura", f"Falha ao ler: {exc}", rel))
                entries.append(ManifestEntry(rel, device, member.size, "", modified, "ignorado", None, None, 0, str(exc)))
                continue
            sha = sha256_bytes(data)
            store_evidence(settings, sha, data)
            binary = sniff_binary(data)
            dev_id = dbm.device_id(conn, case_id, device, "desconhecido")
            if binary:
                kind, why = binary
                level = AlertLevel.AVISO if kind in ("hive", "evtx", "sqlite", "bplist") else AlertLevel.INFO
                alerts.append(Alert(level, f"binario_{kind}", why, rel))
                dbm.insert_source(
                    conn,
                    case_id=case_id,
                    ingest_id=ingest_id,
                    device_id=dev_id,
                    path=rel,
                    sha256=sha,
                    size=len(data),
                    modified=modified,
                    parser=None,
                    encoding=None,
                    status="ignorado",
                    note=why,
                )
                entries.append(ManifestEntry(rel, device, len(data), sha, modified, "ignorado", None, None, 0, why))
                continue
            text, encoding = decode_text(data)
            parser = select_parser(rel, text)
            output = parser.parse(SourceText(rel, device, text))
            dev_id = dbm.device_id(conn, case_id, device, parser.device_kind)
            status = "ok" if output.records or output.facts else "sem eventos"
            source_id = dbm.insert_source(
                conn,
                case_id=case_id,
                ingest_id=ingest_id,
                device_id=dev_id,
                path=rel,
                sha256=sha,
                size=len(data),
                modified=modified,
                parser=parser.name,
                encoding=encoding,
                status=status,
                note=None if status == "ok" else "nenhum carimbo de tempo reconhecido",
            )
            entry = ManifestEntry(rel, device, len(data), sha, modified, status, parser.name, encoding, 0)
            entries.append(entry)
            parsed.append(_Parsed(source_id, dev_id, device, rel, output, member.mtime.year if member.mtime else None, entry))
            for alert in output.alerts:
                alerts.append(Alert(alert.level, alert.code, alert.message, alert.path or rel))

        for p in parsed:
            if p.output.timezone:
                dbm.set_device_tz(conn, case_id, p.device_id, detected=p.output.timezone)
        tz_by_device = dbm.effective_device_tz(conn, case_id)

        report(0.6, "Inferindo anos ausentes e normalizando fusos…")
        device_years: dict[int, Counter[int]] = {}
        for p in parsed:
            p.years.update(r.time.year for r in p.output.records if r.time.year is not None)
            device_years.setdefault(p.device_id, Counter()).update(p.years)
        year_by_source: dict[int, int] = {}
        current_year = datetime.now(UTC).year
        for p in parsed:
            if not any(r.time.needs_year for r in p.output.records):
                continue
            path_match = _PATH_YEAR.search(p.path)
            guess = infer_year(p.years, device_years.get(p.device_id, Counter()), int(path_match[1]) if path_match else None, p.mtime_year, current_year)
            year_by_source[p.source_id] = guess.year
            conn.execute("UPDATE sources SET year_basis = ? WHERE id = ?", (f"{guess.year}: {guess.basis}", p.source_id))
            months = [r.time.partial[0] for r in p.output.records if r.time.partial]
            if any(a >= 11 and b <= 2 for a, b in pairwise(months)):
                alerts.append(
                    Alert(AlertLevel.INFO, "virada_de_ano", "Registros sem ano atravessam a virada de dezembro para janeiro: revise os anos inferidos.", p.path)
                )

        report(0.65, "Classificando, traduzindo e extraindo identificadores…")
        first_id = next_id = dbm.next_event_id(conn)
        batch: list[tuple[Any, ...]] = []
        hits: list[tuple[str, str, int, int, int | None]] = []
        facts: list[tuple[int, int, int, str, str]] = []
        n_events = 0
        for k, p in enumerate(parsed):
            report(0.65 + 0.3 * k / max(len(parsed), 1), f"Processando {p.path}")
            tz = tz_by_device[p.device_id]
            count = 0
            for r in p.output.records:
                t = r.time
                inferred = 0
                if t.partial is not None:
                    wall = resolve_partial(t.partial, year_by_source[p.source_id])
                    if wall is None:
                        continue
                    utc, inferred = wall_to_utc_ms(wall, tz), 1
                elif t.wall_ms is not None:
                    wall, utc = t.wall_ms, wall_to_utc_ms(t.wall_ms, tz)
                else:
                    wall, utc = None, t.utc_ms
                if utc is None:
                    continue
                tags = tags_of(r.raw)
                if r.translation:
                    text, category, generic = r.translation, r.category or "Outros", 0
                else:
                    tl = translate(r.raw, tags, p.device, p.path)
                    text, category, generic = tl.text, tl.category, int(tl.generic)
                is_user = r.is_user if r.is_user is not None else is_user_action(r.raw)
                coord = extract_coordinate(r.raw)
                eid = next_id
                next_id += 1
                lat, lon = coord if coord else (None, None)
                batch.append(
                    (
                        eid,
                        case_id,
                        p.device_id,
                        p.source_id,
                        r.line_no,
                        utc,
                        wall,
                        int(t.source),
                        inferred,
                        int(is_user),
                        tags,
                        category,
                        text,
                        generic,
                        r.raw,
                        lat,
                        lon,
                    )
                )
                hits.extend((e.kind, e.value, p.device_id, p.source_id, eid) for e in extract_entities(r.raw))
                count += 1
                if len(batch) >= settings.insert_batch:
                    dbm.insert_events(conn, batch)
                    batch.clear()
            for fact in p.output.facts:
                facts.append((case_id, p.device_id, p.source_id, fact.key, fact.value))
                hits.extend((e.kind, e.value, p.device_id, p.source_id, None) for e in extract_entities(f"{fact.key}: {fact.value}"))
            p.entry.events = count
            n_events += count
            conn.execute("UPDATE sources SET events = ? WHERE id = ?", (count, p.source_id))
        if batch:
            dbm.insert_events(conn, batch)

        report(0.95, "Indexando busca e gravando manifesto…")
        if next_id > first_id:
            dbm.index_fts(conn, first_id, next_id - 1)
        ids = dbm.entity_ids(conn, case_id, {(h[0], h[1]) for h in hits})
        dbm.insert_hits(conn, ((ids[(kind, value)], dev, src, eid) for kind, value, dev, src, eid in hits))
        dbm.insert_facts(conn, facts)
        alert_rows = [(a.level.value, a.code, a.message, a.path) for a in alerts]
        dbm.insert_alerts(conn, case_id, ingest_id, alert_rows)

        manifest = build_manifest(
            case_id,
            case["name"],
            ingest_id,
            started,
            utc_now_iso(),
            entries,
            [{"nivel": lvl, "codigo": code, "mensagem": msg, "arquivo": path} for lvl, code, msg, path in alert_rows],
        )
        manifest_path, manifest_sha = write_manifest(settings.manifest_dir, case_id, ingest_id, manifest)
        skipped = sum(e.status == "ignorado" for e in entries)
        dbm.finish_ingest(conn, ingest_id, len(entries), n_events, skipped, str(manifest_path), manifest_sha)

    report(1.0, "Concluído.")
    return IngestSummary(
        ingest_id=ingest_id,
        files=len(entries),
        parsed=len(parsed),
        skipped=skipped,
        events=n_events,
        alerts=len(alerts),
        devices=sorted({p.device for p in parsed}),
        manifest_path=str(manifest_path),
        manifest_sha256=manifest_sha,
        seconds=round(time.perf_counter() - t0, 2),
    )


def change_source_tz(
    db: dbm.Database, case_id: int, source_tz: str | None = None, device_id: int | None = None, device_tz: str | None = None, clear_device: bool = False
) -> int:
    """Altera o fuso de origem (caso ou dispositivo) e recalcula os eventos sem fuso no log."""
    with _WRITE_LOCK, db.connect() as conn:
        if source_tz is not None:
            dbm.update_case(conn, case_id, source_tz=source_tz)
        if device_id is not None:
            dbm.set_device_tz(conn, case_id, device_id, manual=device_tz, clear_manual=clear_device)
        return dbm.renormalize(conn, case_id)
