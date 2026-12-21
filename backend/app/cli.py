"""Linha de comando: ``python -m app.cli <comando>`` (ou ``chronoforense <comando>`` se instalado)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import TOOL_NAME, __version__
from . import database as dbm
from .config import DEFAULT_TZ, ROOT_DIR, Settings, get_settings
from .core import pipeline
from .core.ingestion import InputItem
from .core.timestamps import is_valid_tz
from .exporters import csv_exporter, kml_exporter, report_exporter
from .models import EventFilter
from .presenters import case_links


def _tz(value: str) -> str:
    if not is_valid_tz(value):
        raise argparse.ArgumentTypeError(f"fuso IANA inválido: {value}")
    return value


def _case_id(db: dbm.Database, name: str, create: bool = False, source_tz: str = DEFAULT_TZ) -> int:
    with db.connect() as conn:
        case = dbm.find_case(conn, name)
        if case:
            return int(case["id"])
        if not create:
            raise SystemExit(f"Caso '{name}' não encontrado. Casos existentes: {', '.join(c['name'] for c in dbm.list_cases(conn)) or 'nenhum'}")
        return int(dbm.create_case(conn, name, "", source_tz)["id"])


def _progress(p: float, msg: str) -> None:
    sys.stderr.write(f"\r[{p * 100:5.1f}%] {msg[:90]:<90}")
    sys.stderr.flush()


def cmd_ingest(args: argparse.Namespace, settings: Settings, db: dbm.Database) -> int:
    case_id = _case_id(db, args.case, create=True, source_tz=args.source_tz)
    items = [InputItem(Path(p).resolve(), Path(p).name) for p in args.paths]
    summary = pipeline.ingest(db, settings, case_id, items, None if args.quiet else _progress)
    if not args.quiet:
        sys.stderr.write("\n")
    print(json.dumps(summary.as_dict(), ensure_ascii=False, indent=2))
    return 0


def cmd_correlate(args: argparse.Namespace, settings: Settings, db: dbm.Database) -> int:
    case_id = _case_id(db, args.case)
    with db.connect() as conn:
        data = case_links(conn, case_id, args.window, args.tz)
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    names = {d["id"]: d["name"] for d in data["devices"]}
    print(f"Vínculos (janela ±{args.window:g} min)")
    for m in data["matrix"]:
        print(f"  {names[m['a']]} × {names[m['b']]}: {m['strength']} ({m['count']} elo(s): {', '.join(m['kinds'])})")
    print()
    for link in data["links"]:
        devs = ", ".join(d["name"] for d in link["devices"])
        print(f"[{link['strength']:<8}] {link['kind']}: {link['value']}  ({devs})\n           {link['justification']}")
    return 0


def cmd_export_csv(args: argparse.Namespace, settings: Settings, db: dbm.Database) -> int:
    case_id = _case_id(db, args.case)
    with db.connect() as conn:
        rows, sha = csv_exporter.export_csv(Path(args.output), dbm.iter_events(conn, case_id, EventFilter()), args.tz)
    print(f"{rows} linhas → {args.output}\nSHA-256: {sha}")
    return 0


def cmd_export_kml(args: argparse.Namespace, settings: Settings, db: dbm.Database) -> int:
    case_id = _case_id(db, args.case)
    with db.connect() as conn:
        case = dbm.get_case(conn, case_id)
        points = dbm.geo_points(conn, case_id, EventFilter(), limit=1_000_000)
    if not points:
        print("Nenhum evento com coordenadas.")
        return 1
    n, sha = kml_exporter.export_kml(Path(args.output), points, case["name"], args.tz)
    print(f"{n} posições → {args.output}\nSHA-256: {sha}")
    return 0


def cmd_report(args: argparse.Namespace, settings: Settings, db: dbm.Database) -> int:
    case_id = _case_id(db, args.case)
    with db.connect() as conn:
        report = report_exporter.collect(conn, case_id, args.tz, args.window)
    out = Path(args.output)
    data = report_exporter.to_json(report) if out.suffix.lower() == ".json" else report_exporter.to_html(report).encode("utf-8")
    out.write_bytes(data)
    print(f"Relatório → {out}")
    return 0


def cmd_cases(args: argparse.Namespace, settings: Settings, db: dbm.Database) -> int:
    with db.connect() as conn:
        for c in dbm.list_cases(conn):
            print(f"{c['id']:>4}  {c['name']:<40} {c['events']:>9} eventos  {c['devices']:>3} dispositivos  fuso {c['source_tz']}")
    return 0


def cmd_sample(args: argparse.Namespace, settings: Settings, db: dbm.Database) -> int:
    sys.path.insert(0, str(ROOT_DIR / "scripts"))
    from generate_sample_data import generate  # type: ignore[import-not-found]

    out = Path(args.output).resolve()
    files = generate(out)
    print(f"{len(files)} arquivos sintéticos gerados em {out}")
    if args.ingest:
        case_id = _case_id(db, args.case, create=True)
        summary = pipeline.ingest(db, settings, case_id, [InputItem(out, out.name)], _progress)
        sys.stderr.write("\n")
        print(f"Ingeridos {summary.events} eventos no caso '{args.case}'.")
    return 0


def cmd_serve(args: argparse.Namespace, settings: Settings, db: dbm.Database) -> int:
    from .main import run

    run(args.host, args.port, args.open)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="chronoforense", description=f"{TOOL_NAME}: linha do tempo forense de múltiplos dispositivos")
    p.add_argument("--version", action="version", version=f"{TOOL_NAME} {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("ingest", help="ingere arquivos, pastas ou .zip num caso (cria o caso se necessário)")
    s.add_argument("--case", required=True)
    s.add_argument("--source-tz", type=_tz, default=DEFAULT_TZ, help="fuso para logs sem fuso (padrão do caso)")
    s.add_argument("--quiet", action="store_true")
    s.add_argument("paths", nargs="+")
    s.set_defaults(func=cmd_ingest)

    s = sub.add_parser("correlate", help="lista elos entre dispositivos com a escala FORTE/MODERADO/FRACO")
    s.add_argument("--case", required=True)
    s.add_argument("--window", type=float, default=5, help="janela de co-ocorrência em minutos")
    s.add_argument("--tz", type=_tz, default=DEFAULT_TZ)
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_correlate)

    for name, func, default, helptext in (
        ("export-csv", cmd_export_csv, "linha_do_tempo.csv", "exporta a linha do tempo em CSV auditável"),
        ("export-kml", cmd_export_kml, "posicoes.kml", "exporta posições GNSS em KML 2.2"),
        ("report", cmd_report, "relatorio.html", "gera relatório-resumo do caso (.html ou .json)"),
    ):
        s = sub.add_parser(name, help=helptext)
        s.add_argument("--case", required=True)
        s.add_argument("-o", "--output", default=default)
        s.add_argument("--tz", type=_tz, default=DEFAULT_TZ)
        s.add_argument("--window", type=float, default=5)
        s.set_defaults(func=func)

    s = sub.add_parser("cases", help="lista os casos")
    s.set_defaults(func=cmd_cases)

    s = sub.add_parser("sample", help="gera dados sintéticos anônimos (e opcionalmente os ingere)")
    s.add_argument("-o", "--output", default=str(ROOT_DIR / "sample_data"))
    s.add_argument("--ingest", action="store_true")
    s.add_argument("--case", default="Caso de demonstração (sintético)")
    s.set_defaults(func=cmd_sample)

    s = sub.add_parser("serve", help="inicia a interface web local")
    s.add_argument("--host", default=None)
    s.add_argument("--port", type=int, default=None)
    s.add_argument("--open", action="store_true", help="abre o navegador")
    s.set_defaults(func=cmd_serve)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = get_settings()
    settings.ensure_dirs()
    db = dbm.Database(settings.db_path)
    return int(args.func(args, settings, db))


if __name__ == "__main__":
    raise SystemExit(main())
