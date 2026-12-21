from __future__ import annotations

import csv
import hashlib
import io
import json
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from fastapi.testclient import TestClient

from app.exporters.csv_exporter import COLUMNS, export_csv, neutralize
from app.exporters.kml_exporter import build_kml

KML_NS = {"k": "http://www.opengis.net/kml/2.2"}


def event(**over: object) -> dict[str, object]:
    base = {
        "id": 1,
        "ts_utc": 1_741_988_282_120,
        "device": "veiculo",
        "is_user": 1,
        "category": "Veículo",
        "tags": 0,
        "translation": "Ignição ligada",
        "raw": "IVI SYS: Ignition ON",
        "source_path": "veiculo/log.txt",
        "source_sha256": "ab" * 32,
        "line_no": 0,
        "year_inferred": 0,
        "time_source": 1,
        "lat": None,
        "lon": None,
        "bookmark_id": None,
    }
    base.update(over)
    return base


def test_csv_format_and_hash(tmp_path: Path) -> None:
    path = tmp_path / "t.csv"
    rows, sha = export_csv(path, [event(), event(id=2, raw='=HYPERLINK("http://x")', year_inferred=1, line_no=41)], "America/Sao_Paulo")
    data = path.read_bytes()
    assert rows == 2
    assert data.startswith(b"\xef\xbb\xbf"), "UTF-8 com BOM para o Excel"
    assert sha == hashlib.sha256(data).hexdigest()
    table = list(csv.reader(io.StringIO(data.decode("utf-8-sig")), delimiter=";"))
    assert tuple(table[0]) == COLUMNS
    first = dict(zip(COLUMNS, table[1], strict=True))
    assert first["data_hora_local"] == "2025-03-14 18:38:02.120"
    assert first["data_hora_utc"] == "2025-03-14T21:38:02.120Z"
    assert first["deslocamento_utc"] == "UTC−03:00"
    assert first["sha256_origem"] == "ab" * 32 and first["linha"] == "1"
    second = dict(zip(COLUMNS, table[2], strict=True))
    assert second["evento_original"].startswith("'="), "fórmula neutralizada"
    assert second["ano_inferido"] == "sim" and second["linha"] == "42"


def test_neutralize() -> None:
    assert neutralize("-5 dBm") == "'-5 dBm"
    assert neutralize("normal") == "normal"


def test_kml_structure() -> None:
    points = [
        {"id": 1, "ts_utc": 1_741_988_000_000, "lat": -21.8, "lon": -46.55, "translation": "A & B", "device_id": 1, "device": "veiculo"},
        {"id": 2, "ts_utc": 1_741_988_060_000, "lat": -21.79, "lon": -46.56, "translation": "<x>", "device_id": 1, "device": "veiculo"},
        {"id": 3, "ts_utc": 1_741_988_100_000, "lat": -21.78, "lon": -46.56, "translation": "drone", "device_id": 2, "device": "drone"},
    ]
    root = ET.fromstring(build_kml(points, "Caso <teste>", "America/Sao_Paulo"))
    assert root.tag == "{http://www.opengis.net/kml/2.2}kml"
    folders = root.findall(".//k:Folder", KML_NS)
    assert [f.findtext("k:name", namespaces=KML_NS) for f in folders] == ["drone", "veiculo"]
    coords = {c.text.strip() for c in root.findall(".//k:Placemark/k:Point/k:coordinates", KML_NS)}
    assert "-46.550000,-21.800000,0" in coords, "KML usa longitude,latitude[,altitude]"
    whens = {w.text for w in root.findall(".//k:Placemark/k:TimeStamp/k:when", KML_NS)}
    assert "2025-03-14T21:33:20.000Z" in whens
    lines = root.findall(".//k:LineString", KML_NS)
    assert len(lines) == 1, "trajeto só para dispositivo com 2+ pontos"


def ingest_sample(client: TestClient, sample_dir: Path) -> int:
    case_id = client.post("/api/cases", json={"name": "Exportação", "source_tz": "America/Sao_Paulo"}).json()["id"]
    files = [p for p in sample_dir.rglob("*") if p.is_file()]
    payload = [("files", (p.name, p.read_bytes())) for p in files]
    paths = [p.relative_to(sample_dir).as_posix() for p in files]
    job = client.post(f"/api/cases/{case_id}/ingest", files=payload, data={"paths": paths})
    assert job.status_code == 202
    for _ in range(200):
        state = client.get(f"/api/jobs/{job.json()['id']}").json()
        if state["state"] in ("concluido", "erro"):
            break
        time.sleep(0.05)
    assert state["state"] == "concluido", state
    return case_id


def test_api_flow_and_exports(client: TestClient, sample_dir: Path) -> None:
    case_id = ingest_sample(client, sample_dir)

    events = client.get(f"/api/cases/{case_id}/events", params={"q": "Ignition", "limit": 5}).json()
    assert events["total"] >= 2
    ev = events["items"][0]
    detail = client.get(f"/api/events/{ev['id']}").json()
    assert detail["context"]["lines"] and detail["source_sha256"]

    near = client.get(f"/api/events/{ev['id']}/neighbors", params={"minutes": 2}).json()
    assert all(abs(i["delta_ms"]) <= 120_000 for i in near["items"])

    histo = client.get(f"/api/cases/{case_id}/histogram", params={"bins": 50}).json()
    assert sum(b["user"] + b["system"] for b in histo["bins"]) == client.get(f"/api/cases/{case_id}/events", params={"limit": 1}).json()["total"]

    links = client.get(f"/api/cases/{case_id}/links").json()
    strengths = {(link["kind"], link["value"]): link["strength"] for link in links["links"]}
    assert strengths[("Serial USB", "4C530001230315117053")] == "FORTE"
    assert strengths[("MAC/BD_ADDR", "3C:8D:20:4A:11:7E")] == "FORTE"
    assert strengths[("Coordenada GNSS", "-21.7881,-46.5613")] == "MODERADO"

    bm = client.post(f"/api/cases/{case_id}/bookmarks", json={"event_id": ev["id"], "label": "partida"}).json()
    assert client.get(f"/api/cases/{case_id}/events", params={"bookmarked": True}).json()["total"] == 1

    res = client.get(f"/api/cases/{case_id}/export/csv", params={"q": "Ignition"})
    assert res.status_code == 200 and res.headers["x-rows"] == str(events["total"])
    assert res.headers["x-content-sha256"] == hashlib.sha256(res.content).hexdigest()

    kml = client.get(f"/api/cases/{case_id}/export/kml")
    assert kml.status_code == 200 and b"<kml" in kml.content

    report = client.get(f"/api/cases/{case_id}/export/report.json").json()
    assert report and json.dumps(report)
    html = client.get(f"/api/cases/{case_id}/export/report.html")
    assert html.status_code == 200 and "<script" not in html.text

    ingest_id = client.get(f"/api/cases/{case_id}").json()["ingests"][0]["id"]
    manifest = client.get(f"/api/cases/{case_id}/manifests/{ingest_id}")
    assert hashlib.sha256(manifest.content).hexdigest() == manifest.headers["x-content-sha256"]

    assert client.delete(f"/api/bookmarks/{bm['id']}").status_code == 204


def test_changing_source_timezone_recalculates_naive_events(client: TestClient, tmp_path: Path) -> None:
    case_id = client.post("/api/cases", json={"name": "Fuso", "source_tz": "America/Sao_Paulo"}).json()["id"]
    content = b"2025-03-14 18:00:00 evento sem fuso\n2025-03-14T18:00:00Z evento com fuso\n"
    job = client.post(f"/api/cases/{case_id}/ingest", files=[("files", ("app.log", content))], data={"paths": "celular/app.log"}).json()
    for _ in range(100):
        if client.get(f"/api/jobs/{job['id']}").json()["state"] == "concluido":
            break
        time.sleep(0.05)

    def instants() -> list[int]:
        return sorted(e["ts_utc"] for e in client.get(f"/api/cases/{case_id}/events").json()["items"])

    explicit, naive_sp = 1_741_975_200_000, 1_741_986_000_000
    assert instants() == [explicit, naive_sp]
    res = client.patch(f"/api/cases/{case_id}", json={"source_tz": "UTC"}).json()
    assert res["recalculated"] == 1
    assert instants() == [explicit, explicit], "só o evento sem fuso é recalculado"
