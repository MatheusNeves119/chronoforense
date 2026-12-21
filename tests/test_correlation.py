from __future__ import annotations

from app.core import entities as ent
from app.core.correlation import Hit, Strength, assess, correlate, device_matrix, links_from_rows, min_cross_device_gap
from app.core.entities import extract_coordinate, extract_entities, is_randomized_mac, luhn_ok

MIN = 60_000


def kinds(text: str) -> dict[str, str]:
    return {e.kind: e.value for e in extract_entities(text)}


def test_entity_extraction() -> None:
    found = kinds("IMEI=350000110000011 UDID: 00008110-000A1B2C3D4E5F6A addr=3c-8d-20-4a-11-7e conta usuario.teste@Example.com")
    assert found[ent.IMEI] == "350000110000011"
    assert found[ent.UDID] == "00008110-000A1B2C3D4E5F6A"
    assert found[ent.MAC] == "3C:8D:20:4A:11:7E"
    assert found[ent.EMAIL] == "usuario.teste@example.com"


def test_imei_requires_luhn() -> None:
    assert luhn_ok("350000110000011")
    assert ent.IMEI not in kinds("IMEI=350000110000012")


def test_usb_serial_variants() -> None:
    assert kinds("S/N: 4C530001230315117053&0 [2025]")[ent.USB_SERIAL] == "4C530001230315117053"
    assert kinds(r"_??_USBSTOR#Disk&Ven_X&Prod_Y#4C530001230315117053&0#{53f5}")[ent.USB_SERIAL] == "4C530001230315117053"
    assert kinds("USB mass storage inserted usb serialNumber=4C530001230315117053")[ent.USB_SERIAL] == "4C530001230315117053"


def test_phone_coordinate_and_names() -> None:
    found = kinds('Incoming call from +55 11 90000-0001 device name="Galaxy de Teste" lat=-21.78812, lon=-46.56134')
    assert found[ent.PHONE] == "+5511900000001"
    assert found[ent.COORD] == "-21.7881,-46.5613"
    assert found[ent.NAME] == "Galaxy de Teste"
    assert extract_coordinate("lat=0.000 lon=0.000") is None


def test_null_macs_and_private_names_are_ignored() -> None:
    found = kinds('addr=00:00:00:00:00:00 name="<private>"')
    assert ent.MAC not in found and ent.NAME not in found


def test_randomized_mac_bit() -> None:
    assert is_randomized_mac("DA:A1:19:5E:22:01")
    assert not is_randomized_mac("3C:8D:20:4A:11:7E")


def test_strength_scale() -> None:
    imei = assess(ent.IMEI, "x", [Hit(1, None), Hit(2, None)], 5)
    assert imei.strength is Strength.FORTE and imei.score == 3

    email_close = assess(ent.EMAIL, "a@example.com", [Hit(1, 0), Hit(2, 2 * MIN)], 5)
    assert email_close.strength is Strength.FORTE and email_close.score == 3
    email_far = assess(ent.EMAIL, "a@example.com", [Hit(1, 0), Hit(2, 60 * MIN)], 5)
    assert email_far.strength is Strength.MODERADO

    coord = assess(ent.COORD, "-21.7881,-46.5613", [Hit(1, 0), Hit(2, 3 * MIN)], 5)
    assert coord.strength is Strength.MODERADO
    name = assess(ent.NAME, "Galaxy", [Hit(1, 0), Hit(2, 30 * MIN)], 5)
    assert name.strength is Strength.FRACO

    random_mac = assess(ent.MAC, "DA:A1:19:5E:22:01", [Hit(1, 0), Hit(2, 1000)], 5)
    assert random_mac.score == 2 and random_mac.strength is Strength.MODERADO
    assert "LAA" in random_mac.justification

    public_ip = assess(ent.IP, "8.8.8.8", [Hit(1, None), Hit(2, None)], 5)
    assert public_ip.strength is Strength.MODERADO

    assert assess(ent.MAC, "3C:8D:20:4A:11:7E", [Hit(1, 0), Hit(1, 10)], 5) is None


def test_justification_mentions_window_and_devices() -> None:
    link = assess(ent.MAC, "3C:8D:20:4A:11:7E", [Hit(1, 0), Hit(2, 10_000), Hit(3, 20_000)], 5)
    assert "co-ocorrência temporal" in link.justification
    assert "3 dispositivos" in link.justification
    meta_only = assess(ent.UDID, "u", [Hit(1, None), Hit(2, None)], 5)
    assert "sem carimbo de tempo" in meta_only.justification


def test_min_gap_only_between_different_devices() -> None:
    hits = [Hit(1, 0), Hit(1, 1_000), Hit(2, 50_000), Hit(2, 51_000), Hit(1, 120_000)]
    assert min_cross_device_gap(hits) == 49_000
    assert min_cross_device_gap([Hit(1, 0), Hit(2, None)]) is None


def test_ordering_and_matrix() -> None:
    links = correlate(
        {
            (ent.NAME, "Galaxy"): [Hit(1, 0), Hit(3, 90 * MIN)],
            (ent.MAC, "3C:8D:20:4A:11:7E"): [Hit(1, 0), Hit(2, MIN)],
            (ent.PHONE, "+5511900000001"): [Hit(1, 0), Hit(2, 0), Hit(3, None)],
        }
    )
    assert [link.strength for link in links] == [Strength.FORTE, Strength.FORTE, Strength.FRACO]
    assert links[0].kind == ent.PHONE, "com a mesma força, mais dispositivos vem antes"
    matrix = device_matrix(links)
    assert matrix[(1, 2)].strength is Strength.FORTE and matrix[(1, 2)].count == 2
    assert matrix[(1, 3)].kinds == {ent.NAME, ent.PHONE}


def test_links_from_rows_keeps_entity_ids() -> None:
    rows = [
        {"entity_id": 7, "kind": ent.MAC, "value": "3C:8D:20:4A:11:7E", "device_id": 1, "ts_utc": 0},
        {"entity_id": 7, "kind": ent.MAC, "value": "3C:8D:20:4A:11:7E", "device_id": 2, "ts_utc": 30_000},
        {"entity_id": 8, "kind": ent.EMAIL, "value": "a@example.com", "device_id": 1, "ts_utc": 0},
    ]
    (link,) = links_from_rows(rows, 5)
    assert link.entity_id == 7 and link.hits == 2 and link.min_gap_ms == 30_000
