from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.config import Settings
from app.core import pipeline
from app.core.ingestion import InputItem, device_of, strip_common_root
from app.database import Database
from app.models import TimeSource
from app.parsers import SourceText, registered, select_parser


def parse(path: str, text: str):
    parser = select_parser(path, text)
    return parser, parser.parse(SourceText(path, path.split("/", maxsplit=1)[0], text))


def test_registry_contains_all_device_parsers() -> None:
    names = {cls.name for cls in registered()}
    assert {"android", "ios", "windows", "vehicle", "drone", "smartwatch"} <= names


@pytest.mark.parametrize(
    ("path", "text", "expected"),
    [
        ("x/logcat.txt", "--------- beginning of main\n03-14 18:02:10.004  1532  1580 I ActivityManager: x\n", "android"),
        ("x/info.txt", "DeviceName: Teste\nUniqueDeviceID: 00008110-000A1B2C3D4E5F6A\nProductType: iPhone14,5\n", "ios"),
        ("x/a.ips", '{"timestamp":"2025-03-14 18:22:33.00 -0300"}\n{}', "ios"),
        ("x/out.txt", "samparse v.20220921\nUsername : u [1001]\n", "windows"),
        ("veiculo/log.txt", "2025-03-14T18:38:02-03:00 IVI SYS: Ignition ON\n", "vehicle"),
        ("drone/voo.log", "2025-03-14T21:55:31Z FlightPilot: Motors START\n2025-03-14T21:55:40Z TAKEOFF\n", "drone"),
        ("relogio/w.log", "ts=1741937400000 WearOS HeartRate 70 bpm\n", "smartwatch"),
        ("misc/app.log", "2025-03-14 10:00:00 qualquer coisa\n", "generic"),
    ],
)
def test_detection(path: str, text: str, expected: str) -> None:
    assert select_parser(path, text).name == expected


def test_android_dumpsys_anchoring_and_sections() -> None:
    text = """DUMP OF SERVICE alarm:
  nowRTC=1742002200000=2025-03-14 22:30:00.000 nowELAPSED=55668123
  RTC_WAKEUP #0: Alarm{5f3c2a1 type 0 origWhen 1745725656 com.whatsapp}
    type=RTC_WAKEUP origWhen=+1h2m3s456ms window=+15m0s repeatInterval=0
DUMP OF SERVICE bluetooth_manager:
  address: 3C:8D:20:4A:11:7E
  time since enabled: 03:12:40.512
Enable log:
  03-14 19:17:19.512 Enabled by com.android.systemui
DUMP OF SERVICE fingerprint:
{"prints":[{"id":0,"count":2,"accept":57,"reject":4,"lockout":0,"permanentLockout":0}]}
DUMP OF SERVICE netstats:
    ident=[{type=WIFI, networkId="REDE_CASA"}] uid=10123 set=DEFAULT
        st=1741946400 rb=1048576 rp=900 tb=262144 tp=400 op=0
"""
    parser, out = parse("android/bugreport.txt", text)
    assert parser.name == "android"
    rtc = 1_742_002_200_000
    by_text = {r.translation: r for r in out.records if r.translation}

    alarm = next(r for r in out.records if r.translation and r.translation.startswith("Alarme agendado"))
    assert "WhatsApp" in alarm.translation
    assert alarm.time.source is TimeSource.ANCHORED and alarm.time.utc_ms == rtc + 3_723_456

    enabled = next(r for t, r in by_text.items() if t.startswith("Bluetooth ativado"))
    assert enabled.time.utc_ms == rtc - (((3 * 60 + 12) * 60 + 40) * 1000 + 512)

    toggled = next(r for t, r in by_text.items() if t.startswith("Bluetooth ligado por"))
    assert toggled.time.partial == (3, 14, 19, 17, 19, 512)

    net = next(r for t, r in by_text.items() if t.startswith("Uso de dados"))
    assert net.time.source is TimeSource.UNIX and "REDE_CASA" in net.translation

    facts = {f.key: f.value for f in out.facts}
    assert facts["Digitais cadastradas (usuário 0)"] == "2"
    assert facts["Leituras de digital rejeitadas (usuário 0)"] == "4"
    assert "Relógio de referência (nowRTC)" in facts
    assert not any("nowRTC" in r.raw for r in out.records)


def test_ios_ideviceinfo_facts_and_timezone() -> None:
    text = (
        "DeviceName: iPhone de Teste\nUniqueDeviceID: 00008110-000A1B2C3D4E5F6A\nProductType: iPhone14,5\nProductVersion: 17.4\nTimeZone: America/Sao_Paulo\n"
    )
    _, out = parse("iphone/ideviceinfo.txt", text)
    assert out.timezone == "America/Sao_Paulo"
    keys = {f.key for f in out.facts}
    assert "UDID (UniqueDeviceID)" in keys and "Nome do aparelho (DeviceName)" in keys
    assert not out.records


def test_ios_syslog_counts_private_fields() -> None:
    text = (
        "Mar 14 18:21:40 iPhone locationd[90] <Notice>: Location fix <private> accuracy <private>\n"
        "Mar 14 18:20:03 iPhone SpringBoard[58] <Notice>: Face ID match success\n"
    )
    _, out = parse("iphone/idevicesyslog.txt", text)
    assert len(out.records) == 2
    assert {f.key: f.value for f in out.facts}["Campos <private> no syslog"] == "2"
    assert out.alerts[0].code == "ios_private"


def test_ios_ips_report() -> None:
    header = {"app_name": "WhatsApp", "timestamp": "2025-03-14 18:22:33.00 -0300", "bundleID": "net.whatsapp.WhatsApp", "bug_type": "309"}
    body = {"exception": {"type": "EXC_CRASH", "signal": "SIGABRT"}}
    _, out = parse("iphone/CrashReports/x.ips", json.dumps(header) + "\n" + json.dumps(body))
    (record,) = out.records
    assert record.time.source is TimeSource.EXPLICIT
    assert "WhatsApp" in record.translation and "EXC_CRASH" in record.translation and "309" in record.translation


def test_ideviceinstaller_list() -> None:
    text = 'CFBundleIdentifier, CFBundleVersion, CFBundleDisplayName\nnet.whatsapp.WhatsApp, "24.5.75", "WhatsApp"\ncom.google.Maps, "6.1", "Google Maps"\n'
    _, out = parse("iphone/apps.txt", text)
    assert sum(f.key == "App instalado" for f in out.facts) == 2


def test_regripper_plugins() -> None:
    text = """usbstor v.20200515
Disk&Ven_SanDisk&Prod_Cruzer_Blade&Rev_1.00 [2025-03-14 11:05:33Z]
  S/N: 4C530001230315117053&0 [2025-03-14 11:05:33Z]
  Last Arrival    : 2025-03-14 11:05:31Z
  Last Removal    : never
----------------------------------------
timezone v.20200518
LastWrite Time 2025-01-10 14:02:11Z
  TimeZoneKeyName-> E. South America Standard Time
----------------------------------------
networklist v.20200518
(Software) Collects network info
REDE_CASA
  DateLastConnected: 2025-03-14 18:09:55
  DefaultGatewayMac: A4-2B-B0-10-20-30
----------------------------------------
samparse v.20220921
Username        : usuario_teste [1001]
Last Login Date : 2025-03-14 10:58:12Z
Pwd Fail Date   : 2025-03-14 10:57:40Z
----------------------------------------
recentdocs v.20200427
LastWrite Time: 2025-03-14 11:06:41Z
  2 = Relatorio_Final.docx
  1 = planilha.xlsx
"""
    parser, out = parse("windows/rip_all.txt", text)
    assert parser.name == "windows"
    assert out.timezone == "America/Sao_Paulo"
    texts = [r.translation for r in out.records]
    assert any("USB SanDisk Cruzer Blade conectado" in t for t in texts)
    assert not any("removido" in t for t in texts), "valor 'never' não pode virar evento"
    assert any(t.startswith("Chave de fuso horário") for t in texts)
    lan = next(r for r in out.records if "REDE_CASA" in r.translation)
    assert lan.time.source is TimeSource.NAIVE, "DateLastConnected é horário local sem fuso"
    login = next(r for r in out.records if r.translation.startswith("Login da conta"))
    assert login.is_user and "usuario_teste (RID 1001)" in login.translation
    recent = [r for r in out.records if "RecentDocs" in r.translation]
    assert len(recent) == 1 and "Relatorio_Final.docx" in recent[0].translation
    facts = {f.key: f.value for f in out.facts}
    assert facts["USB SanDisk Cruzer Blade: número de série"] == "4C530001230315117053"
    assert facts["Rede 'REDE_CASA': DefaultGatewayMac"] == "A4-2B-B0-10-20-30"


def test_regripper_dirty_hive_mention() -> None:
    _, out = parse("windows/rip.txt", "samparse v.1\nWARNING: hive is dirty, transaction log not replayed\n")
    assert any(a.code == "hive_suja" for a in out.alerts)


def test_drone_exif_line() -> None:
    _, out = parse("drone/voo.log", "2025-03-14T21:57:02.050Z FlightPilot: EXIF file=DJI_0001.JPG DateTimeOriginal=2025:03:14 18:57:02\n")
    (record,) = out.records
    assert record.time.source is TimeSource.NAIVE and "DJI_0001.JPG" in record.translation and "sem fuso" in record.translation


def test_device_names_from_paths() -> None:
    assert device_of("android/databases/msgstore.db") == "android"
    assert device_of("iphone/CrashReports/a.ips") == "iphone"
    assert device_of("logs/android/x.txt") == "android"
    assert device_of("logcat.txt", "android") == "android"
    assert device_of("logcat.txt") == "(raiz)"
    assert strip_common_root(["caso/a/x", "caso/b/y"]) == "caso/"
    assert strip_common_root(["a/x", "b/y"]) == ""


def test_sample_case_end_to_end(sample_dir: Path, settings: Settings, db: Database) -> None:
    with db.connect() as conn:
        from app import database as dbm

        case_id = dbm.create_case(conn, "Amostra", "", "America/Sao_Paulo")["id"]
    summary = pipeline.ingest(db, settings, case_id, [InputItem(sample_dir, sample_dir.name)])
    assert set(summary.devices) == {"android", "drone", "iphone", "relogio", "roteador", "veiculo", "windows"}
    assert summary.events > 300 and summary.skipped == 3

    with db.connect() as conn:
        sources = {r["path"]: r for r in conn.execute("SELECT path, parser, year_basis FROM sources")}
        assert sources["android/logcat_threadtime.txt"]["year_basis"].startswith("2025")
        assert sources["roteador/syslog.txt"]["year_basis"].startswith("2025: ano da data de modificação")
        assert sources["veiculo/central_multimidia.log"]["parser"] == "vehicle"
        tz = dict(conn.execute("SELECT name, detected_tz FROM devices").fetchall())
        assert tz["windows"] == "America/Sao_Paulo" and tz["iphone"] == "America/Sao_Paulo"
        alert_paths = dict(conn.execute("SELECT code, path FROM alerts").fetchall())
        assert {"hive_suja", "binario_sqlite", "binario_hive", "ios_private"} <= set(alert_paths)
        assert alert_paths["hive_suja"] == "windows/hives/SYSTEM.LOG1", "caminho relativo ao caso, sem a pasta raiz"
        ignition = conn.execute("SELECT ts_utc FROM events WHERE raw LIKE '%Ignition ON%'").fetchone()[0]
        assert ignition == 1_741_988_282_120

    manifest = Path(summary.manifest_path)
    assert manifest.exists() and Path(f"{manifest}.sha256").exists()
    data = json.loads(manifest.read_text(encoding="utf-8"))
    assert len(data["arquivos"]) == summary.files
