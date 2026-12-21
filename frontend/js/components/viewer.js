import { api } from "../api.js";
import { debounce, fmtBytes, fmtDelta, fmtInt, h, highlight, searchTerms, toast } from "../formatters.js";

const $ = (sel) => document.querySelector(sel);

export function initViewer(store) {
  const body = $("#viewer-body");
  const tabs = [...document.querySelectorAll("#viewer .tab")];
  const bookmarkBtn = $("#btn-bookmark");
  let tab = "translation";
  let event = null;
  let contextRadius = 12;
  let generation = 0;

  function setTab(name) {
    tab = name;
    for (const t of tabs) {
      const on = t.dataset.tab === name;
      t.classList.toggle("on", on);
      t.setAttribute("aria-selected", on);
    }
    render();
  }
  tabs.forEach((t) => t.addEventListener("click", () => setTab(t.dataset.tab)));
  store.on("viewer-tab", setTab);

  async function load(id) {
    const gen = ++generation;
    if (id == null) {
      event = null;
      render();
      return;
    }
    const data = await api.event(id, store.tz, contextRadius);
    if (gen !== generation) return;
    event = data;
    render();
  }
  const loadSoon = debounce(load, 90);

  function render() {
    bookmarkBtn.disabled = !event;
    bookmarkBtn.textContent = event?.bookmark_id ? "★ Favorito" : "☆ Favorito";
    bookmarkBtn.classList.toggle("on", Boolean(event?.bookmark_id));
    if (!event) {
      body.replaceChildren(h("p", { class: "empty-hint" }, "Selecione um evento na tabela (↑/↓ para navegar, B para favoritar)."));
      return;
    }
    const view = { translation, context, correlation, metadata }[tab];
    view();
  }

  const metaLine = (...pairs) => h("div", { class: "meta-line" }, ...pairs.filter(Boolean).map(([k, v]) => h("span", {}, `${k}: `, h("strong", {}, v))));

  function translation() {
    const e = event;
    const terms = searchTerms(store.filter.q);
    const nodes = [
      h("p", { class: `tr-main${e.generic ? " generic" : ""}`, html: highlight(e.translation, terms) }),
      metaLine(
        ["Quando", `${e.time.local} (${e.time.offset})${e.year_inferred ? ", ano inferido" : ""}`],
        ["UTC", e.time.utc],
        ["Dispositivo", e.device],
        ["Tipo", e.is_user ? "Ação do usuário" : "Evento do sistema"],
        ["Categoria", e.category],
        e.tags.length ? ["Marcadores", e.tags.join(", ")] : null,
      ),
      h("div", { class: "section-title" }, "Registro original"),
      h("pre", { class: "raw-block", html: highlight(e.raw, terms) }),
    ];
    if (e.generic) {
      nodes.push(h("p", { class: "hint" }, "Sem regra de tradução específica para este registro. Códigos sem documentação oficial são mostrados literalmente; nada é inferido além do que está escrito."));
    }
    if (e.entities.length) {
      nodes.push(h("div", { class: "section-title" }, "Identificadores extraídos (clique para ver todos os eventos com o mesmo valor)"), entityList(e.entities));
    }
    if (e.bookmark_id) nodes.push(bookmarkEditor());
    body.replaceChildren(...nodes);
  }

  function entityList(entities) {
    return h("div", { class: "entity-list" }, ...entities.map((en) =>
      h("button", {
        type: "button", class: "entity", title: "Filtrar pela entidade",
        onclick: () => store.setFilter({ entity: en.id, entityLabel: `${en.kind}: ${en.value}` }),
      }, h("small", {}, en.kind), en.value),
    ));
  }

  function bookmarkEditor() {
    const label = h("input", { class: "input", placeholder: "Rótulo (ex.: chegada ao local)", value: event.bookmark_label ?? "", maxlength: 200 });
    const note = h("input", { class: "input", placeholder: "Anotação do perito", value: event.bookmark_note ?? "", maxlength: 4000 });
    const save = h("button", {
      type: "button", class: "btn small",
      onclick: async () => {
        await api.patchBookmark(event.bookmark_id, { label: label.value, note: note.value });
        event.bookmark_label = label.value;
        event.bookmark_note = note.value;
        toast("Anotação salva.");
      },
    }, "Salvar anotação");
    return h("div", {}, h("div", { class: "section-title" }, "Favorito"), h("div", { class: "bookmark-edit" }, label, note, save));
  }

  function context() {
    const c = event.context;
    if (c.missing) {
      body.replaceChildren(h("p", { class: "muted" }, "Cópia de trabalho do arquivo não encontrada no diretório de dados."));
      return;
    }
    const hit = event.line - 1;
    const lines = c.lines.map((text, k) => {
      const no = c.first_line + k;
      return h("div", { class: `ln${no === hit ? " hit" : ""}` }, h("span", { class: "no" }, no + 1), h("span", { class: "tx" }, text));
    });
    const more = h("button", {
      type: "button", class: "btn ghost small",
      onclick: async () => {
        contextRadius = Math.min(200, contextRadius * 2);
        await load(event.id);
      },
    }, "Mostrar mais linhas");
    body.replaceChildren(
      metaLine(["Arquivo", event.source], ["Linha", fmtInt(event.line)], ["Total de linhas", fmtInt(c.total_lines ?? 0)], ["Codificação", event.encoding ?? "—"]),
      h("div", { class: "context" }, ...lines),
      h("p", { class: "hint" }, more, " Leitura da cópia de trabalho somente leitura (verificada por SHA-256)."),
    );
    body.querySelector(".ln.hit")?.scrollIntoView({ block: "center" });
  }

  async function correlation() {
    const gen = generation;
    const id = event.id;
    const minutes = store.window;
    body.replaceChildren(h("p", { class: "muted" }, "Carregando eventos próximos…"));
    const res = await api.neighbors(id, store.tz, minutes);
    if (gen !== generation || tab !== "correlation" || event?.id !== id) return;

    const input = h("input", { type: "number", class: "input narrow", min: 1, max: 1440, step: 1, value: minutes });
    input.addEventListener("change", () => {
      const w = Math.max(1, Math.min(1440, Number(input.value) || 5));
      store.emit("window", w);
      correlation();
    });
    const center = { ...event, delta_ms: 0, center: true };
    const items = [...res.items, center].sort((a, b) => a.ts_utc - b.ts_utc || a.id - b.id);
    const table = h("table", { class: "table" },
      h("thead", {}, h("tr", {}, h("th", {}, "Δ"), h("th", {}, "Data/hora"), h("th", {}, "Dispositivo"), h("th", {}, "Tipo"), h("th", {}, "O que significa"))),
      h("tbody", {}, ...items.map((e) => {
        const tr = h("tr", { class: `click${e.center ? " center" : ""}${e.device_id !== event.device_id ? " other" : ""}`, title: e.raw },
          h("td", { class: "mono" }, e.center ? "evento" : fmtDelta(e.delta_ms)),
          h("td", { class: "mono" }, e.ts_local),
          h("td", {}, e.device),
          h("td", {}, h("span", { class: `badge ${e.is_user ? "user" : "system"}` }, e.is_user ? "Usuário" : "Sistema")),
          h("td", { class: "wrap" }, e.translation),
        );
        if (!e.center) tr.addEventListener("click", () => store.goto(e.id));
        return tr;
      })),
    );
    const others = res.other_devices.length
      ? h("span", {}, "Outros dispositivos na janela: ", h("strong", {}, res.other_devices.join(", ")))
      : h("span", { class: "muted" }, "Nenhum outro dispositivo registrou eventos nesta janela.");
    body.replaceChildren(
      h("div", { class: "corr-head" }, h("label", { class: "field" }, "Janela ± ", input, " min"), others),
      res.items.length ? table : h("p", { class: "muted" }, "Nenhum outro evento na janela."),
      res.items.length >= 400 ? h("p", { class: "hint" }, "Mostrando os 400 eventos mais próximos.") : null,
      h("p", { class: "hint" }, "Coincidência temporal indica apenas proximidade no tempo; não prova relação entre os eventos. Linhas marcadas à esquerda vêm de outro dispositivo."),
    );
  }

  function metadata() {
    const e = event;
    const rows = [
      ["ID do evento", e.id],
      ["Arquivo de origem", e.source],
      ["Linha", e.line],
      ["SHA-256 do arquivo", e.source_sha256],
      ["Tamanho", `${fmtBytes(e.source_size)} (${fmtInt(e.source_size)} bytes)`],
      ["Modificação (metadado do arquivo/zip)", e.source_modified ?? "—"],
      ["Parser", e.parser ?? "—"],
      ["Codificação detectada", e.encoding ?? "—"],
      ["Dispositivo", `${e.device}${e.device_kind && e.device_kind !== "desconhecido" ? ` (${e.device_kind})` : ""}`],
      ["Origem do carimbo de tempo", e.time_source_label],
      ["Horário de parede no log", e.wall ? `${e.wall} (sem fuso)` : "—"],
      ["Fuso aplicado ao log", e.interpreted_tz ?? "não se aplica (instante absoluto)"],
      ["Instante UTC", e.time.utc],
      [`Exibido em ${store.tz}`, `${e.time.local} (${e.time.offset})`],
      ["Ano", e.year_inferred ? `inferido (${e.year_basis ?? "base não registrada"})` : "presente no registro"],
      ["Coordenada", e.lat != null ? `${e.lat}, ${e.lon}` : "—"],
    ];
    body.replaceChildren(
      h("dl", { class: "kv" }, ...rows.flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, String(v))])),
      e.entities.length ? h("div", { class: "section-title" }, "Identificadores") : null,
      e.entities.length ? entityList(e.entities) : null,
    );
  }

  async function toggleBookmark() {
    if (!event || !store.caseId) return;
    if (event.bookmark_id) {
      await api.deleteBookmark(event.bookmark_id);
      event.bookmark_id = null;
      event.bookmark_label = event.bookmark_note = null;
    } else {
      const b = await api.addBookmark(store.caseId, event.id);
      event.bookmark_id = b.id;
    }
    render();
    store.emit("bookmark", { id: event.id, bookmarkId: event.bookmark_id });
    store.emit("bookmarks-changed");
  }

  bookmarkBtn.addEventListener("click", toggleBookmark);
  store.on("toggle-bookmark", toggleBookmark);
  store.on("select", (id) => {
    contextRadius = 12;
    loadSoon(id);
  });
  store.on("case", () => load(null));
  store.on("tz", () => event && load(event.id));
  store.on("data", () => event && load(event.id).catch(() => load(null)));
  store.on("filter", () => tab === "translation" && event && render());
}
