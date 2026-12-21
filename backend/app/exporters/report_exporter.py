"""Relatório-resumo do caso (JSON e HTML autocontido, imprimível)."""

from __future__ import annotations

import json
import sqlite3
from html import escape
from typing import Any

from .. import TOOL_NAME, __version__
from .. import database as dbm
from ..core.hashing import utc_now_iso
from ..core.timestamps import format_local
from ..presenters import case_links, time_fields

METHOD_NOTES = (
    "Horários armazenados em UTC. Registros sem fuso no log são interpretados no fuso de origem do dispositivo "
    "(manual > detectado no próprio material > padrão do caso) e podem ser recalculados se esse fuso for alterado.",
    "Registros sem ano (syslog/logcat) recebem o ano predominante do arquivo/dispositivo; cada fonte informa a base usada.",
    "A tradução é feita por regras e descreve apenas o que está explícito na linha; códigos sem documentação oficial "
    "são exibidos literalmente. Linhas sem regra recebem 'Evento técnico sem tradução específica'.",
    "Elos: FORTE (identificador de hardware único, ou identificador de conta com co-ocorrência temporal), "
    "MODERADO e FRACO conforme o peso do identificador e a proximidade temporal entre dispositivos.",
)


def collect(conn: sqlite3.Connection, case_id: int, tz: str, window_min: float = 5) -> dict[str, Any]:
    summary = dbm.summary(conn, case_id)
    case = summary.pop("case")
    devices = dbm.list_devices(conn, case_id)
    return {
        "ferramenta": {"nome": TOOL_NAME, "versao": __version__},
        "gerado_em_utc": utc_now_iso(),
        "fuso_exibicao": tz,
        "caso": case,
        "resumo": {
            **{k: v for k, v in summary.items() if k not in ("first_ms", "last_ms", "ingests")},
            "primeiro_evento": time_fields(summary["first_ms"], tz),
            "ultimo_evento": time_fields(summary["last_ms"], tz),
        },
        "ingestoes": summary["ingests"],
        "dispositivos": devices,
        "inventario": dbm.list_sources(conn, case_id),
        "metadados": dbm.list_facts(conn, case_id),
        "alertas": dbm.list_alerts(conn, case_id),
        "vinculos": case_links(conn, case_id, window_min, tz),
        "favoritos": [{**b, "ts_local": format_local(b["ts_utc"], tz)} for b in dbm.list_bookmarks(conn, case_id)],
        "notas_metodologicas": list(METHOD_NOTES),
    }


def to_json(report: dict[str, Any]) -> bytes:
    return json.dumps(report, ensure_ascii=False, indent=2, default=str).encode("utf-8")


def _table(headers: list[str], body: list[list[Any]], cls: str = "") -> str:
    if not body:
        return '<p class="muted">Nenhum registro.</p>'
    head = "".join(f"<th>{escape(h)}</th>" for h in headers)
    rows = "".join("<tr>" + "".join(f"<td>{escape(str(c if c is not None else '—'))}</td>" for c in r) + "</tr>" for r in body)
    return f'<table class="{cls}"><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table>'


CSS = """
:root{--bg:#0A0A0B;--card:#121215;--line:#2D2D34;--ink:#F4F4F5;--mut:#A1A1AA;--gold:#F2C900}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 system-ui,Segoe UI,Roboto,sans-serif}
header{border-top:5px solid var(--gold);background:var(--card);padding:24px 32px;border-bottom:1px solid var(--line)}
h1{margin:0;font-size:26px}h2{font-size:17px;border-left:4px solid var(--gold);padding-left:10px;margin:28px 0 10px}
main{padding:8px 32px 40px;max-width:1400px}.muted{color:var(--mut)}.tag{display:inline-block;background:var(--gold);color:#0A0A0B;
font-weight:700;font-size:11px;letter-spacing:.08em;padding:2px 8px;text-transform:uppercase}
table{width:100%;border-collapse:collapse;font-size:12.5px;margin:6px 0}th,td{border-bottom:1px solid var(--line);padding:5px 6px;
text-align:left;vertical-align:top;overflow-wrap:anywhere}th{color:var(--mut);font-weight:600}td.mono,.mono td{font-family:Consolas,monospace}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:1px;background:var(--line);border:1px solid var(--line)}
.grid div{background:var(--card);padding:10px 12px}.grid b{display:block;font-size:22px}
@media print{body{background:#fff;color:#000}header,.grid div{background:#fff}th{color:#333}}
"""


def to_html(report: dict[str, Any]) -> str:
    case = report["caso"]
    r = report["resumo"]
    names = {d["id"]: d["name"] for d in report["dispositivos"]}
    stats = [
        ("Eventos", r["events"]),
        ("Uso do usuário", r["user"]),
        ("Sistema", r["system"]),
        ("Dispositivos", r["devices"]),
        ("Arquivos", r["sources"]),
        ("Ignorados", r["sources_skipped"]),
        ("Ano inferido", r["year_inferred"]),
        ("Sem tradução", r["untranslated"]),
    ]
    links = report["vinculos"]
    parts = [
        f"<!DOCTYPE html><html lang='pt-BR'><head><meta charset='utf-8'><title>Relatório: {escape(case['name'])}</title>",
        f"<style>{CSS}</style></head><body><header><span class='tag'>Relatório do caso</span>",
        f"<h1>{escape(case['name'])}</h1><p class='muted'>{escape(case['description'] or '')}</p>",
        f"<p class='muted'>Gerado em {escape(report['gerado_em_utc'])} por {escape(report['ferramenta']['nome'])} "
        f"{escape(report['ferramenta']['versao'])} · horários em {escape(report['fuso_exibicao'])} · "
        f"período {escape(str(r['primeiro_evento']['local']))} → {escape(str(r['ultimo_evento']['local']))}</p></header><main>",
        "<div class='grid'>" + "".join(f"<div><b>{v}</b><span class='muted'>{escape(k)}</span></div>" for k, v in stats) + "</div>",
        "<h2>Ingestões e manifestos de custódia</h2>",
        _table(
            ["#", "Início (UTC)", "Fim (UTC)", "Arquivos", "Eventos", "Ignorados", "SHA-256 do manifesto"],
            [[i["id"], i["started_at"], i["finished_at"], i["files"], i["events"], i["skipped"], i["manifest_sha256"]] for i in report["ingestoes"]],
            "mono",
        ),
        "<h2>Dispositivos</h2>",
        _table(
            ["Dispositivo", "Tipo", "Fuso detectado", "Fuso manual"], [[d["name"], d["kind"], d["detected_tz"], d["source_tz"]] for d in report["dispositivos"]]
        ),
        "<h2>Inventário de arquivos</h2>",
        _table(
            ["Dispositivo", "Arquivo", "SHA-256", "Bytes", "Parser", "Codificação", "Situação", "Eventos", "Base do ano"],
            [
                [s["device"], s["path"], s["sha256"], s["size"], s["parser"], s["encoding"], s["status"], s["events"], s["year_basis"]]
                for s in report["inventario"]
            ],
        ),
        "<h2>Alertas</h2>",
        _table(["Nível", "Código", "Mensagem", "Arquivo"], [[a["level"], a["code"], a["message"], a["path"]] for a in report["alertas"]]),
        f"<h2>Vínculos entre dispositivos (janela ±{links['window_min']:g} min)</h2>",
        _table(
            ["Par", "Elo mais forte", "Qtde", "Tipos"],
            [[f"{names.get(m['a'])} × {names.get(m['b'])}", m["strength"], m["count"], ", ".join(m["kinds"])] for m in links["matrix"]],
        ),
        _table(
            ["Força", "Tipo", "Valor", "Dispositivos", "Ocorrências", "Justificativa"],
            [[lk["strength"], lk["kind"], lk["value"], ", ".join(d["name"] for d in lk["devices"]), lk["hits"], lk["justification"]] for lk in links["links"]],
        ),
        "<h2>Metadados extraídos</h2>",
        _table(["Dispositivo", "Item", "Valor", "Origem"], [[f["device"], f["key"], f["value"], f["source_path"]] for f in report["metadados"]]),
        "<h2>Favoritos e anotações</h2>",
        _table(
            ["Data/hora", "Dispositivo", "Rótulo", "Tradução", "Anotação"],
            [[b["ts_local"], b["device"], b["label"], b["translation"], b["note"]] for b in report["favoritos"]],
        ),
        "<h2>Notas metodológicas</h2><ul>" + "".join(f"<li>{escape(n)}</li>" for n in report["notas_metodologicas"]) + "</ul>",
        "</main></body></html>",
    ]
    return "".join(parts)
