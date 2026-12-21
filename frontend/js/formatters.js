const NUM = new Intl.NumberFormat("pt-BR");

export const fmtInt = (n) => NUM.format(n ?? 0);

export function fmtBytes(n) {
  if (!n) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  const i = Math.min(units.length - 1, Math.floor(Math.log(n) / Math.log(1024)));
  return `${(n / 1024 ** i).toLocaleString("pt-BR", { maximumFractionDigits: i ? 1 : 0 })} ${units[i]}`;
}

export function fmtDelta(ms) {
  const sign = ms < 0 ? "−" : "+";
  let s = Math.abs(ms) / 1000;
  if (s < 60) return `${sign}${s.toFixed(s < 10 ? 3 : 1)} s`;
  const m = Math.floor(s / 60);
  s = Math.round(s % 60);
  if (m < 60) return `${sign}${m} min ${String(s).padStart(2, "0")} s`;
  return `${sign}${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min`;
}

export function fmtDuration(ms) {
  const d = Math.floor(ms / 86_400_000);
  const h = Math.floor((ms % 86_400_000) / 3_600_000);
  const m = Math.floor((ms % 3_600_000) / 60_000);
  if (d) return `${d} d ${h} h`;
  if (h) return `${h} h ${m} min`;
  if (m) return `${m} min`;
  return `${Math.max(1, Math.round(ms / 1000))} s`;
}

const PARTS_FMT = new Map();

function wallParts(ms, tz) {
  let fmt = PARTS_FMT.get(tz);
  if (!fmt) {
    fmt = new Intl.DateTimeFormat("en-CA", {
      timeZone: tz, hourCycle: "h23", year: "numeric", month: "2-digit", day: "2-digit",
      hour: "2-digit", minute: "2-digit", second: "2-digit",
    });
    PARTS_FMT.set(tz, fmt);
  }
  return Object.fromEntries(fmt.formatToParts(new Date(ms)).map((p) => [p.type, p.value]));
}

function offsetMs(ms, tz) {
  const p = wallParts(ms, tz);
  return Date.UTC(+p.year, p.month - 1, +p.day, +p.hour, +p.minute, +p.second) - Math.floor(ms / 1000) * 1000;
}

/** Instante UTC (ms) -> "AAAA-MM-DDTHH:MM:SS" no fuso informado, para inputs datetime-local. */
export function toLocalInput(ms, tz) {
  const p = wallParts(ms, tz);
  return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}:${p.second}`;
}

/** Valor de input datetime-local interpretado no fuso informado -> instante UTC (ms). */
export function localInputToMs(text, tz) {
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?/.exec(text || "");
  if (!m) return null;
  const wall = Date.UTC(+m[1], m[2] - 1, +m[3], +m[4], +m[5], +(m[6] || 0));
  const first = wall - offsetMs(wall, tz);
  return wall - offsetMs(first, tz);
}

/** Mesmo formato da tabela (AAAA-MM-DD HH:MM:SS), sem milissegundos. */
export const fmtInstant = (ms, tz) => toLocalInput(ms, tz).replace("T", " ");

const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ESC[c]);

/** Escapa o texto e destaca os termos de busca (case/acentos-insensível no básico). */
export function highlight(text, terms) {
  const safe = esc(text);
  if (!terms?.length) return safe;
  const pattern = terms.map((t) => esc(t).replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|");
  return safe.replace(new RegExp(`(${pattern})`, "gi"), "<mark>$1</mark>");
}

export function searchTerms(q) {
  return (q || "").split(/\s+/).map((t) => t.replace(/[^\p{L}\p{N}:._-]/gu, "")).filter((t) => t.length > 1);
}

/** Cria elemento: h("div", {class: "x", onclick}, ...filhos). Nunca usa style inline (CSP). */
export function h(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2), v);
    else if (k === "class") node.className = v;
    else if (k === "html") node.innerHTML = v;
    else if (k === "dataset") Object.assign(node.dataset, v);
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c == null || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}

export function debounce(fn, wait = 250) {
  let t;
  return (...args) => {
    clearTimeout(t);
    t = setTimeout(() => fn(...args), wait);
  };
}

const DEVICE_COLORS = ["#F2C900", "#93C5FD", "#86EFAC", "#F9A8D4", "#FDBA74", "#C4B5FD", "#67E8F9", "#FCA5A5"];
export const deviceColor = (id) => DEVICE_COLORS[(Number(id) || 0) % DEVICE_COLORS.length];

export function toast(message, { error = false, timeout = 5000 } = {}) {
  const node = h("div", { class: `toast${error ? " error" : ""}`, role: error ? "alert" : "status" }, message);
  document.body.append(node);
  setTimeout(() => node.remove(), timeout);
}

export function strengthBadge(s) {
  return h("span", { class: `badge ${s.toLowerCase()}` }, s);
}
