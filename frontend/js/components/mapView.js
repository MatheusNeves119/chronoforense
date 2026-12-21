import { api } from "../api.js";
import { deviceColor, fmtInt, h, toast } from "../formatters.js";

const $ = (sel) => document.querySelector(sel);
const SVG = "http://www.w3.org/2000/svg";
const LEAFLET = {
  css: "https://unpkg.com/leaflet@1.9.4/dist/leaflet.css",
  cssSri: "sha256-p4NxAoJBhIIN+hmNHrzRCf9tD/miZyoHS5obTRR9BMY=",
  js: "https://unpkg.com/leaflet@1.9.4/dist/leaflet.js",
  jsSri: "sha256-20nQCchB9co0qIjJZRGuk2/Z9VM+kNiyxNV1lvTlZBo=",
  tiles: "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
};

function s(tag, attrs = {}, ...children) {
  const node = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  node.append(...children);
  return node;
}

function byDevice(points) {
  const groups = new Map();
  for (const p of points) {
    if (!groups.has(p.device_id)) groups.set(p.device_id, { name: p.device, points: [] });
    groups.get(p.device_id).points.push(p);
  }
  return groups;
}

/** Croqui offline: projeção equirretangular corrigida pela latitude média. Nenhuma requisição externa. */
function offlineSketch(points, onPick) {
  const W = 640;
  const H = 440;
  const pad = 28;
  const lats = points.map((p) => p.lat);
  const lons = points.map((p) => p.lon);
  let [minLat, maxLat, minLon, maxLon] = [Math.min(...lats), Math.max(...lats), Math.min(...lons), Math.max(...lons)];
  const k = Math.cos(((minLat + maxLat) / 2) * Math.PI / 180) || 1;
  const spanX = Math.max((maxLon - minLon) * k, 0.002);
  const spanY = Math.max(maxLat - minLat, 0.002);
  const scale = Math.min((W - 2 * pad) / spanX, (H - 2 * pad) / spanY);
  const cx = (minLon + maxLon) / 2;
  const cy = (minLat + maxLat) / 2;
  const x = (lon) => W / 2 + (lon - cx) * k * scale;
  const y = (lat) => H / 2 - (lat - cy) * scale;
  [minLat, maxLat, minLon, maxLon] = [cy - (H / 2) / scale, cy + (H / 2) / scale, cx - (W / 2) / (k * scale), cx + (W / 2) / (k * scale)];

  const svg = s("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Croqui das posições" });
  const grid = s("g", { class: "grid" });
  for (let i = 1; i < 5; i++) {
    const gx = (W * i) / 5;
    const gy = (H * i) / 5;
    grid.append(s("line", { x1: gx, y1: 0, x2: gx, y2: H }), s("line", { x1: 0, y1: gy, x2: W, y2: gy }));
  }
  svg.append(grid);
  svg.append(
    s("text", { x: 6, y: 14 }, `${maxLat.toFixed(4)}`),
    s("text", { x: 6, y: H - 6 }, `${minLat.toFixed(4)}  ·  ${minLon.toFixed(4)}`),
    s("text", { x: W - 6, y: H - 6, "text-anchor": "end" }, `${maxLon.toFixed(4)}`),
  );
  for (const [id, g] of byDevice(points)) {
    const color = deviceColor(id);
    if (g.points.length > 1) {
      svg.append(s("polyline", { class: "trail", stroke: color, points: g.points.map((p) => `${x(p.lon).toFixed(1)},${y(p.lat).toFixed(1)}`).join(" ") }));
    }
    for (const p of g.points) {
      const c = s("circle", { class: "pt", cx: x(p.lon).toFixed(1), cy: y(p.lat).toFixed(1), r: 4, fill: color },
        s("title", {}, `${p.ts_local} · ${p.device}\n${p.lat}, ${p.lon}\n${p.translation}`));
      c.addEventListener("click", () => onPick(p));
      svg.append(c);
    }
  }
  return svg;
}

let leafletPromise = null;
function loadLeaflet() {
  if (window.L) return Promise.resolve(window.L);
  leafletPromise ??= new Promise((resolve, reject) => {
    document.head.append(h("link", { rel: "stylesheet", href: LEAFLET.css, integrity: LEAFLET.cssSri, crossorigin: "" }));
    const script = h("script", { src: LEAFLET.js, integrity: LEAFLET.jsSri, crossorigin: "" });
    script.addEventListener("load", () => resolve(window.L));
    script.addEventListener("error", () => {
      leafletPromise = null;
      reject(new Error("não foi possível carregar o Leaflet (sem internet?)"));
    });
    document.head.append(script);
  });
  return leafletPromise;
}

export function initMapView(store) {
  const dlg = $("#dlg-map");
  const offline = $("#map-offline");
  const online = $("#map-online");
  const tableHost = $("#map-table");
  const onlineBtn = $("#map-online-btn");
  let points = [];
  let map = null;

  const pick = (p) => {
    dlg.close();
    store.goto(p.id);
  };

  const dot = (deviceId) => {
    const el = h("span", { class: "dev-dot" });
    el.style.background = deviceColor(deviceId);
    return el;
  };

  function renderTable() {
    tableHost.replaceChildren(h("table", { class: "table" },
      h("thead", {}, h("tr", {}, h("th", {}, "Data/hora"), h("th", {}, "Dispositivo"), h("th", {}, "Lat, Lon"))),
      h("tbody", {}, ...points.map((p) => {
        const tr = h("tr", { class: "click", title: `${p.translation}\n(clique para ir ao evento)` },
          h("td", { class: "mono" }, p.ts_local.slice(0, 19)),
          h("td", {}, dot(p.device_id), p.device),
          h("td", { class: "mono" }, `${p.lat.toFixed(5)}, ${p.lon.toFixed(5)}`),
        );
        tr.addEventListener("click", () => pick(p));
        return tr;
      })),
    ));
  }

  async function showOnline() {
    const ok = confirm(
      "O mapa online baixa imagens do OpenStreetMap (tile.openstreetmap.org) e da biblioteca Leaflet (unpkg.com).\n\n" +
      "Essas requisições revelam a terceiros a região geográfica investigada e o seu endereço IP.\n\nDeseja continuar?",
    );
    if (!ok) return;
    try {
      const L = await loadLeaflet();
      offline.hidden = true;
      online.hidden = false;
      map?.remove();
      map = L.map(online, { preferCanvas: true });
      L.tileLayer(LEAFLET.tiles, { maxZoom: 19, attribution: "© colaboradores do OpenStreetMap" }).addTo(map);
      const bounds = [];
      for (const [id, g] of byDevice(points)) {
        const color = deviceColor(id);
        const latlngs = g.points.map((p) => [p.lat, p.lon]);
        bounds.push(...latlngs);
        if (latlngs.length > 1) L.polyline(latlngs, { color, weight: 2, opacity: 0.7 }).addTo(map);
        for (const p of g.points) {
          L.circleMarker([p.lat, p.lon], { radius: 5, color: "#0A0A0B", weight: 1, fillColor: color, fillOpacity: 0.95 })
            .bindTooltip(`${p.ts_local} · ${p.device}`)
            .on("click", () => pick(p))
            .addTo(map);
        }
      }
      map.fitBounds(bounds, { padding: [24, 24], maxZoom: 17 });
      setTimeout(() => map.invalidateSize(), 50);
      onlineBtn.disabled = true;
      $("#map-hint").textContent = "Mapa online ativo: as imagens de fundo vêm do OpenStreetMap.";
    } catch (err) {
      toast(`${err.message}. Mantida a visualização offline.`, { error: true });
    }
  }

  async function open() {
    points = await api.geo(store.caseId, store.params());
    map?.remove();
    map = null;
    online.hidden = true;
    offline.hidden = false;
    onlineBtn.disabled = !points.length;
    $("#map-hint").textContent = "Visualização offline: nenhuma requisição externa. O mapa online baixa imagens do OpenStreetMap e revela a região investigada a terceiros.";
    $("#map-count").textContent = points.length ? `${fmtInt(points.length)} posição(ões) no filtro atual` : "";
    offline.replaceChildren(points.length
      ? offlineSketch(points, pick)
      : h("div", { class: "map-empty" }, "Nenhum evento com coordenadas GNSS no filtro atual."));
    renderTable();
    dlg.showModal();
  }

  onlineBtn.addEventListener("click", showOnline);
  dlg.addEventListener("close", () => {
    map?.remove();
    map = null;
  });
  store.on("open-map", open);
}
