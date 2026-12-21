import { api } from "../api.js";
import { esc, fmtBytes, fmtInt, h } from "../formatters.js";

const $ = (sel) => document.querySelector(sel);
const KIND_LABEL = {
  android: "Android", ios: "iOS", windows: "Windows", veiculo: "Veículo", drone: "Drone",
  smartwatch: "Relógio", desconhecido: "",
};

export function initCaseTree(store) {
  const root = $("#case-tree");
  const expanded = new Set();

  function node({ label, num, depth = 0, active = false, dim = false, title, kind, twisty, dot, onclick, extra }) {
    const el = h("div", { class: `tree-node${active ? " on" : ""}${dim ? " dim" : ""}`, role: "treeitem", title, tabindex: -1 },
      h("span", { class: "twisty" }, twisty ?? ""),
      dot ? h("span", { class: `dot ${dot}` }) : null,
      h("span", { class: "label" }, label),
      kind ? h("span", { class: "kind" }, kind) : null,
      num != null ? h("span", { class: "num" }, fmtInt(num)) : null,
      extra ?? null,
    );
    el.style.setProperty("--depth", depth);
    el.addEventListener("click", onclick);
    return el;
  }

  const group = (title, ...children) => h("div", { class: "tree-group", role: "group" }, h("div", { class: "tree-title" }, title), ...children);

  function toggleIn(list, id, multi) {
    if (multi) return list.includes(id) ? list.filter((x) => x !== id) : [...list, id];
    return list.length === 1 && list[0] === id ? [] : [id];
  }

  function render() {
    const t = store.tree;
    const f = store.filter;
    if (!t) {
      root.replaceChildren(h("p", { class: "empty-hint" }, "Nenhum caso aberto."));
      return;
    }
    const devices = t.devices.map((d) => {
      const open = expanded.has(d.id);
      const tzBtn = h("button", {
        type: "button", class: "icon-btn tz-btn", title: "Fuso de origem do dispositivo",
        onclick: (e) => { e.stopPropagation(); store.openDeviceTz(d); },
      }, "fuso");
      const head = node({
        label: d.name,
        kind: KIND_LABEL[d.kind] ?? d.kind,
        num: d.events,
        twisty: d.sources.length ? (open ? "▾" : "▸") : "",
        active: f.devices.includes(d.id),
        title: `${d.name}\nFuso: ${d.source_tz ? `${d.source_tz} (manual)` : d.detected_tz ? `${d.detected_tz} (detectado)` : "padrão do caso"}\nCtrl+clique para selecionar vários`,
        extra: tzBtn,
        onclick: (e) => {
          if (e.target.classList.contains("twisty")) {
            open ? expanded.delete(d.id) : expanded.add(d.id);
            render();
            return;
          }
          store.setFilter({ devices: toggleIn(f.devices, d.id, e.ctrlKey || e.metaKey), sources: [] });
        },
      });
      const kids = h("div", { class: "tree-children", hidden: !open },
        ...d.sources.map((s) => node({
          label: s.path.split("/").slice(1).join("/") || s.path,
          num: s.events,
          depth: 1,
          dim: s.status !== "ok",
          active: f.sources.includes(s.id),
          title: `${s.path}\nParser: ${s.parser ?? "—"} · ${s.status}${s.note ? `\n${s.note}` : ""}`,
          onclick: (e) => store.setFilter({ sources: toggleIn(f.sources, s.id, e.ctrlKey || e.metaKey) }),
        })),
      );
      return [head, kids];
    });

    const alerts = t.alerts;
    const nAlerts = (alerts.critico ?? 0) + (alerts.aviso ?? 0) + (alerts.info ?? 0);
    root.replaceChildren(
      group("Visão",
        node({ label: "Todos os eventos", num: t.kinds.total, active: !store.hasFilter(), onclick: () => store.resetFilter() }),
        node({ label: "Ações do usuário", num: t.kinds.user, dot: "acc", active: f.kind === "user", onclick: () => store.setFilter({ kind: f.kind === "user" ? "all" : "user" }) }),
        node({ label: "Favoritos", num: t.bookmarks, active: f.bookmarked, onclick: () => store.setFilter({ bookmarked: !f.bookmarked }) }),
        node({
          label: "Alertas de ingestão", num: nAlerts,
          dot: alerts.critico ? "critico" : alerts.aviso ? "aviso" : null,
          onclick: () => openAlerts(store),
        }),
      ),
      group("Dispositivos", ...(devices.length ? devices.flat() : [h("p", { class: "empty-hint" }, "Ingira evidências para começar.")])),
      group("Categorias", ...t.categories.map((c) => node({
        label: c.name, num: c.events, active: f.category === c.name,
        onclick: () => store.setFilter({ category: f.category === c.name ? "" : c.name }),
      }))),
      group("Marcadores", ...t.tags.filter((g) => g.events).map((g) => node({
        label: g.name, num: g.events, active: Boolean(f.tags & g.bit),
        onclick: () => store.setFilter({ tags: f.tags ^ g.bit }),
      }))),
    );
  }

  async function load() {
    store.tree = store.caseId ? await api.tree(store.caseId) : null;
    if (store.tree && expanded.size === 0 && store.tree.devices.length <= 3) {
      for (const d of store.tree.devices) expanded.add(d.id);
    }
    render();
    store.emit("tree");
  }

  store.on("case", () => { expanded.clear(); load(); });
  store.on("data", load);
  store.on("filter", render);
  store.on("bookmarks-changed", load);
  $("#btn-alerts").addEventListener("click", () => store.caseId && openAlerts(store));
}

async function openAlerts(store) {
  const [alerts, sources, info] = await Promise.all([api.alerts(store.caseId), api.sources(store.caseId), api.caseSummary(store.caseId, store.tz)]);
  const body = $("#alerts-body");
  const levelLabel = { critico: "CRÍTICO", aviso: "AVISO", info: "INFO" };

  const alertTable = alerts.length
    ? h("table", { class: "table" },
      h("thead", {}, h("tr", {}, h("th", {}, "Nível"), h("th", {}, "Código"), h("th", {}, "Mensagem"), h("th", {}, "Arquivo"))),
      h("tbody", {}, ...alerts.map((a) => h("tr", {},
        h("td", {}, h("span", { class: `badge ${a.level}` }, levelLabel[a.level] ?? a.level)),
        h("td", { class: "mono" }, a.code),
        h("td", { class: "wrap" }, a.message),
        h("td", { class: "mono wrap" }, a.path ?? "—"),
      ))))
    : h("p", { class: "muted" }, "Nenhum alerta registrado.");

  const ingestTable = h("table", { class: "table" },
    h("thead", {}, h("tr", {}, h("th", {}, "Ingestão"), h("th", {}, "Início (UTC)"), h("th", {}, "Arquivos"), h("th", {}, "Eventos"), h("th", {}, "Ignorados"), h("th", {}, "Manifesto (SHA-256)"))),
    h("tbody", {}, ...info.ingests.map((g) => h("tr", {},
      h("td", {}, `#${g.id}`),
      h("td", { class: "mono" }, g.started_at),
      h("td", {}, fmtInt(g.files)),
      h("td", {}, fmtInt(g.events)),
      h("td", {}, fmtInt(g.skipped)),
      h("td", { class: "mono wrap" }, g.manifest_sha256
        ? h("a", { href: api.manifestUrl(store.caseId, g.id), download: "" }, g.manifest_sha256)
        : "—"),
    ))));

  const sourceTable = h("table", { class: "table" },
    h("thead", {}, h("tr", {}, h("th", {}, "Dispositivo"), h("th", {}, "Arquivo"), h("th", {}, "Parser"), h("th", {}, "Situação"), h("th", {}, "Eventos"), h("th", {}, "Tamanho"), h("th", {}, "SHA-256"))),
    h("tbody", {}, ...sources.map((s) => h("tr", {},
      h("td", {}, s.device),
      h("td", { class: "mono wrap", title: s.year_basis ? `Ano inferido: ${s.year_basis}` : "" }, s.path),
      h("td", {}, s.parser ?? "—"),
      h("td", { class: "wrap" }, s.note ? `${s.status}: ${s.note}` : s.status),
      h("td", {}, fmtInt(s.events)),
      h("td", { class: "mono" }, fmtBytes(s.size)),
      h("td", { class: "mono", title: s.sha256 }, `${s.sha256.slice(0, 16)}…`),
    ))));

  body.replaceChildren(
    h("div", { class: "section-title" }, `Alertas (${alerts.length})`), alertTable,
    h("div", { class: "section-title" }, "Ingestões e manifestos de custódia"), ingestTable,
    h("div", { class: "section-title" }, `Arquivos processados (${sources.length})`), sourceTable,
    h("p", { class: "hint", html: `Eventos com ano inferido: <strong>${esc(fmtInt(info.year_inferred))}</strong> · sem fuso no log (interpretados no fuso de origem): <strong>${esc(fmtInt(info.naive_time))}</strong> · sem tradução específica: <strong>${esc(fmtInt(info.untranslated))}</strong>.` }),
  );
  $("#dlg-alerts").showModal();
}
