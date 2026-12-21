from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime

import pytest

from app.core.timestamps import (
    ElapsedAnchor,
    filetime_to_ms,
    format_local,
    infer_year,
    mac_absolute_to_ms,
    offset_label,
    parse_android_duration,
    parse_hms_duration,
    parse_timestamp,
    parse_user_datetime,
    resolve_partial,
    wall_to_utc_ms,
)
from app.models import TimeSource


def ms(*args: int) -> int:
    return int(datetime(*args, tzinfo=UTC).timestamp() * 1000)


def test_filetime_epoch_1601() -> None:
    assert filetime_to_ms(132_223_104_000_000_000) == ms(2020, 1, 1)


def test_mac_absolute_epoch_2001() -> None:
    assert mac_absolute_to_ms(0) == ms(2001, 1, 1)
    assert mac_absolute_to_ms(763_672_800) == ms(2025, 3, 14, 19, 20)


def test_iso_with_offset_is_absolute() -> None:
    t = parse_timestamp("2025-03-14T18:38:02.120-03:00 IVI SYS: Ignition ON")
    assert t is not None and t.source is TimeSource.EXPLICIT
    assert t.utc_ms == ms(2025, 3, 14, 21, 38, 2) + 120


def test_iso_zulu_and_compact_offset() -> None:
    assert parse_timestamp("2025-03-14T21:55:02Z x").utc_ms == ms(2025, 3, 14, 21, 55, 2)
    assert parse_timestamp('"timestamp":"2025-03-14 18:22:33.00 -0300"').utc_ms == ms(2025, 3, 14, 21, 22, 33)


def test_naive_iso_keeps_wall_time() -> None:
    t = parse_timestamp("2025-03-14 18:09:55 algo")
    assert t.source is TimeSource.NAIVE and t.utc_ms is None
    assert t.wall_ms == ms(2025, 3, 14, 18, 9, 55)


@pytest.mark.parametrize(
    ("line", "partial"),
    [
        ("Mar 14 18:20:01 iPhone SpringBoard[58] <Notice>: x", (3, 14, 18, 20, 1, 0)),
        ("03-14 18:02:10.004  1532  1580 I PowerManagerService: x", (3, 14, 18, 2, 10, 4)),
    ],
)
def test_yearless_formats_need_year(line: str, partial: tuple[int, ...]) -> None:
    t = parse_timestamp(line)
    assert t.needs_year and t.partial == partial


def test_epoch_requires_label() -> None:
    assert parse_timestamp("ts=1741989300123 WearOS HeartRate 70 bpm").source is TimeSource.UNIX
    assert parse_timestamp("contador 1741989300123 sem rótulo") is None
    t = parse_timestamp("lastUnlock CFAbsoluteTime=763672800.5")
    assert t.source is TimeSource.MAC_ABSOLUTE and t.utc_ms == ms(2025, 3, 14, 19, 20) + 500
    t = parse_timestamp("LastWrite FILETIME: 0x01D5C03669050000")
    assert t.source is TimeSource.FILETIME and t.utc_ms == ms(2020, 1, 1)


def test_exif_without_offset_is_naive() -> None:
    t = parse_timestamp("EXIF DateTimeOriginal=2025:03:14 18:57:02")
    assert t.source is TimeSource.NAIVE and t.wall_ms == ms(2025, 3, 14, 18, 57, 2)


def test_leftmost_timestamp_wins() -> None:
    t = parse_timestamp("2025-03-14T10:00:00Z processado; origWhen=2024-01-01 00:00:00")
    assert t.utc_ms == ms(2025, 3, 14, 10)


def test_invalid_dates_are_rejected() -> None:
    assert parse_timestamp("2025-02-30 10:00:00 data impossível") is None
    assert parse_timestamp("1850-01-01 10:00:00 fora da faixa") is None


def test_sao_paulo_historical_daylight_saving() -> None:
    # Horário de verão vigorou até fev/2019: UTC−02 em jan/2017, UTC−03 em jan/2020.
    assert wall_to_utc_ms(ms(2017, 1, 15, 10), "America/Sao_Paulo") == ms(2017, 1, 15, 12)
    assert wall_to_utc_ms(ms(2020, 1, 15, 10), "America/Sao_Paulo") == ms(2020, 1, 15, 13)
    assert offset_label(ms(2017, 1, 15, 12), "America/Sao_Paulo") == "UTC−02:00"


def test_format_local_in_display_zone() -> None:
    assert format_local(ms(2025, 3, 14, 21, 38, 2) + 120, "America/Sao_Paulo") == "2025-03-14 18:38:02.120"


def test_user_datetime_uses_display_zone() -> None:
    assert parse_user_datetime("2025-03-14T18:00", "America/Sao_Paulo") == ms(2025, 3, 14, 21)
    assert parse_user_datetime("2025-03-14T18:00:00Z", "America/Sao_Paulo") == ms(2025, 3, 14, 18)
    with pytest.raises(ValueError):
        parse_user_datetime("ontem", "UTC")


def test_resolve_partial_rejects_feb_29_on_common_year() -> None:
    assert resolve_partial((2, 29, 10, 0, 0, 0), 2025) is None
    assert resolve_partial((2, 29, 10, 0, 0, 0), 2024) == ms(2024, 2, 29, 10)


def test_infer_year_priority() -> None:
    many = Counter({2024: 25})
    assert infer_year(many, Counter({2023: 3}), 2022, 2021, 2026).year == 2024
    few = Counter({2024: 3})
    guess = infer_year(few, Counter({2023: 9}), 2022, 2021, 2026)
    assert guess.year == 2023 and "dispositivo" in guess.basis
    assert infer_year(Counter(), Counter(), 2022, 2021, 2026).year == 2022
    assert infer_year(Counter(), Counter(), None, 2021, 2026).year == 2021
    assert infer_year(Counter(), Counter(), None, None, 2026).basis.startswith("ano corrente")


def test_android_durations() -> None:
    assert parse_android_duration("+1h2m3s456ms") == 3_723_456
    assert parse_android_duration("-5m") == -300_000
    assert parse_android_duration("+1d") == 86_400_000
    assert parse_hms_duration("03:12:40.512") == ((3 * 60 + 12) * 60 + 40) * 1000 + 512
    assert parse_hms_duration("2 days, 01:00:00") == (49 * 3600) * 1000


def test_now_rtc_anchor_real_dumpsys_format() -> None:
    text = "  nowRTC=1742002200000=2025-03-14 22:30:00.000 nowELAPSED=55668123\n"
    anchor = ElapsedAnchor.find(text)
    assert anchor is not None
    assert anchor.rtc_ms == 1_742_002_200_000
    assert anchor.boot_ms == 1_742_002_200_000 - 55_668_123
    assert anchor.from_relative(parse_android_duration("+1h")) == 1_742_002_200_000 + 3_600_000
    assert ElapsedAnchor.find("nowRTC=1742002200000 nowELAPSED=+15h27m48s123ms").elapsed_ms == 55_668_123
