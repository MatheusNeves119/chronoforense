import { api } from "../api.js";
import { fmtBytes, fmtInt, h, toast } from "../formatters.js";

const $ = (sel) => document.querySelector(sel);
const JUNK = /(^|\/)(\.DS_Store|Thumbs\.db|desktop\.ini|__MACOSX\/.*)$/i;

function readAll(reader) {
  return new Promise((resolve, reject) => {
    const out = [];
    const next = () => reader.readEntries((batch) => {
      if (!batch.length) resolve(out);
      else {
        out.push(...batch);
        next();
      }
    }, reject);
    next();
  });
}

async function walk(entry, prefix, out) {
  if (entry.isFile) {
    const file = await new Promise((resolve, reject) => entry.file(resolve, reject));
    out.push({ file, path: prefix + file.name });
  } else if (entry.isDirectory) {
    for (const child of await readAll(entry.createReader())) await walk(child, `${prefix}${entry.name}/`, out);
  }
}

export function initIngestModal(store) {
  const dlg = $("#dlg-ingest");
  const zone = $("#dropzone");
  const list = $("#ingest-list");
  const startBtn = $("#ingest-start");
  const progress = $("#ingest-progress");
  const fill = $("#ingest-fill");
  const msg = $("#ingest-msg");
  const result = $("#ingest-result");
  let entries = [];
  let busy = false;

  function add(items) {
    const seen = new Set(entries.map((e) => e.path));
    for (const it of items) {
      if (JUNK.test(it.path) || seen.has(it.path)) continue;
      seen.add(it.path);
      entries.push(it);
    }
    renderList();
  }

  function renderList() {
    startBtn.disabled = busy || !entries.length;
    if (!entries.length) {
      list.replaceChildren();
      return;
    }
    const groups = new Map();
    for (const e of entries) {
      const top = e.path.includes("/") ? e.path.split("/")[0] : e.path.toLowerCase().endsWith(".zip") ? `${e.path} (zip)` : "(arquivos soltos)";
      const g = groups.get(top) ?? { files: 0, bytes: 0 };
      g.files++;
      g.bytes += e.file.size;
      groups.set(top, g);
    }
    const total = entries.reduce((s, e) => s + e.file.size, 0);
    list.replaceChildren(h("table", { class: "table" },
      h("thead", {}, h("tr", {}, h("th", {}, "Pasta / arquivo de primeiro nível"), h("th", {}, "Arquivos"), h("th", {}, "Tamanho"))),
      h("tbody", {},
        ...[...groups].map(([name, g]) => h("tr", {}, h("td", { class: "mono" }, name), h("td", {}, fmtInt(g.files)), h("td", { class: "mono" }, fmtBytes(g.bytes)))),
        h("tr", {}, h("td", {}, h("strong", {}, "Total")), h("td", {}, h("strong", {}, fmtInt(entries.length))), h("td", { class: "mono" }, h("strong", {}, fmtBytes(total)))),
      ),
    ));
  }

  function setProgress(p, text) {
    progress.hidden = false;
    fill.style.width = `${Math.round(p * 100)}%`;
    msg.textContent = text;
  }

  function showResult(r) {
    result.hidden = false;
    result.classList.remove("error");
    result.replaceChildren(
      h("strong", {}, `${fmtInt(r.events)} evento(s) de ${fmtInt(r.parsed)} arquivo(s) em ${r.seconds}s`),
      h("div", { class: "muted" }, `Dispositivos: ${r.devices.join(", ") || "—"} · ignorados: ${fmtInt(r.skipped)} · alertas: ${fmtInt(r.alerts)}`),
      h("div", { class: "mono muted" }, `Manifesto de custódia (SHA-256): ${r.manifest_sha256}`),
    );
  }

  function showError(text) {
    result.hidden = false;
    result.classList.add("error");
    result.replaceChildren(h("strong", {}, "Falha na ingestão: "), text);
  }

  async function poll(jobId) {
    for (;;) {
      const job = await api.job(jobId);
      setProgress(0.3 + 0.7 * job.progress, job.message);
      if (job.state === "concluido") return job.result;
      if (job.state === "erro") throw new Error(job.error || "erro desconhecido");
      await new Promise((r) => setTimeout(r, 500));
    }
  }

  async function start() {
    if (!store.caseId) {
      dlg.close();
      toast("Crie um caso antes de ingerir evidências.");
      store.openNewCase();
      return;
    }
    busy = true;
    renderList();
    result.hidden = true;
    try {
      setProgress(0, "Enviando arquivos ao servidor local…");
      const job = await api.upload(store.caseId, entries, (p) => setProgress(0.3 * p, `Enviando… ${Math.round(p * 100)}%`));
      const summary = await poll(job.id);
      showResult(summary);
      entries = [];
      store.emit("data");
      toast(`Ingestão concluída: ${fmtInt(summary.events)} evento(s).`);
    } catch (err) {
      showError(err.message);
    } finally {
      busy = false;
      renderList();
    }
  }

  zone.addEventListener("dragover", (e) => {
    e.preventDefault();
    zone.classList.add("over");
  });
  zone.addEventListener("dragleave", () => zone.classList.remove("over"));
  zone.addEventListener("drop", async (e) => {
    e.preventDefault();
    zone.classList.remove("over");
    const roots = [...e.dataTransfer.items].map((it) => it.webkitGetAsEntry?.()).filter(Boolean);
    const out = [];
    if (roots.length) for (const r of roots) await walk(r, "", out);
    else for (const f of e.dataTransfer.files) out.push({ file: f, path: f.name });
    add(out);
  });
  $("#pick-files").addEventListener("change", (e) => {
    add([...e.target.files].map((f) => ({ file: f, path: f.name })));
    e.target.value = "";
  });
  $("#pick-folder").addEventListener("change", (e) => {
    add([...e.target.files].map((f) => ({ file: f, path: f.webkitRelativePath || f.name })));
    e.target.value = "";
  });
  $("#ingest-clear").addEventListener("click", () => {
    if (busy) return;
    entries = [];
    result.hidden = true;
    progress.hidden = true;
    renderList();
  });
  startBtn.addEventListener("click", start);
  dlg.addEventListener("cancel", (e) => busy && e.preventDefault());

  store.on("open-ingest", () => {
    if (!busy) {
      progress.hidden = true;
      result.hidden = true;
    }
    renderList();
    dlg.showModal();
  });

  window.addEventListener("dragover", (e) => {
    if (!e.dataTransfer?.types.includes("Files")) return;
    e.preventDefault();
    if (!dlg.open && !document.querySelector("dialog[open]")) store.emit("open-ingest");
  });
  window.addEventListener("drop", (e) => e.preventDefault());
}
