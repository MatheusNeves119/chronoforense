import { api } from "../api.js";
import { h, highlight, searchTerms } from "../formatters.js";

const $ = (sel) => document.querySelector(sel);
const ROW_H = 26;
const PAGE = 200;
const OVERSCAN = 8;
const MAX_PX = 15_000_000;

const COLUMNS = [
  { key: null, label: "★", title: "Favorito" },
  { key: "ts", label: "Data/hora" },
  { key: "device", label: "Dispositivo" },
  { key: "kind", label: "Tipo" },
  { key: "category", label: "Categoria" },
  { key: "translation", label: "O que significa" },
  { key: null, label: "Registro bruto" },
  { key: "source", label: "Fonte : linha" },
];

export function initResultsTable(store) {
  const host = $("#results");
  const scroll = $("#results-scroll");
  const head = $("#results-head");
  const spacer = $("#results-spacer");
  const rowsEl = $("#results-rows");
  const empty = $("#results-empty");

  const pages = new Map();
  let total = 0;
  let generation = 0;
  let selIndex = -1;
  let virtualH = 0;
  let scaled = false;
  let terms = [];
  let frame = 0;

  /* geometria virtual (suporta milhões de linhas) */

  const viewport = () => scroll.clientHeight - head.offsetHeight;
  const virtualTop = () => {
    if (!scaled) return scroll.scrollTop;
    const maxScroll = MAX_PX - viewport();
    return maxScroll > 0 ? (scroll.scrollTop / maxScroll) * (virtualH - viewport()) : 0;
  };
  const setVirtualTop = (v) => {
    const clamped = Math.max(0, Math.min(v, virtualH - viewport()));
    scroll.scrollTop = scaled ? (clamped / Math.max(1, virtualH - viewport())) * (MAX_PX - viewport()) : clamped;
  };
  function layout() {
    virtualH = total * ROW_H;
    scaled = virtualH > MAX_PX;
    spacer.style.height = `${scaled ? MAX_PX : virtualH}px`;
    host.setAttribute("aria-rowcount", total);
  }
  function ensureVisible(i) {
    const top = i * ROW_H;
    const v = virtualTop();
    if (top < v) setVirtualTop(top);
    else if (top + ROW_H > v + viewport()) setVirtualTop(top + ROW_H - viewport());
  }

  /* dados */

  const itemAt = (i) => {
    const page = pages.get(Math.floor(i / PAGE));
    return Array.isArray(page) ? page[i % PAGE] : undefined;
  };

  function indexOfId(id) {
    for (const [p, items] of pages) {
      if (!Array.isArray(items)) continue;
      const k = items.findIndex((e) => e.id === id);
      if (k >= 0) return p * PAGE + k;
    }
    return -1;
  }

  function fetchPage(p) {
    const cached = pages.get(p);
    if (cached) return Promise.resolve(cached);
    const gen = generation;
    const promise = api.events(store.caseId, store.params({ offset: p * PAGE, limit: PAGE, sort: store.sort.key, order: store.sort.order }))
      .then((res) => {
        if (gen !== generation) return [];
        pages.set(p, res.items);
        schedule();
        return res.items;
      })
      .catch((err) => {
        pages.delete(p);
        throw err;
      });
    pages.set(p, promise);
    return promise;
  }

  async function reload() {
    const gen = ++generation;
    pages.clear();
    selIndex = -1;
    terms = searchTerms(store.filter.q);
    if (!store.caseId) {
      total = 0;
      layout();
      render();
      store.emit("counts", { total: 0, user: 0, system: 0 });
      return;
    }
    const res = await api.events(store.caseId, store.params({ offset: 0, limit: PAGE, sort: store.sort.key, order: store.sort.order }));
    if (gen !== generation) return;
    total = res.total;
    pages.set(0, res.items);
    layout();
    store.emit("counts", { total: res.total, user: res.user, system: res.system });

    const sel = store.selectedId;
    if (sel != null) {
      selIndex = indexOfId(sel);
      if (selIndex < 0 && store.sort.key === "ts") {
        const { position } = await api.position(store.caseId, sel, store.params());
        if (gen !== generation || store.selectedId !== sel) return;
        if (position != null) selIndex = store.sort.order === "asc" ? position : total - 1 - position;
      }
    }
    if (selIndex >= 0) ensureVisible(selIndex);
    else scroll.scrollTop = 0;
    render();
  }

  /* renderização */

  function renderHead() {
    head.replaceChildren(...COLUMNS.map((c) => {
      const sorted = c.key && store.sort.key === c.key;
      const arrow = sorted ? (store.sort.order === "asc" ? " ▲" : " ▼") : "";
      const col = h("div", {
        class: `col${c.key ? " sortable" : ""}${sorted ? " sorted" : ""}`,
        role: "columnheader",
        title: c.title ?? (c.key ? "Ordenar" : ""),
        "aria-sort": sorted ? (store.sort.order === "asc" ? "ascending" : "descending") : null,
      }, c.label + arrow);
      if (c.key) {
        col.addEventListener("click", () => {
          store.sort = sorted ? { key: c.key, order: store.sort.order === "asc" ? "desc" : "asc" } : { key: c.key, order: "asc" };
          renderHead();
          reload();
        });
      }
      return col;
    }));
  }

  function rowFor(i, e) {
    if (!e) {
      return h("div", { class: "row loading", role: "row" }, h("div", {}), h("div", {}, "carregando…"));
    }
    const fileName = e.source.split("/").pop();
    const row = h("div", {
      class: `row${e.id === store.selectedId ? " sel" : ""}`,
      role: "row",
      "aria-rowindex": i + 1,
      "aria-selected": e.id === store.selectedId,
      dataset: { i },
    },
    h("div", { class: "star" }, e.bookmark_id ? "★" : ""),
    h("div", { class: "ts", title: e.year_inferred ? "Ano inferido (o registro original não traz o ano)" : "" },
      e.ts_local, e.year_inferred ? h("span", { class: "inf" }, "*") : null),
    h("div", { title: e.device }, e.device),
    h("div", {}, h("span", { class: `badge ${e.is_user ? "user" : "system"}` }, e.is_user ? "Usuário" : "Sistema")),
    h("div", { title: e.category }, e.category),
    h("div", { class: `tr${e.generic ? " generic" : ""}`, title: e.translation, html: highlight(e.translation, terms) }),
    h("div", { class: "raw", title: e.raw.slice(0, 600), html: highlight(e.raw, terms) }),
    h("div", { class: "src", title: `${e.source}:${e.line}` }, `${fileName}:${e.line}`),
    );
    return row;
  }

  function render() {
    frame = 0;
    empty.hidden = total > 0;
    if (!total) {
      rowsEl.replaceChildren();
      empty.replaceChildren(...emptyMessage());
      return;
    }
    const v = virtualTop();
    const first = Math.max(0, Math.floor(v / ROW_H) - OVERSCAN);
    const last = Math.min(total, Math.ceil((v + viewport()) / ROW_H) + OVERSCAN);
    rowsEl.style.transform = `translateY(${scroll.scrollTop + first * ROW_H - v}px)`;
    const out = [];
    for (let i = first; i < last; i++) {
      const item = itemAt(i);
      if (item === undefined) fetchPage(Math.floor(i / PAGE)).catch(() => {});
      out.push(rowFor(i, item));
    }
    rowsEl.replaceChildren(...out);
  }

  const schedule = () => {
    if (!frame) frame = requestAnimationFrame(render);
  };

  function emptyMessage() {
    if (!store.caseId) return [h("strong", {}, "Nenhum caso aberto"), h("span", {}, "Crie um caso e ingira evidências (arquivos, pastas ou .zip).")];
    if (store.hasFilter()) {
      return [h("strong", {}, "Nenhum evento corresponde aos filtros."),
        h("span", {}, h("button", { type: "button", class: "btn ghost small", onclick: () => store.resetFilter() }, "Limpar filtros"))];
    }
    return [h("strong", {}, "Caso sem eventos"),
      h("span", {}, h("button", { type: "button", class: "btn small", onclick: () => store.emit("open-ingest") }, "Ingerir evidências"))];
  }

  /* seleção e teclado */

  function select(item, i) {
    selIndex = i;
    store.selectedId = item.id;
    schedule();
    store.emit("select", item.id);
  }

  async function selectIndex(i, id) {
    if (!total) return;
    i = Math.max(0, Math.min(total - 1, i));
    selIndex = i;
    if (id != null) store.selectedId = id;
    ensureVisible(i);
    schedule();
    const item = itemAt(i) ?? (await fetchPage(Math.floor(i / PAGE)))[i % PAGE];
    if (item && selIndex === i) select(item, i);
  }

  function key(k) {
    const visible = Math.max(1, Math.floor(viewport() / ROW_H) - 1);
    const cur = selIndex >= 0 ? selIndex : indexOfId(store.selectedId);
    const next = {
      ArrowDown: cur + 1, ArrowUp: cur < 0 ? 0 : cur - 1, PageDown: cur + visible, PageUp: cur - visible, Home: 0, End: total - 1,
    }[k];
    if (next !== undefined) selectIndex(next);
  }

  async function jumpToChronoIndex(i) {
    if (store.sort.key !== "ts") {
      store.sort = { key: "ts", order: "asc" };
      renderHead();
      await reload();
    }
    const index = store.sort.order === "asc" ? i : total - 1 - i;
    selectIndex(index);
    host.focus();
  }

  scroll.addEventListener("scroll", schedule, { passive: true });
  window.addEventListener("resize", schedule);
  rowsEl.addEventListener("click", (e) => {
    const row = e.target.closest(".row[data-i]");
    if (!row) return;
    const i = Number(row.dataset.i);
    const item = itemAt(i);
    if (item) select(item, i);
    host.focus({ preventScroll: true });
  });
  rowsEl.addEventListener("dblclick", (e) => {
    if (e.target.closest(".row[data-i]")) store.emit("viewer-tab", "context");
  });
  host.addEventListener("keydown", (e) => {
    if (["ArrowUp", "ArrowDown", "PageUp", "PageDown", "Home", "End"].includes(e.key)) {
      e.preventDefault();
      key(e.key);
    }
  });

  store.on("bookmark", ({ id, bookmarkId }) => {
    for (const items of pages.values()) {
      if (!Array.isArray(items)) continue;
      const item = items.find((e) => e.id === id);
      if (item) item.bookmark_id = bookmarkId;
    }
    schedule();
    if (store.filter.bookmarked) reload();
  });

  store.on("case", () => { store.sort = { key: "ts", order: "asc" }; renderHead(); });
  for (const type of ["case", "filter", "tz", "data"]) store.on(type, reload);
  renderHead();

  return { reload, selectIndex, key, jumpToChronoIndex, current: () => (selIndex >= 0 ? itemAt(selIndex) : undefined) };
}
