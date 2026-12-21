import { api } from "./api.js";
import { esc, fmtBytes, fmtInt, h, toast } from "./formatters.js";
import { initCaseTree } from "./components/caseTree.js";
import { initHistogram } from "./components/histogram.js";
import { initIngestModal } from "./components/ingestModal.js";
import { initLinksModal } from "./components/linksModal.js";
import { initMapView } from "./components/mapView.js";
import { initResultsTable } from "./components/resultsTable.js";
import { initToolbar } from "./components/toolbar.js";
import { initViewer } from "./components/viewer.js";

const $ = (sel) => document.querySelector(sel);
const LS = { case: "cf.case", tz: "cf.tz", sizes: "cf.sizes", window: "cf.window" };

const emptyFilter = () => ({
  q: "", kind: "all", devices: [], sources: [], tags: 0, category: "",
  startMs: null, endMs: null, bookmarked: false, entity: null, entityLabel: "",
});

function createStore() {
  const bus = new EventTarget();
  return {
    meta: null,
    caseId: null,
    caseInfo: null,
    tree: null,
    tz: localStorage.getItem(LS.tz) || "America/Sao_Paulo",
    window: Number(localStorage.getItem(LS.window)) || 5,
    filter: emptyFilter(),
    sort: { key: "ts", order: "asc" },
    selectedId: null,

    on(type, fn) { bus.addEventListener(type, (e) => fn(e.detail)); },
    emit(type, detail) { bus.dispatchEvent(new CustomEvent(type, { detail })); },

    setFilter(patch) {
      Object.assign(this.filter, patch);
      this.emit("filter");
    },
    resetFilter(keep = {}) {
      this.filter = { ...emptyFilter(), ...keep };
      this.emit("filter");
    },
    hasFilter() {
      const f = this.filter;
      return Boolean(f.q || f.kind !== "all" || f.devices.length || f.sources.length || f.tags || f.category ||
        f.startMs != null || f.endMs != null || f.bookmarked || f.entity != null);
    },
    params(extra = {}) {
      const f = this.filter;
      return {
        tz: this.tz, q: f.q, kind: f.kind === "all" ? null : f.kind, devices: f.devices, sources: f.sources,
        tags: f.tags || null, category: f.category,
        start: f.startMs != null ? new Date(f.startMs).toISOString() : null,
        end: f.endMs != null ? new Date(f.endMs).toISOString() : null,
        bookmarked: f.bookmarked, entity: f.entity, ...extra,
      };
    },
    deviceName(id) {
      return this.tree?.devices.find((d) => d.id === id)?.name ?? `#${id}`;
    },
  };
}

const store = createStore();
window.addEventListener("unhandledrejection", (e) => toast(e.reason?.message || String(e.reason), { error: true }));

function status(msg) {
  $("#status-msg").textContent = msg || "";
}
store.status = status;

/* divisórias redimensionáveis */

function initSplitters() {
  const root = document.documentElement;
  const sizes = JSON.parse(localStorage.getItem(LS.sizes) || "{}");
  const vars = { tree: "--tree-w", histo: "--histo-h", viewer: "--viewer-h" };
  const limits = { tree: [160, 600], histo: [60, 360], viewer: [120, 900] };
  for (const [k, v] of Object.entries(sizes)) if (vars[k]) root.style.setProperty(vars[k], `${v}px`);

  const current = (k) => parseFloat(getComputedStyle(root).getPropertyValue(vars[k]));
  const apply = (k, px) => {
    const [lo, hi] = limits[k];
    const value = Math.round(Math.min(hi, Math.max(lo, px)));
    root.style.setProperty(vars[k], `${value}px`);
    sizes[k] = value;
    window.dispatchEvent(new Event("resize"));
  };
  const save = () => localStorage.setItem(LS.sizes, JSON.stringify(sizes));

  for (const el of document.querySelectorAll(".splitter")) {
    const key = el.dataset.split;
    const vertical = el.classList.contains("splitter-v");
    const sign = key === "viewer" ? -1 : 1;
    el.addEventListener("pointerdown", (e) => {
      e.preventDefault();
      el.setPointerCapture(e.pointerId);
      el.classList.add("dragging");
      document.body.classList.add("resizing", vertical ? "col" : "row");
      const start = vertical ? e.clientX : e.clientY;
      const base = current(key);
      const move = (ev) => apply(key, base + sign * ((vertical ? ev.clientX : ev.clientY) - start));
      const up = () => {
        el.removeEventListener("pointermove", move);
        el.classList.remove("dragging");
        document.body.classList.remove("resizing", "col", "row");
        save();
      };
      el.addEventListener("pointermove", move);
      el.addEventListener("pointerup", up, { once: true });
      el.addEventListener("pointercancel", up, { once: true });
    });
    el.addEventListener("keydown", (e) => {
      const step = e.shiftKey ? 40 : 10;
      const delta = { ArrowLeft: -step, ArrowUp: -step, ArrowRight: step, ArrowDown: step }[e.key];
      if (delta === undefined) return;
      e.preventDefault();
      apply(key, current(key) + sign * delta);
      save();
    });
  }
}

/* casos */

function fillTzSelect(select, selected, { allowEmpty = false } = {}) {
  select.replaceChildren(
    ...(allowEmpty ? [h("option", { value: "" }, "(usar o fuso detectado ou o do caso)")] : []),
    ...store.meta.timezones.map((t) => h("option", { value: t.id }, t.label)),
  );
  if (selected && !store.meta.timezones.some((t) => t.id === selected)) select.append(h("option", { value: selected }, selected));
  select.value = selected ?? "";
}

async function loadCases(selectId) {
  const cases = await api.cases();
  const select = $("#case-select");
  select.replaceChildren(
    ...(cases.length ? [] : [h("option", { value: "" }, "(nenhum caso)")]),
    ...cases.map((c) => h("option", { value: c.id }, `${c.name} (${fmtInt(c.events)} eventos)`)),
  );
  const wanted = Number(selectId ?? localStorage.getItem(LS.case));
  const chosen = cases.find((c) => c.id === wanted) ?? cases[0];
  select.value = chosen ? chosen.id : "";
  return chosen?.id ?? null;
}

async function openCase(id) {
  store.caseId = id;
  store.selectedId = null;
  store.filter = emptyFilter();
  if (id) localStorage.setItem(LS.case, id);
  await refreshCaseInfo();
  store.emit("case");
}

async function refreshCaseInfo() {
  if (!store.caseId) {
    store.caseInfo = null;
    $("#status-case").textContent = "Nenhum caso aberto. Crie um caso e ingira evidências.";
    return;
  }
  const info = await api.caseSummary(store.caseId, store.tz);
  store.caseInfo = info;
  $("#status-case").replaceChildren(
    h("strong", {}, info.case.name), ` · ${fmtInt(info.devices)} dispositivo(s) · ${fmtInt(info.sources)} arquivo(s), ${fmtBytes(info.bytes)}`,
  );
}

function initCaseDialog() {
  const dlg = $("#dlg-case");
  const form = $("#case-form");
  let editing = false;

  const open = (edit) => {
    editing = edit && store.caseInfo;
    const c = editing ? store.caseInfo.case : null;
    $("#dlg-case-title").textContent = editing ? "Propriedades do caso" : "Novo caso";
    $("#case-submit").textContent = editing ? "Salvar" : "Criar";
    $("#btn-delete-case").hidden = !editing;
    form.name.value = c?.name ?? "";
    form.description.value = c?.description ?? "";
    fillTzSelect($("#case-source-tz"), c?.source_tz ?? store.meta.default_tz);
    dlg.showModal();
    form.name.focus();
  };
  store.openNewCase = () => open(false);

  $("#btn-new-case").addEventListener("click", () => open(false));
  $("#btn-case-settings").addEventListener("click", () => (store.caseInfo ? open(true) : open(false)));

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const body = { name: form.name.value.trim(), description: form.description.value, source_tz: form.source_tz.value };
    try {
      if (editing) {
        const res = await api.patchCase(store.caseId, body);
        dlg.close();
        if (res.recalculated) toast(`${fmtInt(res.recalculated)} evento(s) sem fuso recalculados para ${body.source_tz}.`);
        await loadCases(store.caseId);
        await refreshCaseInfo();
        store.emit("data");
      } else {
        const created = await api.createCase(body);
        dlg.close();
        await loadCases(created.id);
        await openCase(created.id);
        toast(`Caso “${created.name}” criado. Agora ingira as evidências.`);
      }
    } catch (err) {
      toast(err.message, { error: true });
    }
  });

  $("#btn-delete-case").addEventListener("click", async () => {
    const name = store.caseInfo.case.name;
    const typed = prompt(`Excluir o caso e todos os seus eventos do banco local?\nAs cópias de trabalho e manifestos em data/ são preservados.\n\nDigite o nome do caso para confirmar:\n${name}`);
    if (typed !== name) return;
    await api.deleteCase(store.caseId);
    dlg.close();
    localStorage.removeItem(LS.case);
    await openCase(await loadCases());
    toast(`Caso “${name}” excluído.`);
  });
}

function initDeviceDialog() {
  const dlg = $("#dlg-device");
  const form = $("#device-form");
  let device = null;
  store.openDeviceTz = (d) => {
    device = d;
    $("#dlg-device-title").textContent = `Fuso de origem: ${d.name}`;
    const caseTz = store.caseInfo?.case.source_tz;
    $("#device-tz-info").innerHTML =
      `Detectado nos artefatos: <strong>${esc(d.detected_tz || "não detectado")}</strong> · Padrão do caso: <strong>${esc(caseTz)}</strong>.<br>` +
      "O ajuste manual tem prioridade e só afeta registros sem fuso explícito.";
    fillTzSelect($("#device-source-tz"), d.source_tz ?? "", { allowEmpty: true });
    dlg.showModal();
  };
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const res = await api.patchDevice(store.caseId, device.id, form.source_tz.value);
    dlg.close();
    toast(`${fmtInt(res.recalculated)} evento(s) sem fuso recalculados.`);
    store.emit("data");
  });
}

/* navegação até um evento */

async function gotoEvent(id) {
  let { position } = await api.position(store.caseId, id, store.params());
  if (position == null) {
    store.filter = emptyFilter();
    store.emit("filter", { silent: true });
    position = (await api.position(store.caseId, id, store.params())).position;
    toast("O evento estava fora do filtro atual: filtros limpos.");
  }
  if (position != null) store.table.selectIndex(position, id);
}

/* atalhos */

function initShortcuts() {
  document.addEventListener("keydown", (e) => {
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || e.target.isContentEditable;
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "f") {
      e.preventDefault();
      $("#search").focus();
      $("#search").select();
      return;
    }
    if (document.querySelector("dialog[open]")) return;
    if (e.key === "Escape") {
      if (typing) e.target.blur();
      store.emit("escape");
      $("#results").focus();
      return;
    }
    if (typing || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.key === "b" || e.key === "B") {
      e.preventDefault();
      store.emit("toggle-bookmark");
    } else if (["ArrowUp", "ArrowDown", "PageUp", "PageDown", "Home", "End"].includes(e.key) && e.target.id !== "results") {
      if (e.target.closest?.(".splitter, .tabs, .menu-list")) return;
      e.preventDefault();
      store.table.key(e.key);
    }
  });

  for (const dlg of document.querySelectorAll("dialog")) {
    dlg.addEventListener("click", (e) => {
      if (e.target === dlg || e.target.closest("[data-close]")) dlg.close();
    });
  }
}

/* inicialização */

async function main() {
  store.meta = await api.meta();
  if (!store.meta.timezones.some((t) => t.id === store.tz)) store.tz = store.meta.default_tz;

  const tzSelect = $("#tz-select");
  fillTzSelect(tzSelect, store.tz);
  $("#status-tz").textContent = `Fuso de exibição: ${store.tz}`;
  tzSelect.addEventListener("change", () => {
    store.tz = tzSelect.value;
    localStorage.setItem(LS.tz, store.tz);
    $("#status-tz").textContent = `Fuso de exibição: ${store.tz}`;
    store.emit("tz");
  });

  $("#case-select").addEventListener("change", (e) => openCase(Number(e.target.value) || null));

  store.on("data", async () => {
    await loadCases(store.caseId);
    await refreshCaseInfo();
  });
  store.on("window", (w) => {
    store.window = w;
    localStorage.setItem(LS.window, w);
    $("#tab-window").textContent = w;
  });
  $("#tab-window").textContent = store.window;
  store.goto = gotoEvent;

  initSplitters();
  initCaseDialog();
  initDeviceDialog();
  initShortcuts();
  initCaseTree(store);
  initToolbar(store);
  initHistogram(store);
  store.table = initResultsTable(store);
  initViewer(store);
  initIngestModal(store);
  initLinksModal(store);
  initMapView(store);

  await openCase(await loadCases());
  if (!store.caseId) store.openNewCase();
}

main().catch((err) => {
  document.body.prepend(h("div", { class: "toast error", role: "alert" }, `Falha ao iniciar: ${err.message}`));
});
