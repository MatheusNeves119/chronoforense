import { api } from "../api.js";
import { fmtDuration, fmtInt, h, strengthBadge } from "../formatters.js";

const $ = (sel) => document.querySelector(sel);

export function initLinksModal(store) {
  const dlg = $("#dlg-links");
  const body = $("#links-body");
  const windowInput = $("#links-window");

  function matrix(data) {
    const devices = data.devices;
    if (devices.length < 2) return h("p", { class: "muted" }, "É preciso ao menos dois dispositivos no caso para haver vínculos.");
    const cell = new Map(data.matrix.map((m) => [`${m.a}:${m.b}`, m]));
    const get = (a, b) => cell.get(`${Math.min(a, b)}:${Math.max(a, b)}`);
    return h("table", { class: "matrix" },
      h("thead", {}, h("tr", {}, h("th", {}, ""), ...devices.map((d) => h("th", {}, d.name)))),
      h("tbody", {}, ...devices.map((row) => h("tr", {},
        h("th", {}, row.name),
        ...devices.map((col) => {
          if (row.id === col.id) return h("td", { class: "self" }, "—");
          const m = get(row.id, col.id);
          if (!m) return h("td", {}, "");
          return h("td", { class: m.strength.toLowerCase(), title: m.kinds.join(", ") }, strengthBadge(m.strength), ` ${fmtInt(m.count)}`);
        }),
      ))),
    );
  }

  function linkTable(data) {
    if (!data.links.length) {
      return h("p", { class: "muted" }, "Nenhum identificador compartilhado entre dispositivos foi encontrado nos registros.");
    }
    return h("table", { class: "table" },
      h("thead", {}, h("tr", {},
        h("th", {}, "Força"), h("th", {}, "Tipo"), h("th", {}, "Valor"), h("th", {}, "Dispositivos"),
        h("th", {}, "Ocorrências"), h("th", {}, "Menor distância entre aparelhos"), h("th", {}, "Justificativa"))),
      h("tbody", {}, ...data.links.map((l) => {
        const tr = h("tr", { class: "click", title: "Filtrar eventos com este identificador" },
          h("td", {}, strengthBadge(l.strength), h("div", { class: "muted mono" }, `pontos ${l.score}`)),
          h("td", {}, l.kind),
          h("td", { class: "mono" }, l.value),
          h("td", { class: "wrap" }, l.devices.map((d) => d.name).join(", ")),
          h("td", {}, fmtInt(l.hits)),
          h("td", { class: "mono" }, l.min_gap_ms == null ? "—" : fmtDuration(l.min_gap_ms)),
          h("td", { class: "wrap" }, l.justification),
        );
        tr.addEventListener("click", () => {
          store.setFilter({ entity: l.entity_id, entityLabel: `${l.kind}: ${l.value}` });
          dlg.close();
        });
        return tr;
      })),
    );
  }

  async function load() {
    const w = Math.max(1, Math.min(1440, Number(windowInput.value) || 5));
    body.replaceChildren(h("p", { class: "muted" }, "Calculando vínculos…"));
    const data = await api.links(store.caseId, store.tz, w);
    const counts = { FORTE: 0, MODERADO: 0, FRACO: 0 };
    for (const l of data.links) counts[l.strength]++;
    body.replaceChildren(
      h("div", { class: "section-title" }, "Matriz entre dispositivos (vínculo mais forte por par)"),
      matrix(data),
      h("div", { class: "section-title" },
        `Identificadores compartilhados: ${fmtInt(counts.FORTE)} forte(s), ${fmtInt(counts.MODERADO)} moderado(s), ${fmtInt(counts.FRACO)} fraco(s)`),
      linkTable(data),
      h("p", { class: "hint" }, "Vínculos indicam identificadores em comum nos registros; a interpretação (posse, uso, presença física) cabe ao perito e deve ser confirmada por outras fontes."),
    );
  }

  windowInput.addEventListener("change", () => {
    store.emit("window", Math.max(1, Math.min(1440, Number(windowInput.value) || 5)));
    load();
  });

  store.on("open-links", () => {
    windowInput.value = store.window;
    dlg.showModal();
    load();
  });
}
