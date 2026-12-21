"""Persistência em SQLite (WAL, índices, FTS5 e inserção em lote)."""

from __future__ import annotations

import math
import re
import sqlite3
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .core.classifier import TAG_LABELS
from .core.hashing import utc_now_iso
from .core.timestamps import wall_to_utc_ms
from .models import EventFilter

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS cases (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    source_tz   TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS devices (
    id          INTEGER PRIMARY KEY,
    case_id     INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    kind        TEXT NOT NULL DEFAULT 'desconhecido',
    detected_tz TEXT,
    source_tz   TEXT,
    UNIQUE (case_id, name)
);
CREATE TABLE IF NOT EXISTS ingests (
    id              INTEGER PRIMARY KEY,
    case_id         INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    started_at      TEXT NOT NULL,
    finished_at     TEXT,
    files           INTEGER NOT NULL DEFAULT 0,
    events          INTEGER NOT NULL DEFAULT 0,
    skipped         INTEGER NOT NULL DEFAULT 0,
    manifest_path   TEXT,
    manifest_sha256 TEXT
);
CREATE TABLE IF NOT EXISTS sources (
    id         INTEGER PRIMARY KEY,
    case_id    INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    ingest_id  INTEGER NOT NULL REFERENCES ingests(id) ON DELETE CASCADE,
    device_id  INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    path       TEXT NOT NULL,
    sha256     TEXT NOT NULL,
    size       INTEGER NOT NULL,
    modified   TEXT,
    parser     TEXT,
    encoding   TEXT,
    status     TEXT NOT NULL,
    note       TEXT,
    year_basis TEXT,
    events     INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS events (
    id            INTEGER PRIMARY KEY,
    case_id       INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    device_id     INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    source_id     INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    line_no       INTEGER NOT NULL,
    ts_utc        INTEGER NOT NULL,
    wall          INTEGER,
    time_source   INTEGER NOT NULL,
    year_inferred INTEGER NOT NULL DEFAULT 0,
    is_user       INTEGER NOT NULL,
    tags          INTEGER NOT NULL,
    category      TEXT NOT NULL,
    translation   TEXT NOT NULL,
    generic       INTEGER NOT NULL,
    raw           TEXT NOT NULL,
    lat           REAL,
    lon           REAL
);
CREATE INDEX IF NOT EXISTS ix_events_case_ts   ON events (case_id, ts_utc);
CREATE INDEX IF NOT EXISTS ix_events_device_ts ON events (device_id, ts_utc);
CREATE INDEX IF NOT EXISTS ix_events_source    ON events (source_id, line_no);
CREATE INDEX IF NOT EXISTS ix_events_geo       ON events (case_id) WHERE lat IS NOT NULL;
CREATE VIRTUAL TABLE IF NOT EXISTS events_fts USING fts5 (
    raw, translation, content='events', content_rowid='id', tokenize='unicode61 remove_diacritics 2'
);
CREATE TABLE IF NOT EXISTS entities (
    id      INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    kind    TEXT NOT NULL,
    value   TEXT NOT NULL,
    UNIQUE (case_id, kind, value)
);
CREATE TABLE IF NOT EXISTS entity_hits (
    entity_id INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    device_id INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    event_id  INTEGER REFERENCES events(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS ix_hits_entity ON entity_hits (entity_id);
CREATE INDEX IF NOT EXISTS ix_hits_event  ON entity_hits (event_id);
CREATE TABLE IF NOT EXISTS facts (
    id        INTEGER PRIMARY KEY,
    case_id   INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    device_id INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    key       TEXT NOT NULL,
    value     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS alerts (
    id         INTEGER PRIMARY KEY,
    case_id    INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    ingest_id  INTEGER REFERENCES ingests(id) ON DELETE CASCADE,
    level      TEXT NOT NULL,
    code       TEXT NOT NULL,
    message    TEXT NOT NULL,
    path       TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bookmarks (
    id         INTEGER PRIMARY KEY,
    case_id    INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    event_id   INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    label      TEXT NOT NULL DEFAULT '',
    note       TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE (case_id, event_id)
);
"""

EVENT_COLUMNS = """
    e.id, e.ts_utc, e.time_source, e.year_inferred, e.is_user, e.tags, e.category, e.translation, e.generic,
    e.raw, e.line_no, e.lat, e.lon, e.device_id, d.name AS device, e.source_id, s.path AS source_path,
    s.sha256 AS source_sha256, b.id AS bookmark_id
"""
EVENT_FROM = """
    FROM events e
    JOIN devices d ON d.id = e.device_id
    JOIN sources s ON s.id = e.source_id
    LEFT JOIN bookmarks b ON b.event_id = e.id
"""
SORT_COLUMNS = {
    "ts": "e.ts_utc",
    "device": "d.name",
    "kind": "e.is_user",
    "category": "e.category",
    "translation": "e.translation",
    "source": "s.path",
}


class NotFound(LookupError):
    pass


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.executescript(SCHEMA)
            conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA temp_store = MEMORY")
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()


def rows(cur: sqlite3.Cursor) -> list[dict[str, Any]]:
    return [dict(r) for r in cur.fetchall()]


# casos
def create_case(conn: sqlite3.Connection, name: str, description: str, source_tz: str) -> dict[str, Any]:
    try:
        cur = conn.execute(
            "INSERT INTO cases (name, description, source_tz, created_at) VALUES (?, ?, ?, ?)",
            (name.strip(), description, source_tz, utc_now_iso()),
        )
    except sqlite3.IntegrityError as exc:
        raise ValueError(f"já existe um caso chamado '{name}'") from exc
    return get_case(conn, int(cur.lastrowid or 0))


def get_case(conn: sqlite3.Connection, case_id: int) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM cases WHERE id = ?", (case_id,)).fetchone()
    if row is None:
        raise NotFound(f"caso {case_id} não encontrado")
    return dict(row)


def find_case(conn: sqlite3.Connection, name: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM cases WHERE name = ?", (name,)).fetchone()
    return dict(row) if row else None


def list_cases(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return rows(
        conn.execute(
            """SELECT c.*,
                      (SELECT COUNT(*) FROM events e WHERE e.case_id = c.id) AS events,
                      (SELECT COUNT(*) FROM devices d WHERE d.case_id = c.id) AS devices
               FROM cases c ORDER BY c.created_at DESC, c.id DESC"""
        )
    )


def update_case(conn: sqlite3.Connection, case_id: int, **fields: Any) -> dict[str, Any]:
    get_case(conn, case_id)
    allowed = {k: v for k, v in fields.items() if k in ("name", "description", "source_tz") and v is not None}
    if allowed:
        sets = ", ".join(f"{k} = ?" for k in allowed)
        try:
            conn.execute(f"UPDATE cases SET {sets} WHERE id = ?", (*allowed.values(), case_id))
        except sqlite3.IntegrityError as exc:
            raise ValueError("já existe um caso com esse nome") from exc
    return get_case(conn, case_id)


def delete_case(conn: sqlite3.Connection, case_id: int) -> None:
    get_case(conn, case_id)
    conn.execute("DELETE FROM cases WHERE id = ?", (case_id,))
    conn.execute("INSERT INTO events_fts (events_fts) VALUES ('rebuild')")


# dispositivos / ingestões / fontes
def device_id(conn: sqlite3.Connection, case_id: int, name: str, kind: str) -> int:
    row = conn.execute("SELECT id, kind FROM devices WHERE case_id = ? AND name = ?", (case_id, name)).fetchone()
    if row:
        if row["kind"] == "desconhecido" and kind != "desconhecido":
            conn.execute("UPDATE devices SET kind = ? WHERE id = ?", (kind, row["id"]))
        return int(row["id"])
    cur = conn.execute("INSERT INTO devices (case_id, name, kind) VALUES (?, ?, ?)", (case_id, name, kind))
    return int(cur.lastrowid or 0)


def list_devices(conn: sqlite3.Connection, case_id: int) -> list[dict[str, Any]]:
    return rows(conn.execute("SELECT * FROM devices WHERE case_id = ? ORDER BY name", (case_id,)))


def set_device_tz(
    conn: sqlite3.Connection, case_id: int, dev_id: int, *, detected: str | None = None, manual: str | None = None, clear_manual: bool = False
) -> None:
    row = conn.execute("SELECT id FROM devices WHERE id = ? AND case_id = ?", (dev_id, case_id)).fetchone()
    if row is None:
        raise NotFound(f"dispositivo {dev_id} não encontrado")
    if detected is not None:
        conn.execute("UPDATE devices SET detected_tz = ? WHERE id = ?", (detected, dev_id))
    if manual is not None or clear_manual:
        conn.execute("UPDATE devices SET source_tz = ? WHERE id = ?", (manual, dev_id))


def effective_device_tz(conn: sqlite3.Connection, case_id: int) -> dict[int, str]:
    case_tz = get_case(conn, case_id)["source_tz"]
    return {
        r["id"]: r["source_tz"] or r["detected_tz"] or case_tz
        for r in conn.execute("SELECT id, source_tz, detected_tz FROM devices WHERE case_id = ?", (case_id,))
    }


def renormalize(conn: sqlite3.Connection, case_id: int) -> int:
    """Recalcula o instante UTC dos eventos sem fuso no log após mudança de fuso de origem."""
    tz_by_device = effective_device_tz(conn, case_id)
    updates = [
        (wall_to_utc_ms(r["wall"], tz_by_device[r["device_id"]]), r["id"])
        for r in conn.execute("SELECT id, device_id, wall FROM events WHERE case_id = ? AND time_source = 0 AND wall IS NOT NULL", (case_id,))
    ]
    conn.executemany("UPDATE events SET ts_utc = ? WHERE id = ?", updates)
    return len(updates)


def create_ingest(conn: sqlite3.Connection, case_id: int) -> int:
    cur = conn.execute("INSERT INTO ingests (case_id, started_at) VALUES (?, ?)", (case_id, utc_now_iso()))
    return int(cur.lastrowid or 0)


def finish_ingest(conn: sqlite3.Connection, ingest_id: int, files: int, events: int, skipped: int, manifest_path: str, manifest_sha256: str) -> None:
    conn.execute(
        """UPDATE ingests SET finished_at = ?, files = ?, events = ?, skipped = ?, manifest_path = ?, manifest_sha256 = ?
           WHERE id = ?""",
        (utc_now_iso(), files, events, skipped, manifest_path, manifest_sha256, ingest_id),
    )


def list_ingests(conn: sqlite3.Connection, case_id: int) -> list[dict[str, Any]]:
    return rows(conn.execute("SELECT * FROM ingests WHERE case_id = ? ORDER BY id", (case_id,)))


def insert_source(conn: sqlite3.Connection, **values: Any) -> int:
    cols = ", ".join(values)
    marks = ", ".join("?" for _ in values)
    cur = conn.execute(f"INSERT INTO sources ({cols}) VALUES ({marks})", tuple(values.values()))
    return int(cur.lastrowid or 0)


def list_sources(conn: sqlite3.Connection, case_id: int) -> list[dict[str, Any]]:
    return rows(
        conn.execute(
            """SELECT s.*, d.name AS device FROM sources s JOIN devices d ON d.id = s.device_id
               WHERE s.case_id = ? ORDER BY d.name, s.path""",
            (case_id,),
        )
    )


def get_source(conn: sqlite3.Connection, source_id: int) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM sources WHERE id = ?", (source_id,)).fetchone()
    if row is None:
        raise NotFound(f"fonte {source_id} não encontrada")
    return dict(row)


def next_event_id(conn: sqlite3.Connection) -> int:
    return int(conn.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM events").fetchone()[0])


EVENT_INSERT = """INSERT INTO events (id, case_id, device_id, source_id, line_no, ts_utc, wall, time_source, year_inferred,
    is_user, tags, category, translation, generic, raw, lat, lon) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"""


def insert_events(conn: sqlite3.Connection, batch: Sequence[tuple[Any, ...]]) -> None:
    conn.executemany(EVENT_INSERT, batch)


def index_fts(conn: sqlite3.Connection, first_id: int, last_id: int) -> None:
    conn.execute(
        "INSERT INTO events_fts (rowid, raw, translation) SELECT id, raw, translation FROM events WHERE id BETWEEN ? AND ?",
        (first_id, last_id),
    )


def entity_ids(conn: sqlite3.Connection, case_id: int, keys: Iterable[tuple[str, str]]) -> dict[tuple[str, str], int]:
    conn.executemany("INSERT OR IGNORE INTO entities (case_id, kind, value) VALUES (?, ?, ?)", ((case_id, k, v) for k, v in keys))
    return {(r["kind"], r["value"]): r["id"] for r in conn.execute("SELECT id, kind, value FROM entities WHERE case_id = ?", (case_id,))}


def insert_hits(conn: sqlite3.Connection, hits: Iterable[tuple[int, int, int, int | None]]) -> None:
    conn.executemany("INSERT INTO entity_hits (entity_id, device_id, source_id, event_id) VALUES (?, ?, ?, ?)", hits)


def insert_facts(conn: sqlite3.Connection, facts: Iterable[tuple[int, int, int, str, str]]) -> None:
    conn.executemany("INSERT INTO facts (case_id, device_id, source_id, key, value) VALUES (?, ?, ?, ?, ?)", facts)


def insert_alerts(conn: sqlite3.Connection, case_id: int, ingest_id: int | None, alerts: Iterable[tuple[str, str, str, str | None]]) -> None:
    now = utc_now_iso()
    conn.executemany(
        "INSERT INTO alerts (case_id, ingest_id, level, code, message, path, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        ((case_id, ingest_id, lvl, code, msg, path, now) for lvl, code, msg, path in alerts),
    )


def list_alerts(conn: sqlite3.Connection, case_id: int) -> list[dict[str, Any]]:
    return rows(
        conn.execute(
            """SELECT * FROM alerts WHERE case_id = ?
               ORDER BY CASE level WHEN 'critico' THEN 0 WHEN 'aviso' THEN 1 ELSE 2 END, id""",
            (case_id,),
        )
    )


def list_facts(conn: sqlite3.Connection, case_id: int, dev_id: int | None = None) -> list[dict[str, Any]]:
    sql = """SELECT f.key, f.value, f.device_id, d.name AS device, s.path AS source_path
             FROM facts f JOIN devices d ON d.id = f.device_id JOIN sources s ON s.id = f.source_id WHERE f.case_id = ?"""
    params: list[Any] = [case_id]
    if dev_id is not None:
        sql += " AND f.device_id = ?"
        params.append(dev_id)
    return rows(conn.execute(sql + " ORDER BY d.name, f.id", params))


# consultas de eventos
_TOKEN = re.compile(r"\w+", re.UNICODE)


def fts_query(text: str) -> str | None:
    """Cada termo vira uma frase com prefixo (``"e8 11 32"*``); termos combinados com AND."""
    parts = []
    for term in text.split():
        tokens = _TOKEN.findall(term)
        if tokens:
            parts.append('"' + " ".join(tokens) + '"*')
    return " AND ".join(parts) or None


def where_clause(case_id: int, f: EventFilter) -> tuple[str, list[Any]]:
    clauses = ["e.case_id = ?"]
    params: list[Any] = [case_id]
    if f.kind == "user":
        clauses.append("e.is_user = 1")
    elif f.kind == "system":
        clauses.append("e.is_user = 0")
    if f.device_ids:
        clauses.append(f"e.device_id IN ({','.join('?' * len(f.device_ids))})")
        params += f.device_ids
    if f.source_ids:
        clauses.append(f"e.source_id IN ({','.join('?' * len(f.source_ids))})")
        params += f.source_ids
    if f.tags:
        clauses.append("(e.tags & ?) != 0")
        params.append(f.tags)
    if f.category:
        clauses.append("e.category = ?")
        params.append(f.category)
    if f.start_ms is not None:
        clauses.append("e.ts_utc >= ?")
        params.append(f.start_ms)
    if f.end_ms is not None:
        clauses.append("e.ts_utc <= ?")
        params.append(f.end_ms)
    if f.bookmarked:
        clauses.append("e.id IN (SELECT event_id FROM bookmarks WHERE case_id = ?)")
        params.append(case_id)
    if f.entity_id is not None:
        clauses.append("e.id IN (SELECT event_id FROM entity_hits WHERE entity_id = ?)")
        params.append(f.entity_id)
    if f.q and (match := fts_query(f.q)):
        clauses.append("e.id IN (SELECT rowid FROM events_fts WHERE events_fts MATCH ?)")
        params.append(match)
    return " AND ".join(clauses), params


def count_events(conn: sqlite3.Connection, case_id: int, f: EventFilter) -> dict[str, int]:
    where, params = where_clause(case_id, f)
    row = conn.execute(f"SELECT COUNT(*) AS n, COALESCE(SUM(e.is_user), 0) AS u FROM events e WHERE {where}", params).fetchone()
    return {"total": row["n"], "user": row["u"], "system": row["n"] - row["u"]}


def query_events(
    conn: sqlite3.Connection, case_id: int, f: EventFilter, sort: str = "ts", order: str = "asc", offset: int = 0, limit: int = 200
) -> list[dict[str, Any]]:
    where, params = where_clause(case_id, f)
    col = SORT_COLUMNS.get(sort, "e.ts_utc")
    direction = "DESC" if order.lower() == "desc" else "ASC"
    sql = f"SELECT {EVENT_COLUMNS} {EVENT_FROM} WHERE {where} ORDER BY {col} {direction}, e.ts_utc {direction}, e.id {direction} LIMIT ? OFFSET ?"
    return rows(conn.execute(sql, (*params, limit, offset)))


def iter_events(conn: sqlite3.Connection, case_id: int, f: EventFilter, chunk: int = 5000) -> Iterator[dict[str, Any]]:
    where, params = where_clause(case_id, f)
    cur = conn.execute(f"SELECT {EVENT_COLUMNS} {EVENT_FROM} WHERE {where} ORDER BY e.ts_utc, e.id", params)
    while batch := cur.fetchmany(chunk):
        yield from (dict(r) for r in batch)


def event_position(conn: sqlite3.Connection, case_id: int, f: EventFilter, event_id: int) -> int | None:
    """Posição (a partir de 0) do evento na ordem cronológica do filtro, usada para rolar a tabela até ele."""
    ev = conn.execute("SELECT ts_utc FROM events WHERE id = ?", (event_id,)).fetchone()
    if ev is None:
        return None
    where, params = where_clause(case_id, f)
    row = conn.execute(
        f"SELECT COUNT(*) FROM events e WHERE {where} AND (e.ts_utc < ? OR (e.ts_utc = ? AND e.id < ?))",
        (*params, ev["ts_utc"], ev["ts_utc"], event_id),
    ).fetchone()
    return int(row[0])


def get_event(conn: sqlite3.Connection, event_id: int) -> dict[str, Any]:
    row = conn.execute(
        f"""SELECT {EVENT_COLUMNS}, e.case_id, e.wall, s.encoding, s.parser, s.size AS source_size, s.modified AS source_modified,
                   s.year_basis, d.kind AS device_kind, d.source_tz AS device_source_tz, d.detected_tz AS device_detected_tz,
                   b.label AS bookmark_label, b.note AS bookmark_note
            {EVENT_FROM} WHERE e.id = ?""",
        (event_id,),
    ).fetchone()
    if row is None:
        raise NotFound(f"evento {event_id} não encontrado")
    event = dict(row)
    event["entities"] = rows(
        conn.execute(
            "SELECT en.id, en.kind, en.value FROM entity_hits h JOIN entities en ON en.id = h.entity_id WHERE h.event_id = ?",
            (event_id,),
        )
    )
    return event


def neighbors(conn: sqlite3.Connection, event_id: int, minutes: float, limit: int = 400) -> list[dict[str, Any]]:
    ev = conn.execute("SELECT case_id, ts_utc FROM events WHERE id = ?", (event_id,)).fetchone()
    if ev is None:
        raise NotFound(f"evento {event_id} não encontrado")
    w = int(minutes * 60_000)
    return rows(
        conn.execute(
            f"""SELECT {EVENT_COLUMNS} {EVENT_FROM}
                WHERE e.case_id = ? AND e.ts_utc BETWEEN ? AND ? AND e.id != ?
                ORDER BY ABS(e.ts_utc - ?), e.id LIMIT ?""",
            (ev["case_id"], ev["ts_utc"] - w, ev["ts_utc"] + w, event_id, ev["ts_utc"], limit),
        )
    )


def histogram(conn: sqlite3.Connection, case_id: int, f: EventFilter, bins: int) -> dict[str, Any]:
    where, params = where_clause(case_id, f)
    lo, hi = conn.execute(f"SELECT MIN(e.ts_utc), MAX(e.ts_utc) FROM events e WHERE {where}", params).fetchone()
    if lo is None:
        return {"start": None, "end": None, "width": 0, "bins": []}
    width = max(1, math.ceil((hi - lo + 1) / bins))
    counts = conn.execute(
        f"""SELECT (e.ts_utc - ?) / ? AS b, COUNT(*) AS n, SUM(e.is_user) AS u
            FROM events e WHERE {where} GROUP BY b ORDER BY b""",
        (lo, width, *params),
    ).fetchall()
    out = [{"user": 0, "system": 0} for _ in range(bins)]
    for r in counts:
        i = min(int(r["b"]), bins - 1)
        out[i]["user"] += r["u"]
        out[i]["system"] += r["n"] - r["u"]
    return {"start": lo, "end": hi, "width": width, "bins": out}


def geo_points(conn: sqlite3.Connection, case_id: int, f: EventFilter, limit: int = 20_000) -> list[dict[str, Any]]:
    where, params = where_clause(case_id, f)
    return rows(
        conn.execute(
            f"""SELECT e.id, e.ts_utc, e.lat, e.lon, e.translation, e.device_id, d.name AS device
                FROM events e JOIN devices d ON d.id = e.device_id
                WHERE {where} AND e.lat IS NOT NULL ORDER BY e.ts_utc LIMIT ?""",
            (*params, limit),
        )
    )


def tree(conn: sqlite3.Connection, case_id: int) -> dict[str, Any]:
    devices = rows(
        conn.execute(
            """SELECT d.id, d.name, d.kind, d.detected_tz, d.source_tz,
                      COUNT(e.id) AS events, COALESCE(SUM(e.is_user), 0) AS user
               FROM devices d LEFT JOIN events e ON e.device_id = d.id
               WHERE d.case_id = ? GROUP BY d.id ORDER BY d.name""",
            (case_id,),
        )
    )
    sources = rows(conn.execute("SELECT id, device_id, path, parser, status, events, note FROM sources WHERE case_id = ? ORDER BY path", (case_id,)))
    by_device: dict[int, list[dict[str, Any]]] = {}
    for s in sources:
        by_device.setdefault(s["device_id"], []).append(s)
    for d in devices:
        d["sources"] = by_device.get(d["id"], [])
    categories = rows(
        conn.execute(
            "SELECT category AS name, COUNT(*) AS events FROM events WHERE case_id = ? GROUP BY category ORDER BY events DESC",
            (case_id,),
        )
    )
    tag_sql = ", ".join(f"SUM((tags & {int(t)}) != 0) AS t{int(t)}" for t in TAG_LABELS)
    tag_row = conn.execute(f"SELECT {tag_sql} FROM events WHERE case_id = ?", (case_id,)).fetchone()
    tags = [{"bit": int(t), "name": label, "events": tag_row[f"t{int(t)}"] or 0} for t, label in TAG_LABELS.items()]
    kinds = conn.execute("SELECT COUNT(*) AS n, COALESCE(SUM(is_user), 0) AS u FROM events WHERE case_id = ?", (case_id,)).fetchone()
    alerts = {r["level"]: r["n"] for r in conn.execute("SELECT level, COUNT(*) AS n FROM alerts WHERE case_id = ? GROUP BY level", (case_id,))}
    bookmarks = conn.execute("SELECT COUNT(*) FROM bookmarks WHERE case_id = ?", (case_id,)).fetchone()[0]
    return {
        "devices": devices,
        "categories": categories,
        "tags": tags,
        "kinds": {"total": kinds["n"], "user": kinds["u"], "system": kinds["n"] - kinds["u"]},
        "alerts": alerts,
        "bookmarks": bookmarks,
    }


def summary(conn: sqlite3.Connection, case_id: int) -> dict[str, Any]:
    case = get_case(conn, case_id)
    ev = conn.execute(
        """SELECT COUNT(*) AS n, COALESCE(SUM(is_user), 0) AS u, COALESCE(SUM(year_inferred), 0) AS inferred,
                  COALESCE(SUM(generic), 0) AS generic, MIN(ts_utc) AS first, MAX(ts_utc) AS last,
                  COALESCE(SUM(time_source = 0), 0) AS naive
           FROM events WHERE case_id = ?""",
        (case_id,),
    ).fetchone()
    src = conn.execute(
        """SELECT COUNT(*) AS n, COALESCE(SUM(status = 'ok'), 0) AS ok, COALESCE(SUM(size), 0) AS bytes
           FROM sources WHERE case_id = ?""",
        (case_id,),
    ).fetchone()
    return {
        "case": case,
        "events": ev["n"],
        "user": ev["u"],
        "system": ev["n"] - ev["u"],
        "year_inferred": ev["inferred"],
        "untranslated": ev["generic"],
        "naive_time": ev["naive"],
        "first_ms": ev["first"],
        "last_ms": ev["last"],
        "sources": src["n"],
        "sources_ok": src["ok"],
        "sources_skipped": src["n"] - src["ok"],
        "bytes": src["bytes"],
        "devices": conn.execute("SELECT COUNT(*) FROM devices WHERE case_id = ?", (case_id,)).fetchone()[0],
        "ingests": list_ingests(conn, case_id),
    }


def entity_hits(conn: sqlite3.Connection, case_id: int) -> list[dict[str, Any]]:
    return rows(
        conn.execute(
            """SELECT en.id AS entity_id, en.kind, en.value, h.device_id, e.ts_utc
               FROM entity_hits h JOIN entities en ON en.id = h.entity_id LEFT JOIN events e ON e.id = h.event_id
               WHERE en.case_id = ?""",
            (case_id,),
        )
    )


# favoritos
def list_bookmarks(conn: sqlite3.Connection, case_id: int) -> list[dict[str, Any]]:
    return rows(
        conn.execute(
            """SELECT b.*, e.ts_utc, e.translation, e.raw, d.name AS device
               FROM bookmarks b JOIN events e ON e.id = b.event_id JOIN devices d ON d.id = e.device_id
               WHERE b.case_id = ? ORDER BY e.ts_utc""",
            (case_id,),
        )
    )


def add_bookmark(conn: sqlite3.Connection, case_id: int, event_id: int, label: str, note: str) -> dict[str, Any]:
    ev = conn.execute("SELECT case_id FROM events WHERE id = ?", (event_id,)).fetchone()
    if ev is None or ev["case_id"] != case_id:
        raise NotFound(f"evento {event_id} não pertence ao caso {case_id}")
    conn.execute(
        """INSERT INTO bookmarks (case_id, event_id, label, note, created_at) VALUES (?, ?, ?, ?, ?)
           ON CONFLICT (case_id, event_id) DO UPDATE SET label = excluded.label, note = excluded.note""",
        (case_id, event_id, label, note, utc_now_iso()),
    )
    return dict(conn.execute("SELECT * FROM bookmarks WHERE case_id = ? AND event_id = ?", (case_id, event_id)).fetchone())


def update_bookmark(conn: sqlite3.Connection, bookmark_id: int, label: str | None, note: str | None) -> dict[str, Any]:
    if conn.execute("SELECT id FROM bookmarks WHERE id = ?", (bookmark_id,)).fetchone() is None:
        raise NotFound(f"favorito {bookmark_id} não encontrado")
    if label is not None:
        conn.execute("UPDATE bookmarks SET label = ? WHERE id = ?", (label, bookmark_id))
    if note is not None:
        conn.execute("UPDATE bookmarks SET note = ? WHERE id = ?", (note, bookmark_id))
    return dict(conn.execute("SELECT * FROM bookmarks WHERE id = ?", (bookmark_id,)).fetchone())


def delete_bookmark(conn: sqlite3.Connection, bookmark_id: int) -> None:
    if conn.execute("DELETE FROM bookmarks WHERE id = ?", (bookmark_id,)).rowcount == 0:
        raise NotFound(f"favorito {bookmark_id} não encontrado")
