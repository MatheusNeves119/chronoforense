from __future__ import annotations

import io
import stat
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.core.ingestion import InputItem, Limits, decode_text, iter_inputs, safe_member_name, sniff_binary
from app.models import Alert

LIMITS = Limits(max_file_bytes=1024 * 1024, max_archive_total_bytes=4 * 1024 * 1024, max_archive_entries=50, max_compression_ratio=100, max_archive_depth=2)


def members(items: list[InputItem], limits: Limits = LIMITS) -> tuple[dict[str, bytes], list[Alert]]:
    alerts: list[Alert] = []
    out = {m.path: m.read() for m in iter_inputs(items, limits, alerts)}
    return out, alerts


def make_zip(path: Path, entries: dict[str, bytes], *, symlink: str | None = None) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
        if symlink:
            info = zipfile.ZipInfo(symlink)
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(info, "/etc/passwd")
    return path


@pytest.mark.parametrize("name", ["../evil.txt", "a/../../evil.txt", "/etc/passwd", "C:\\Windows\\x.txt", "..\\..\\x.txt", "a\x00b", ""])
def test_unsafe_names_rejected(name: str) -> None:
    assert safe_member_name(name) is None


def test_safe_names_normalized() -> None:
    assert safe_member_name("android\\logcat.txt") == "android/logcat.txt"
    assert safe_member_name("./a//b.txt") == "a/b.txt"


def test_zip_slip_entries_are_skipped_not_written(tmp_path: Path) -> None:
    archive = make_zip(tmp_path / "caso.zip", {"android/ok.txt": b"2025-03-14 10:00:00 ok", "../../fora.txt": b"x"}, symlink="link")
    out, alerts = members([InputItem(archive, "caso.zip")])
    assert list(out) == ["caso/android/ok.txt"]
    codes = {a.code for a in alerts}
    assert {"zip_slip", "zip_symlink"} <= codes
    assert not (tmp_path.parent / "fora.txt").exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["caso.zip"], "nada é extraído para o disco"


def test_zip_bomb_ratio_is_refused(tmp_path: Path) -> None:
    archive = make_zip(tmp_path / "bomba.zip", {"zeros.txt": b"0" * (2 * 1024 * 1024)})
    out, alerts = members([InputItem(archive)], Limits(10 * 1024 * 1024, 50 * 1024 * 1024, 50, 100, 2))
    assert not out and any(a.code == "zip_bomb" for a in alerts)


def test_nested_zip_depth_limit(tmp_path: Path) -> None:
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as zf:
        zf.writestr("log.txt", "2025-03-14 10:00:00 dentro")
    archive = make_zip(tmp_path / "externo.zip", {"interno.zip": inner.getvalue()})
    out, _ = members([InputItem(archive)])
    assert list(out) == ["externo/interno/log.txt"]

    shallow = Limits(LIMITS.max_file_bytes, LIMITS.max_archive_total_bytes, 50, 100, 1)
    out, _ = members([InputItem(archive)], shallow)
    assert list(out) == ["externo/interno.zip"], "além da profundidade, o .zip interno não é aberto"


def test_entry_budget(tmp_path: Path) -> None:
    archive = make_zip(tmp_path / "muitos.zip", {f"f{i}.txt": b"x" for i in range(60)})
    with pytest.raises(Exception, match="entradas"):
        members([InputItem(archive)])


def test_corrupt_zip_alert(tmp_path: Path) -> None:
    bad = tmp_path / "ruim.zip"
    bad.write_text("isto não é zip", encoding="utf-8")
    out, alerts = members([InputItem(bad)])
    assert not out and alerts[0].code == "zip_invalido"


def test_oversized_file_raises_on_read(tmp_path: Path) -> None:
    big = tmp_path / "grande.txt"
    big.write_bytes(b"a" * (LIMITS.max_file_bytes + 1))
    alerts: list[Alert] = []
    (member,) = list(iter_inputs([InputItem(big)], LIMITS, alerts))
    with pytest.raises(Exception, match="limite"):
        member.read()


def test_encoding_fallback() -> None:
    assert decode_text("ação".encode()) == ("ação", "utf-8")
    assert decode_text("\ufeffação".encode()) == ("ação", "utf-8-sig")
    assert decode_text("ação".encode("cp1252")) == ("ação", "cp1252")
    text, enc = decode_text("log".encode("utf-16"))
    assert text == "log" and enc.startswith("utf-16")


def test_binary_and_hive_detection() -> None:
    assert sniff_binary(b"regf" + bytes(100))[0] == "hive"
    assert sniff_binary(b"SQLite format 3\x00" + bytes(10))[0] == "sqlite"
    assert sniff_binary(b"2025-03-14 texto") is None


def test_upload_rejects_unsafe_paths(client: TestClient, settings: Settings) -> None:
    case = client.post("/api/cases", json={"name": "Upload", "source_tz": "UTC"}).json()
    res = client.post(f"/api/cases/{case['id']}/ingest", files=[("files", ("x.txt", b"2025-01-01 10:00:00 a"))], data={"paths": "../../x.txt"})
    assert res.status_code == 400
    assert not any(settings.staging_dir.iterdir()), "área temporária é limpa após recusa"


def test_server_only_answers_local_hosts(settings: Settings) -> None:
    from app.main import create_app

    with TestClient(create_app(settings), base_url="http://evil.example") as c:
        assert c.get("/api/health").status_code == 400
    with TestClient(create_app(settings), base_url="http://127.0.0.1:8765") as c:
        res = c.get("/api/health")
        assert res.status_code == 200
        assert "frame-ancestors 'none'" in res.headers["content-security-policy"]
        assert res.headers["x-content-type-options"] == "nosniff"
