"""KML 2.2 (OGC 07-147r2): um Placemark por posição e um LineString de trajeto por dispositivo."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Iterable
from itertools import groupby
from pathlib import Path
from typing import Any

from .. import TOOL_NAME, __version__
from ..core.hashing import sha256_file
from ..core.timestamps import format_local, iso_utc

KML_NS = "http://www.opengis.net/kml/2.2"
ET.register_namespace("", KML_NS)

# KML usa cores em aabbggrr.
GOLD = "ff00c9f2"
SILVER = "ffd4d4d8"


def _q(tag: str) -> str:
    return f"{{{KML_NS}}}{tag}"


def _sub(parent: ET.Element, tag: str, text: str | None = None, **attrs: str) -> ET.Element:
    el = ET.SubElement(parent, _q(tag), attrs)
    if text is not None:
        el.text = text
    return el


def _style(doc: ET.Element, sid: str, color: str) -> None:
    style = _sub(doc, "Style", id=sid)
    icon = _sub(style, "IconStyle")
    _sub(icon, "color", color)
    _sub(icon, "scale", "0.9")
    line = _sub(style, "LineStyle")
    _sub(line, "color", color)
    _sub(line, "width", "3")


def build_kml(points: Iterable[dict[str, Any]], case_name: str, tz: str) -> bytes:
    root = ET.Element(_q("kml"))
    doc = _sub(root, "Document")
    _sub(doc, "name", f"{case_name}: posições GNSS")
    _sub(doc, "description", f"Gerado por {TOOL_NAME} {__version__}. Horários no fuso {tz}; <when> em UTC.")
    _style(doc, "ponto", GOLD)
    _style(doc, "trajeto", SILVER)

    ordered = sorted(points, key=lambda p: (p["device"], p["ts_utc"], p["id"]))
    for device, group in groupby(ordered, key=lambda p: p["device"]):
        pts = list(group)
        folder = _sub(doc, "Folder")
        _sub(folder, "name", device)
        for p in pts:
            pm = _sub(folder, "Placemark", id=f"evento-{p['id']}")
            _sub(pm, "name", format_local(p["ts_utc"], tz, millis=False))
            _sub(pm, "description", f"{p['translation']}\nDispositivo: {device}\nUTC: {iso_utc(p['ts_utc'])}\nEvento #{p['id']}")
            stamp = _sub(pm, "TimeStamp")
            _sub(stamp, "when", iso_utc(p["ts_utc"]))
            _sub(pm, "styleUrl", "#ponto")
            point = _sub(pm, "Point")
            _sub(point, "coordinates", f"{p['lon']:.6f},{p['lat']:.6f},0")
        if len(pts) >= 2:
            pm = _sub(folder, "Placemark", id=f"trajeto-{pts[0]['device_id']}")
            _sub(pm, "name", f"Trajeto de {device}")
            span = _sub(pm, "TimeSpan")
            _sub(span, "begin", iso_utc(pts[0]["ts_utc"]))
            _sub(span, "end", iso_utc(pts[-1]["ts_utc"]))
            _sub(pm, "styleUrl", "#trajeto")
            line = _sub(pm, "LineString")
            _sub(line, "tessellate", "1")
            _sub(line, "coordinates", " ".join(f"{p['lon']:.6f},{p['lat']:.6f},0" for p in pts))

    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def export_kml(path: Path, points: Iterable[dict[str, Any]], case_name: str, tz: str) -> tuple[int, str]:
    pts = list(points)
    path.write_bytes(build_kml(pts, case_name, tz))
    return len(pts), sha256_file(path)
