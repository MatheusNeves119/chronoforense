import { api } from "../api.js";
import { debounce, fmtInt, h, localInputToMs, toLocalInput, toast } from "../formatters.js";

const $ = (sel) => document.querySelector(sel);

export function initToolbar(store) {
  const search = $("#search");
  const category = $("#category-filter");
  const start = $("#range-start");
  const end = $("#range-end");
  const segButtons = [...document.querySelectorAll(".seg-btn")];

  category.append(...store.meta.categories.map((c) => h("option", { value: c }, c)));

  search.addEventListener("input", debounce(() => store.setFilter({ q: search.value.trim() }), 300));
  search.addEventListener("keydown", (e) => {
    if (e.key === "Enter") store.setFilter({ q: search.value.trim() });
    if (e.key === "Escape" && search.value) {
      e.stopPropagation();
      search.value = "";
      store.setFilter({ q: "" });
    }
  });

  for (const btn of segButtons) btn.addEventListener("click", () => store.setFilter({ kind: btn.dataset.kind }));
  category.addEventListener("change", () => store.setFilter({ category: category.value }));

  const rangeChanged = () => {
    const s = localInputToMs(start.value, store.tz);
    const e = localInputToMs(end.value, store.tz);
    store.setFilter({ startMs: s, endMs: e == null ? null : e + 999 });
  };
  start.addEventListener("change", rangeChanged);
  end.addEventListener("change", rangeChanged);

  const chip = (label, clear) =>
    h("span", { class: "chip", title: label }, h("span", {}, label), h("button", { type: "button", "aria-label": `Remover filtro ${label}`, onclick: clear }, "×"));

  function sync() {
    const f = store.filter;
    if (document.activeElement !== search) search.value = f.q;
    for (const b of segButtons) {
      const on = b.dataset.kind === f.kind;
      b.classList.toggle("on", on);
      b.setAttribute("aria-checked", on);
    }
    category.value = f.category;
    start.value = f.startMs != null ? toLocalInput(f.startMs, store.tz) : "";
    end.value = f.endMs != null ? toLocalInput(f.endMs, store.tz) : "";

    const chips = [];
    for (const id of f.devices) {
      chips.push(chip(`Dispositivo: ${store.deviceName(id)}`, () => store.setFilter({ devices: f.devices.filter((x) => x !== id) })));
    }
    if (f.sources.length) {
      const names = f.sources.map((id) => {
        for (const d of store.tree?.devices ?? []) {
          const s = d.sources.find((x) => x.id === id);
          if (s) return s.path.split("/").pop();
        }
        return `#${id}`;
      });
      chips.push(chip(`Arquivo: ${names.join(", ")}`, () => store.setFilter({ sources: [] })));
    }
    for (const t of store.meta.tags) {
      if (f.tags & t.bit) chips.push(chip(`Marcador: ${t.name}`, () => store.setFilter({ tags: f.tags & ~t.bit })));
    }
    if (f.bookmarked) chips.push(chip("Somente favoritos", () => store.setFilter({ bookmarked: false })));
    if (f.entity != null) chips.push(chip(f.entityLabel || `Entidade #${f.entity}`, () => store.setFilter({ entity: null, entityLabel: "" })));
    if (store.hasFilter()) {
      chips.push(h("button", { type: "button", class: "icon-btn", onclick: () => store.resetFilter() }, "Limpar tudo"));
    }
    $("#active-filters").replaceChildren(...chips);
  }

  store.on("filter", sync);
  store.on("case", sync);
  store.on("tz", sync);

  store.on("counts", (c) => {
    for (const [k, v] of Object.entries(c)) {
      const el = document.querySelector(`[data-count="${k}"]`);
      if (el) el.textContent = fmtInt(v);
    }
    $("#status-count").textContent = store.caseId ? `${fmtInt(c.total)} evento(s) no filtro` : "";
  });

  $("#btn-ingest").addEventListener("click", () => store.emit("open-ingest"));
  $("#btn-links").addEventListener("click", () => store.caseId && store.emit("open-links"));
  $("#btn-map").addEventListener("click", () => store.caseId && store.emit("open-map"));

  const menuBtn = $("#btn-export");
  const menu = $("#export-menu");
  const setMenu = (open) => {
    menu.hidden = !open;
    menuBtn.setAttribute("aria-expanded", open);
    if (open) menu.querySelector("button").focus();
  };
  menuBtn.addEventListener("click", () => setMenu(menu.hidden));
  document.addEventListener("click", (e) => {
    if (!menu.hidden && !e.target.closest(".menu")) setMenu(false);
  });
  store.on("escape", () => setMenu(false));
  menu.addEventListener("keydown", (e) => {
    const items = [...menu.querySelectorAll("button")];
    const i = items.indexOf(document.activeElement);
    if (e.key === "ArrowDown") items[(i + 1) % items.length].focus();
    else if (e.key === "ArrowUp") items[(i - 1 + items.length) % items.length].focus();
    else if (e.key === "Escape") { setMenu(false); menuBtn.focus(); }
    else return;
    e.preventDefault();
    e.stopPropagation();
  });

  menu.addEventListener("click", async (e) => {
    const kind = e.target.closest("[data-export]")?.dataset.export;
    if (!kind || !store.caseId) return;
    setMenu(false);
    const params = kind.startsWith("report") ? { tz: store.tz, window: store.window } : store.params();
    store.status("Gerando exportação…");
    try {
      const out = await api.download(`/cases/${store.caseId}/export/${kind}`, params);
      const rows = out.rows ? ` · ${fmtInt(Number(out.rows))} registro(s)` : "";
      store.status(`Exportado ${out.name}${rows} · SHA-256 ${out.sha256}`);
      toast(`Arquivo ${out.name} gerado. SHA-256 na barra de status.`);
    } catch (err) {
      store.status("");
      toast(err.message, { error: true });
    }
  });
}
