const BASE = "/api";

export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

function query(params = {}) {
  const usp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v == null || v === "" || v === false || (Array.isArray(v) && !v.length)) continue;
    usp.set(k, Array.isArray(v) ? v.join(",") : String(v));
  }
  const s = usp.toString();
  return s ? `?${s}` : "";
}

async function detail(res) {
  try {
    const body = await res.json();
    if (typeof body.detail === "string") return body.detail;
    if (Array.isArray(body.detail)) return body.detail.map((d) => d.msg).join("; ");
  } catch {
    /* corpo não-JSON */
  }
  return `${res.status} ${res.statusText}`;
}

async function request(method, path, { params, body } = {}) {
  const init = { method, headers: { Accept: "application/json" } };
  if (body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  const res = await fetch(BASE + path + query(params), init);
  if (!res.ok) throw new ApiError(res.status, await detail(res));
  return res.status === 204 ? null : res.json();
}

const get = (path, params) => request("GET", path, { params });

export const api = {
  meta: () => get("/meta"),
  cases: () => get("/cases"),
  createCase: (body) => request("POST", "/cases", { body }),
  caseSummary: (id, tz) => get(`/cases/${id}`, { tz }),
  patchCase: (id, body) => request("PATCH", `/cases/${id}`, { body }),
  deleteCase: (id) => request("DELETE", `/cases/${id}`),
  patchDevice: (caseId, deviceId, sourceTz) =>
    request("PATCH", `/cases/${caseId}/devices/${deviceId}`, { body: { source_tz: sourceTz || null } }),
  tree: (id) => get(`/cases/${id}/tree`),
  alerts: (id) => get(`/cases/${id}/alerts`),
  sources: (id) => get(`/cases/${id}/sources`),
  facts: (id, deviceId) => get(`/cases/${id}/facts`, { device_id: deviceId }),
  events: (id, params) => get(`/cases/${id}/events`, params),
  position: (id, eventId, params) => get(`/cases/${id}/events/position`, { ...params, event_id: eventId }),
  histogram: (id, params) => get(`/cases/${id}/histogram`, params),
  event: (eventId, tz, context = 8) => get(`/events/${eventId}`, { tz, context }),
  neighbors: (eventId, tz, minutes) => get(`/events/${eventId}/neighbors`, { tz, minutes }),
  geo: (id, params) => get(`/cases/${id}/geo`, params),
  links: (id, tz, window) => get(`/cases/${id}/links`, { tz, window }),
  bookmarks: (id, tz) => get(`/cases/${id}/bookmarks`, { tz }),
  addBookmark: (id, eventId, label = "", note = "") =>
    request("POST", `/cases/${id}/bookmarks`, { body: { event_id: eventId, label, note } }),
  patchBookmark: (bookmarkId, body) => request("PATCH", `/bookmarks/${bookmarkId}`, { body }),
  deleteBookmark: (bookmarkId) => request("DELETE", `/bookmarks/${bookmarkId}`),
  job: (jobId) => get(`/jobs/${jobId}`),
  manifestUrl: (caseId, ingestId) => `${BASE}/cases/${caseId}/manifests/${ingestId}`,

  /** Envia arquivos (com caminhos relativos) por XHR para acompanhar o progresso do upload. */
  upload(caseId, entries, onProgress) {
    const form = new FormData();
    for (const { file, path } of entries) {
      form.append("files", file, file.name);
      form.append("paths", path);
    }
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("POST", `${BASE}/cases/${caseId}/ingest`);
      xhr.responseType = "json";
      xhr.upload.onprogress = (e) => e.lengthComputable && onProgress?.(e.loaded / e.total);
      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) resolve(xhr.response);
        else reject(new ApiError(xhr.status, xhr.response?.detail || `${xhr.status} ${xhr.statusText}`));
      };
      xhr.onerror = () => reject(new ApiError(0, "falha de rede no envio"));
      xhr.send(form);
    });
  },

  /** Baixa um arquivo exportado e devolve o SHA-256 informado pelo servidor. */
  async download(path, params) {
    const res = await fetch(BASE + path + query(params));
    if (!res.ok) throw new ApiError(res.status, await detail(res));
    const blob = await res.blob();
    const disposition = res.headers.get("Content-Disposition") || "";
    const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(disposition);
    const name = match ? decodeURIComponent(match[1]) : path.split("/").pop();
    const url = URL.createObjectURL(blob);
    const a = Object.assign(document.createElement("a"), { href: url, download: name });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
    return { name, sha256: res.headers.get("X-Content-SHA256"), rows: res.headers.get("X-Rows") };
  },
};
