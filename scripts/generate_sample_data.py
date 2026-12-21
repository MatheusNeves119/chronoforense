"""Gera um caso sintético, 100% anônimo e determinístico, com seis dispositivos e um roteador.

Narrativa (14/03/2025, horário de Brasília): um usuário sai de casa com o celular Android, pareia
com a central multimídia do carro, recebe uma ligação de um iPhone, chega a uma praça onde um drone
decola dois minutos depois, e volta para casa. O relógio perde o link Bluetooth quando o celular sai
e o reconecta na volta; o notebook Windows guarda o mesmo roteador e o mesmo pendrive visto no carro.

Todos os identificadores são fictícios: e-mails em example.com, telefone 90000-0001, IMEIs com TAC
sintético (dígito verificador Luhn válido), MACs e números de série inventados.

Uso: python scripts/generate_sample_data.py [--out sample_data]
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Sao_Paulo")
DAY = (2025, 3, 14)
SEED = 20250314

PHONE_BT = "3C:8D:20:4A:11:7E"
PHONE_WIFI_RANDOM = "da:a1:19:5e:22:01"
CAR_BT = "C8:4F:0E:21:9A:03"
IPHONE_BT = "F0:99:B6:42:7C:15"
WATCH_BT = "D4:3A:2C:55:10:9B"
ROUTER_BSSID = "a4:2b:b0:10:20:30"
USB_SERIAL = "4C530001230315117053"
EMAIL = "usuario.teste@example.com"
PHONE_NUMBER = "+55 11 90000-0001"
UDID = "00008110-000A1B2C3D4E5F6A"
PLAZA = (-21.78812, -46.56134)


def luhn_complete(body: str) -> str:
    total = 0
    for i, ch in enumerate(reversed(body)):
        n = int(ch)
        if i % 2 == 0:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return body + str((10 - total % 10) % 10)


ANDROID_IMEI = luhn_complete("35000011000001")
IPHONE_IMEI = luhn_complete("35000022000002")


def at(h: int, m: int, s: int = 0, ms: int = 0) -> datetime:
    return datetime(*DAY, h, m, s, ms * 1000, tzinfo=TZ)


def android_md(t: datetime) -> str:
    return t.strftime("%m-%d %H:%M:%S.") + f"{t.microsecond // 1000:03d}"


def syslog(t: datetime) -> str:
    return t.strftime("%b %d %H:%M:%S")


def iso_offset(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}" + t.strftime("%z")[:3] + ":" + t.strftime("%z")[3:]


def iso_z(t: datetime) -> str:
    u = t.astimezone(UTC)
    return u.strftime("%Y-%m-%dT%H:%M:%S.") + f"{u.microsecond // 1000:03d}Z"


def rr(t: datetime) -> str:
    return t.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%SZ")


def local_naive(t: datetime) -> str:
    return t.strftime("%Y-%m-%d %H:%M:%S")


def epoch_ms(t: datetime) -> int:
    return int(t.timestamp() * 1000)


def every(start: datetime, end: datetime, step: timedelta, rng: random.Random, jitter_s: float = 0) -> Iterator[datetime]:
    t = start
    while t <= end:
        yield t + timedelta(seconds=rng.uniform(0, jitter_s)) if jitter_s else t
        t += step


def path_between(a: tuple[float, float], b: tuple[float, float], n: int) -> list[tuple[float, float]]:
    return [(a[0] + (b[0] - a[0]) * i / (n - 1), a[1] + (b[1] - a[1]) * i / (n - 1)) for i in range(n)]


# Android
def android_logcat(rng: random.Random) -> str:
    def log(t: datetime, level: str, tag: str, msg: str, pid: int = 1532, tid: int = 1601) -> tuple[datetime, str]:
        return t, f"{android_md(t)} {pid:5d} {tid:5d} {level} {tag}: {msg}"

    lines = [
        log(at(7, 2, 11, 420), "I", "BluetoothManagerService", f'Bluetooth adapter enabled, local address {PHONE_BT} name="Galaxy de Teste"'),
        log(at(7, 5, 40, 118), "I", "SyncManager", f"Gmail account sync complete account={EMAIL}", 2410, 2410),
        log(at(7, 6, 0, 0), "I", "PhoneInterfaceManager", f"getImeiForSlot slot=0 IMEI={ANDROID_IMEI}"),
        log(at(18, 2, 10, 4), "I", "PowerManagerService", "Waking up from sleep (uid 1000 reason=WAKE_REASON_POWER_BUTTON)"),
        log(at(18, 2, 10, 500), "I", "KeyguardViewMediator", "KEYGUARD_SHOWN"),
        log(at(18, 2, 12, 731), "I", "FingerprintService", "onAuthenticated: fingerprint matched, result=success user=0"),
        log(at(18, 2, 12, 900), "I", "KeyguardViewMediator", "KEYGUARD_HIDDEN"),
        log(at(18, 2, 15, 300), "I", "ActivityTaskManager", "START u0 {act=android.intent.action.MAIN cmp=com.whatsapp/.HomeActivity} from uid 10123"),
        log(at(18, 5, 2, 10), "W", "FingerprintService", "authenticate: fingerprint not matched, result=rejected acquiredInfo=0 package=com.whatsapp"),
        log(at(18, 10, 2, 331), "I", "WifiClientModeImpl", f'disconnected from SSID="REDE_CASA" BSSID={ROUTER_BSSID} reason=3', 1532, 1720),
        log(at(18, 31, 20), "I", "LocationManagerService", "location fix provider=gps lat=-21.79910 lon=-46.56020 acc=4.0"),
        log(at(18, 38, 41, 120), "I", "BluetoothAdapterService", f'HFP connected to device name="Central Multimidia" {CAR_BT}'),
        log(at(18, 39, 3, 0), "I", "BluetoothPbap", "PBAP phonebook pulled by remote device, 312 contacts sent"),
        log(at(18, 46, 3, 900), "I", "Telecom", f"Incoming call from {PHONE_NUMBER} state=RINGING"),
        log(at(18, 47, 40, 300), "I", "Telecom", "Call disconnected cause=REMOTE duration=97s"),
        log(at(18, 53, 8, 2), "I", "BluetoothAdapterService", f"HFP disconnected from {CAR_BT}"),
        log(at(18, 55, 1, 800), "I", "ActivityTaskManager", "START u0 {cmp=com.synth.flightpilot/.MainActivity} from uid 10201"),
        log(at(19, 10, 0, 0), "I", "BluetoothManagerService", "Bluetooth turned off by com.android.bluetooth"),
        log(at(19, 17, 19, 512), "I", "BluetoothManagerService", "Bluetooth turned on by com.android.systemui"),
        log(at(21, 12, 30, 0), "I", "WifiClientModeImpl", f'connected to SSID="REDE_CASA" BSSID={ROUTER_BSSID} MAC={PHONE_WIFI_RANDOM}', 1532, 1720),
        log(at(21, 15, 0, 410), "I", "WearableService", f'companion connected name="Relogio de Teste" {WATCH_BT}'),
        log(at(22, 31, 5, 0), "I", "PowerManagerService", "Going to sleep due to power button (uid 1000) SCREEN_NON_INTERACTIVE"),
    ]
    for t in every(at(6, 0), at(23, 30), timedelta(minutes=9), rng, jitter_s=120):
        level = rng.randint(15, 100)
        lines.append(log(t, "D", "BatteryService", f"battery level={level}% status=discharging temperature=31.{rng.randint(0, 9)}C", 1532, 1650))
    for t in every(at(6, 30), at(23, 0), timedelta(minutes=23), rng, jitter_s=300):
        lines.append(log(t, "D", "WifiScanner", f"scan results available count={rng.randint(3, 19)}", 1532, 1720))
    lines.sort()
    return "--------- beginning of main\n" + "\n".join(text for _, text in lines) + "\n"


def android_bugreport() -> str:
    collected = at(22, 30, 0)
    rtc = epoch_ms(collected)
    elapsed = 15 * 3600 * 1000 + 27 * 60 * 1000 + 48_123
    enabled_for = collected - at(19, 17, 19, 512)
    h, rem = divmod(int(enabled_for.total_seconds() * 1000), 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    netstats_start = int(at(7, 0).timestamp())
    return f"""========================================================
== dumpstate: {local_naive(collected)}
========================================================
DUMP OF SERVICE alarm:
Current Alarm Manager state:
  nowRTC={rtc}={local_naive(collected)}.000 nowELAPSED={elapsed}
  mLastTimeChangeClockTime={rtc - 3_600_000}

  Pending alarm batches: 2
  RTC_WAKEUP #0: Alarm{{5f3c2a1 type 0 origWhen {rtc + 3_723_456} com.whatsapp}}
    tag=*walarm*:com.whatsapp.messaging.PING
    type=RTC_WAKEUP origWhen=+1h2m3s456ms window=+15m0s repeatInterval=0 count=0 flags=0x9
  RTC #1: Alarm{{9a8b7c6 type 1 origWhen {rtc + 28_800_000} com.google.android.deskclock}}
    tag=*alarm*:com.google.android.deskclock.ALARM_ALERT
    type=RTC origWhen=+8h0m0s window=0 repeatInterval=0 count=0 flags=0x3

DUMP OF SERVICE bluetooth_manager:
Bluetooth Status
  enabled: true
  state: ON
  address: {PHONE_BT}
  name: Galaxy de Teste
  time since enabled: {h:02d}:{m:02d}:{s:02d}.{ms:03d}

Enable log:
  {android_md(at(7, 2, 11, 420))} Enabled by com.android.systemui
  {android_md(at(19, 10, 0))} Disabled by com.android.bluetooth
  {android_md(at(19, 17, 19, 512))} Enabled by com.android.systemui

DUMP OF SERVICE fingerprint:
{{"prints":[{{"id":0,"count":2,"accept":57,"reject":4,"lockout":0,"permanentLockout":0}}]}}

DUMP OF SERVICE usagestats:
  time="{local_naive(at(18, 2, 15))}" type=ACTIVITY_RESUMED package=com.whatsapp class=com.whatsapp.HomeActivity
  time="{local_naive(at(18, 6, 40))}" type=ACTIVITY_PAUSED package=com.whatsapp class=com.whatsapp.HomeActivity
  time="{local_naive(at(18, 30, 5))}" type=ACTIVITY_RESUMED package=com.google.android.apps.maps class=com.google.android.maps.MapsActivity
  time="{local_naive(at(18, 55, 2))}" type=ACTIVITY_RESUMED package=com.synth.flightpilot class=com.synth.flightpilot.MainActivity
  time="{local_naive(at(19, 8, 30))}" type=ACTIVITY_PAUSED package=com.synth.flightpilot class=com.synth.flightpilot.MainActivity

DUMP OF SERVICE netstats:
  UID stats:
    ident=[{{type=WIFI, ratType=-1, networkId="REDE_CASA", metered=false}}] uid=10123 set=DEFAULT tag=0x0
      NetworkStatsHistory: bucketDuration=7200
        st={netstats_start} rb=1048576 rp=900 tb=262144 tp=400 op=0
        st={netstats_start + 7200} rb=524288 rp=410 tb=131072 tp=220 op=0
    ident=[{{type=MOBILE, ratType=13, metered=true}}] uid=10201 set=DEFAULT tag=0x0
      NetworkStatsHistory: bucketDuration=7200
        st={int(at(17, 0).timestamp())} rb=73400320 rp=51000 tb=2097152 tp=3100 op=0

DUMP OF SERVICE time_detector:
  {android_md(at(6, 58, 12, 4))} suggestNetworkTime: NetworkTimeSuggestion{{unixEpochTime={epoch_ms(at(6, 58, 12, 4))}}}
"""


# iPhone
def iphone_files() -> dict[str, str]:
    syslog_lines = [
        (at(18, 20, 1), "SpringBoard(FrontBoard)[58] <Notice>: Screen turned on"),
        (at(18, 20, 3), "SpringBoard[58] <Notice>: Face ID match success, unlocking device"),
        (at(18, 20, 5), f"accountsd[120] <Notice>: Account refresh complete for {EMAIL}"),
        (at(18, 21, 40), "locationd[90] <Notice>: Location fix <private> accuracy <private>"),
        (at(18, 22, 33), "ReportCrash[300] <Error>: Saved crash report for WhatsApp[2201]"),
        (at(18, 45, 2), f'bluetoothd[95] <Notice>: Connected to device name="Central Multimidia" {CAR_BT}'),
        (at(18, 46, 0), "callservicesd[140] <Notice>: Outgoing call started to <private>"),
        (at(18, 47, 41), "callservicesd[140] <Notice>: Call ended"),
        (at(18, 53, 10), f"bluetoothd[95] <Notice>: Disconnected from {CAR_BT}"),
        (at(19, 40, 0), "SpringBoard[58] <Notice>: Passcode failed attempt 1"),
        (at(19, 40, 9), "SpringBoard[58] <Notice>: Face ID match success, unlocking device"),
    ]
    ips_header = {
        "app_name": "WhatsApp",
        "timestamp": "2025-03-14 18:22:33.00 -0300",
        "app_version": "24.5.75",
        "bundleID": "net.whatsapp.WhatsApp",
        "os_version": "iPhone OS 17.4 (21E219)",
        "bug_type": "309",
        "incident_id": "0F1E2D3C-4B5A-6978-8796-A5B4C3D2E1F0",
        "name": "WhatsApp",
    }
    ips_body = {"captureTime": "2025-03-14 18:22:33.0000 -0300", "exception": {"type": "EXC_CRASH", "signal": "SIGABRT"}}
    return {
        "iphone/ideviceinfo.txt": "\n".join(
            [
                "ActivationState: Activated",
                "BluetoothAddress: " + IPHONE_BT.lower(),
                "BuildVersion: 21E219",
                "DeviceName: iPhone de Teste",
                f"InternationalMobileEquipmentIdentity: {IPHONE_IMEI}",
                f"PhoneNumber: {PHONE_NUMBER}",
                "ProductType: iPhone14,5",
                "ProductVersion: 17.4",
                "SerialNumber: SYNTHSER0001",
                "TimeZone: America/Sao_Paulo",
                f"UniqueDeviceID: {UDID}",
                "WiFiAddress: f0:99:b6:42:7c:14",
            ]
        )
        + "\n",
        "iphone/ideviceinstaller.txt": "CFBundleIdentifier, CFBundleVersion, CFBundleDisplayName\n"
        'net.whatsapp.WhatsApp, "24.5.75", "WhatsApp"\n'
        'com.google.Maps, "6.110.0", "Google Maps"\n'
        'com.synth.flightpilot, "5.9.1", "FlightPilot"\n',
        "iphone/idevicesyslog.txt": "\n".join(f"{syslog(t)} iPhone-de-Teste {msg}" for t, msg in syslog_lines) + "\n",
        "iphone/CrashReports/WhatsApp-2025-03-14-182233.ips": json.dumps(ips_header) + "\n" + json.dumps(ips_body, indent=2) + "\n",
    }


# Windows (saídas do RegRipper)
def windows_files() -> dict[str, str]:
    system = f"""usbstor v.20200515
(System) Get USBStor key info

USBStor
ControlSet001\\Enum\\USBStor

Disk&Ven_SanDisk&Prod_Cruzer_Blade&Rev_1.00 [{rr(at(8, 5, 33))}]
  S/N: {USB_SERIAL}&0 [{rr(at(8, 5, 33))}]
  FriendlyName    : SanDisk Cruzer Blade USB Device
  First InstallDate : {rr(datetime(2025, 2, 3, 10, 20, 11, tzinfo=TZ))}
  InstallDate     : {rr(datetime(2025, 2, 3, 10, 20, 11, tzinfo=TZ))}
  Last Arrival    : {rr(at(8, 5, 31))}
  Last Removal    : {rr(at(9, 40, 9))}
----------------------------------------
mountdev v.20200517
(System) Return contents of System hive MountedDevices key

MountedDevices
LastWrite time = {rr(at(8, 5, 34))}
\\DosDevices\\E:
  _??_USBSTOR#Disk&Ven_SanDisk&Prod_Cruzer_Blade&Rev_1.00#{USB_SERIAL}&0#{{53f56307-b6bf-11d0-94f2-00a0c91efb8b}}
----------------------------------------
timezone v.20200518
(System) Get TimeZoneInformation key contents

TimeZoneInformation key
ControlSet001\\Control\\TimeZoneInformation
LastWrite Time {rr(datetime(2025, 1, 10, 11, 2, 11, tzinfo=TZ))}
  DaylightName   -> @tzres.dll,-391
  StandardName   -> @tzres.dll,-392
  Bias           -> 180 (3 hours)
  ActiveTimeBias -> 180 (3 hours)
  TimeZoneKeyName-> E. South America Standard Time
"""
    software = f"""networklist v.20200518
(Software) Collects network info from NetworkList key

REDE_CASA
  Key LastWrite    : {rr(at(18, 9, 58))}
  DateLastConnected: {local_naive(at(18, 9, 55))}
  DateCreated      : 2024-11-02 09:14:37
  DefaultGatewayMac: {ROUTER_BSSID.upper().replace(":", "-")}
  Type             : wireless

CAFE_PRACA_VISITANTE
  Key LastWrite    : {rr(datetime(2025, 3, 8, 16, 0, 2, tzinfo=TZ))}
  DateLastConnected: 2025-03-08 16:00:01
  DateCreated      : 2025-03-08 15:12:44
  DefaultGatewayMac: 0E-91-7C-33-21-AA
  Type             : wireless
----------------------------------------
winver v.20200525
(Software) Get Windows version & build info

ProductName               Windows 10 Pro
CurrentVersion            6.3
CurrentBuild              19045
DisplayVersion            22H2
RegisteredOwner           usuario_teste
InstallDate               {rr(datetime(2024, 11, 2, 9, 12, 50, tzinfo=TZ))}
"""
    sam = f"""samparse v.20220921
(SAM) Parse SAM file for user & group mbrshp info

User Information
-------------------------
Username        : usuario_teste [1001]
Full Name       : Usuario de Teste
Account Created : {rr(datetime(2024, 11, 2, 9, 20, 44, tzinfo=TZ))}
Last Login Date : {rr(at(7, 58, 12))}
Pwd Reset Date  : {rr(datetime(2024, 11, 2, 9, 21, 3, tzinfo=TZ))}
Pwd Fail Date   : {rr(at(7, 57, 40))}
Login Count     : 214
"""
    ntuser = f"""userassist v.20170204
(NTUSER.DAT) Displays contents of UserAssist subkeys

{{CEBFF5CD-ACE2-4F4F-9178-9926F41749EA}}
{rr(at(8, 7, 2))}
  E:\\Relatorio_Final.docx (1)
{rr(at(8, 6, 40))}
  {{F38BF404-1D43-42F2-9305-67DE0B28FC23}}\\explorer.exe (14)
----------------------------------------
recentdocs v.20200427
(NTUSER.DAT) Gets contents of user's RecentDocs key

RecentDocs
Software\\Microsoft\\Windows\\CurrentVersion\\Explorer\\RecentDocs
LastWrite Time: {rr(at(8, 6, 41))}
  2 = Relatorio_Final.docx
  1 = planilha_rotas.xlsx
----------------------------------------
runmru v.20200525
(NTUSER.DAT) Gets contents of user's RunMRU key

RunMRU
Software\\Microsoft\\Windows\\CurrentVersion\\Explorer\\RunMRU
LastWrite Time {rr(at(8, 9, 15))}
  a   \\\\192.168.0.10\\compartilhado\\1
  b   cmd\\1
"""
    return {
        "windows/rip_SYSTEM.txt": system,
        "windows/rip_SOFTWARE.txt": software,
        "windows/rip_SAM.txt": sam,
        "windows/rip_NTUSER.txt": ntuser,
    }


# Veículo
def vehicle_log(rng: random.Random) -> str:
    def line(t: datetime, msg: str) -> tuple[datetime, str]:
        return t, f"{iso_offset(t)} {msg}"

    home = (-21.80030, -46.55710)
    events = [
        line(at(18, 38, 2, 120), "IVI SYS: Ignition ON"),
        line(at(18, 38, 5, 4), f'IVI BT: Local adapter {CAR_BT} ready name="Central Multimidia"'),
        line(at(18, 38, 40, 517), f'IVI BT: HFP connected device name="Galaxy de Teste" addr={PHONE_BT}'),
        line(at(18, 39, 2, 880), f'IVI BT: PBAP phonebook download complete 312 contacts from name="Galaxy de Teste" addr={PHONE_BT} success'),
        line(at(18, 40, 11, 2), f'IVI NAV: Route SET destino="Praca Central" lat={PLAZA[0]:.5f}, lon={PLAZA[1]:.5f} ETA 18:52'),
        line(at(18, 41, 30, 410), f"IVI MEDIA: USB mass storage inserted vendor=SanDisk usb serialNumber={USB_SERIAL}"),
        line(at(18, 45, 10, 221), f'IVI BT: HFP connected device name="iPhone de Teste" addr={IPHONE_BT}'),
        line(at(18, 46, 3, 700), f'IVI PHONE: Incoming call from {PHONE_NUMBER} via HFP device="Galaxy de Teste"'),
        line(at(18, 47, 40, 100), "IVI PHONE: Call ended duration=97s"),
        line(at(18, 52, 20, 330), f"IVI NAV: Arrived lat={PLAZA[0]:.5f}, lon={PLAZA[1]:.5f}"),
        line(at(18, 53, 5), "IVI SYS: Ignition OFF"),
        line(at(18, 53, 7, 512), f"IVI BT: HFP disconnected device addr={PHONE_BT}"),
        line(at(18, 53, 9, 100), f"IVI BT: HFP disconnected device addr={IPHONE_BT}"),
        line(at(19, 30, 0), 'TCU: Remote command "Door lock" received from app success'),
        line(at(19, 30, 1, 400), "TCU: Doors locked (remote)"),
    ]
    route = path_between(home, PLAZA, 24)
    for i, (lat, lon) in enumerate(route):
        t = at(18, 40, 30) + timedelta(seconds=30 * i)
        events.append(line(t, f"TCU GNSS: fix lat={lat:.5f}, lon={lon:.5f} speed={rng.randint(18, 58)}km/h sats={rng.randint(9, 16)}"))
    events.sort()
    return "\n".join(text for _, text in events) + "\n"


# Drone
def drone_log(rng: random.Random) -> str:
    home = (-21.78809, -46.56131)

    def line(t: datetime, msg: str) -> tuple[datetime, str]:
        return t, f"{iso_z(t)} FlightPilot: {msg}"

    events = [
        line(at(18, 55, 2, 100), 'app connected device name="Galaxy de Teste"'),
        line(at(18, 55, 5, 400), "RC connected"),
        line(at(18, 55, 20), f"GNSS ok sats=17 HOME point recorded lat={home[0]:.5f} lon={home[1]:.5f}"),
        line(at(18, 55, 31, 250), "Motors START"),
        line(at(18, 55, 40, 800), f"TAKEOFF lat={home[0]:.5f} lon={home[1]:.5f} alt=0.0m"),
        line(at(18, 57, 2), "Capture JPEG file=DJI_0001.JPG lat=-21.78650 lon=-46.56020 alt=62.4m"),
        line(at(18, 57, 2, 50), "EXIF file=DJI_0001.JPG DateTimeOriginal=2025:03:14 18:57:02 Make=SYNTH Model=UAV-X1"),
        line(at(18, 58, 10), "Recording START file=DJI_0002.MP4"),
        line(at(19, 1, 15, 300), "NFZ warning: approaching restricted area, altitude limited to 30 m"),
        line(at(19, 3, 44), "Recording STOP file=DJI_0002.MP4"),
        line(at(19, 4, 2), "RTH initiated (battery 28%)"),
        line(at(19, 6, 31, 700), "LANDING lat=-21.78810 lon=-46.56133"),
        line(at(19, 6, 40), "Motors STOP"),
        line(at(19, 20, 12), "upload DJI_0001.JPG to cloud.example.com success"),
    ]
    track = path_between(home, (-21.78420, -46.55880), 8) + path_between((-21.78420, -46.55880), home, 8)
    for i, (lat, lon) in enumerate(track):
        t = at(18, 56, 0) + timedelta(seconds=40 * i)
        events.append(line(t, f"telemetry lat={lat:.5f} lon={lon:.5f} alt={rng.uniform(25, 80):.1f}m speed={rng.uniform(2, 12):.1f}m/s"))
    events.sort()
    return "\n".join(text for _, text in events) + "\n"


# Relógio
def watch_log(rng: random.Random) -> str:
    def line(t: datetime, msg: str) -> tuple[datetime, str]:
        return t, f"ts={epoch_ms(t)} {msg}"

    park = (-21.80120, -46.55890)
    events = [
        line(at(6, 30, 4), "WearOS SleepTracker: Sleep end (wake) duration=7h12m"),
        line(at(7, 0, 0), "WearOS Workout Start type=Corrida"),
        line(at(7, 41, 10), "WearOS Workout End type=Corrida distance=6.2km"),
        line(at(7, 42, 0), "WearOS Steps=6410"),
        line(at(7, 45, 0), "WearOS SpO2 97%"),
        line(at(12, 15, 22), "Google Wallet NFC payment amount=23,50 terminal=SYNTH-POS-01 success"),
        line(at(18, 38, 50), f'WearableService: Bluetooth link loss with companion addr={PHONE_BT} name="Galaxy de Teste"'),
        line(at(21, 15, 1), f"WearableService: Bluetooth connected to companion addr={PHONE_BT} local={WATCH_BT}"),
        line(at(23, 10, 0), "WearOS SleepTracker: Sleep start"),
    ]
    loop = [(park[0] + 0.004 * math.sin(i / 6), park[1] + 0.005 * math.cos(i / 6)) for i in range(38)]
    for i, (lat, lon) in enumerate(loop):
        t = at(7, 1, 0) + timedelta(minutes=i)
        events.append(line(t, f"WearOS GNSS lat={lat:.5f} lon={lon:.5f}"))
    for t in every(at(7, 0, 30), at(7, 40), timedelta(minutes=2), rng):
        events.append(line(t, f"WearOS HeartRate {rng.randint(118, 164)} bpm"))
    for t in every(at(8, 0), at(23, 0), timedelta(minutes=30), rng, jitter_s=60):
        events.append(line(t, f"WearOS HeartRate {rng.randint(58, 92)} bpm"))
    events.sort()
    return "\n".join(text for _, text in events) + "\n"


# Roteador (parser genérico)
def router_log() -> str:
    lines = [
        (at(6, 0, 1), f"hostapd: wlan0: AP-ENABLED bssid={ROUTER_BSSID}"),
        (at(7, 3, 12), f"dnsmasq-dhcp[812]: DHCPACK(br0) 192.168.0.23 {PHONE_WIFI_RANDOM} Galaxy-de-Teste"),
        (at(18, 10, 3), f"hostapd: wlan0: STA {PHONE_WIFI_RANDOM} IEEE 802.11: disassociated"),
        (at(21, 12, 31), f"dnsmasq-dhcp[812]: DHCPACK(br0) 192.168.0.23 {PHONE_WIFI_RANDOM} Galaxy-de-Teste"),
    ]
    return "\n".join(f"{syslog(t)} roteador {msg}" for t, msg in lines) + "\n"


# arquivos binários (detecção)
def binary_files() -> dict[str, bytes]:
    sqlite = b"SQLite format 3\x00" + bytes(4080)
    hive = b"regf" + bytes(4092)
    return {
        "android/databases/msgstore.db": sqlite,
        "windows/hives/SYSTEM": hive,
        "windows/hives/SYSTEM.LOG1": hive[:2048],
    }


def generate(out: Path) -> list[Path]:
    rng = random.Random(SEED)
    texts: dict[str, str] = {
        "android/logcat_threadtime.txt": android_logcat(rng),
        "android/bugreport_dumpsys.txt": android_bugreport(),
        **iphone_files(),
        **windows_files(),
        "veiculo/central_multimidia.log": vehicle_log(rng),
        "drone/flightpilot_voo.log": drone_log(rng),
        "relogio/wearos_health.log": watch_log(rng),
        "roteador/syslog.txt": router_log(),
    }
    collected = at(22, 40).timestamp()
    written: list[Path] = []
    for rel, content in {**texts, **binary_files()}.items():
        path = out / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8", newline="\n")
        os.utime(path, (collected, collected))
        written.append(path)
    return written


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parents[1] / "sample_data")
    args = parser.parse_args()
    files = generate(args.out)
    print(f"{len(files)} arquivos sintéticos em {args.out}")


if __name__ == "__main__":
    main()
