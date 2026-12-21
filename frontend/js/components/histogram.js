import { api } from "../api.js";
import { fmtDuration, fmtInstant, fmtInt } from "../formatters.js";

const $ = (sel) => document.querySelector(sel);
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

export function initHistogram(store) {
  const wrap = $("#histogram");
  const canvas = $("#histo-canvas");
  const tip = $("#histo-tip");
  const ctx = canvas.getContext("2d");
  let data = null;
  let drag = null;
  let generation = 0;

  const geometry = () => {
    const w = canvas.clientWidth;
    const hgt = canvas.clientHeight;
    const n = data?.bins.length || 1;
    return { w, hgt, n, bw: w / n, top: 4, bottom: hgt - 14 };
  };

  function draw() {
    const dpr = window.devicePixelRatio || 1;
    const { w, hgt, bw, top, bottom } = geometry();
    canvas.width = Math.max(1, Math.round(w * dpr));
    canvas.height = Math.max(1, Math.round(hgt * dpr));
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, hgt);
    ctx.strokeStyle = css("--line");
    ctx.beginPath();
    ctx.moveTo(0, bottom + 0.5);
    ctx.lineTo(w, bottom + 0.5);
    ctx.stroke();
    if (!data?.bins.length) {
      ctx.fillStyle = css("--faint");
      ctx.font = `12px ${css("--font")}`;
      ctx.fillText(store.caseId ? "Sem eventos no filtro atual." : "Nenhum caso aberto.", 8, bottom / 2 + 4);
      return;
    }
    const max = Math.max(1, ...data.bins.map((b) => b.user + b.system));
    const scale = (bottom - top) / Math.sqrt(max);
    const gap = bw > 4 ? 1 : 0;
    const userColor = css("--acc");
    const sysColor = css("--sys-bar");
    data.bins.forEach((b, i) => {
      const total = b.user + b.system;
      if (!total) return;
      const x = i * bw;
      const hTotal = Math.max(1, Math.sqrt(total) * scale);
      const hUser = b.user ? Math.max(1, hTotal * (b.user / total)) : 0;
      ctx.fillStyle = sysColor;
      ctx.fillRect(x, bottom - hTotal, Math.max(1, bw - gap), hTotal - hUser);
      if (hUser) {
        ctx.fillStyle = userColor;
        ctx.fillRect(x, bottom - hUser, Math.max(1, bw - gap), hUser);
      }
    });
    ctx.fillStyle = css("--mut");
    ctx.font = `10.5px ${css("--mono")}`;
    ctx.textBaseline = "alphabetic";
    const label = (ms, x, align) => {
      ctx.textAlign = align;
      ctx.fillText(fmtInstant(ms, store.tz), x, hgt - 2);
    };
    label(data.start, 0, "left");
    label(data.end, w, "right");
    if (w > 520) label(data.start + (data.end - data.start) / 2, w / 2, "center");
    if (drag && Math.abs(drag.x1 - drag.x0) > 3) {
      ctx.fillStyle = css("--hl");
      const [a, b] = [Math.min(drag.x0, drag.x1), Math.max(drag.x0, drag.x1)];
      ctx.fillRect(a, top, b - a, bottom - top);
    }
  }

  async function load() {
    const gen = ++generation;
    if (!store.caseId) {
      data = null;
      draw();
      return;
    }
    const bins = Math.max(20, Math.min(400, Math.floor(canvas.clientWidth / 6)));
    const res = await api.histogram(store.caseId, store.params({ bins }));
    if (gen !== generation) return;
    data = res.start == null ? null : res;
    $("#histo-range").textContent = data
      ? `${res.start_local} → ${res.end_local} · intervalo de ${fmtDuration(res.end - res.start + 1)} · barra = ${fmtDuration(res.width)}`
      : "";
    $("#histo-reset").hidden = store.filter.startMs == null && store.filter.endMs == null;
    draw();
  }

  const binAt = (x) => {
    const { bw, n } = geometry();
    return Math.min(n - 1, Math.max(0, Math.floor(x / bw)));
  };
  const localX = (e) => e.clientX - canvas.getBoundingClientRect().left;

  canvas.addEventListener("pointerdown", (e) => {
    if (!data) return;
    canvas.setPointerCapture(e.pointerId);
    drag = { x0: localX(e), x1: localX(e) };
  });
  canvas.addEventListener("pointermove", (e) => {
    if (!data) return;
    const x = localX(e);
    if (drag) {
      drag.x1 = x;
      draw();
    }
    const i = binAt(x);
    const b = data.bins[i];
    tip.hidden = false;
    tip.textContent = `${fmtInstant(b.start, store.tz)} – ${fmtInstant(b.end, store.tz)} · ${fmtInt(b.user)} usuário · ${fmtInt(b.system)} sistema`;
    const left = Math.min(Math.max(0, x - tip.offsetWidth / 2), canvas.clientWidth - tip.offsetWidth) + 12;
    tip.style.left = `${left}px`;
  });
  canvas.addEventListener("pointerleave", () => { tip.hidden = true; });
  canvas.addEventListener("pointerup", (e) => {
    if (!drag || !data) return;
    const { x0 } = drag;
    const x1 = localX(e);
    drag = null;
    if (Math.abs(x1 - x0) > 3) {
      const a = data.bins[binAt(Math.min(x0, x1))];
      const b = data.bins[binAt(Math.max(x0, x1))];
      store.setFilter({ startMs: a.start, endMs: b.end });
      return;
    }
    draw();
    const i = binAt(x1);
    if (!(data.bins[i].user + data.bins[i].system)) return;
    const before = data.bins.slice(0, i).reduce((s, b) => s + b.user + b.system, 0);
    store.table.jumpToChronoIndex(before);
  });

  $("#histo-reset").addEventListener("click", () => store.setFilter({ startMs: null, endMs: null }));

  let resizeTimer;
  window.addEventListener("resize", () => {
    draw();
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(load, 300);
  });
  for (const type of ["case", "filter", "tz", "data"]) store.on(type, load);
}
