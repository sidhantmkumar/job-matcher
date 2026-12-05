// Talking to the API. The UI is served from the same origin and nginx forwards /api/* to the
// FastAPI service, so there's no CORS to configure and the token never goes to another host.
//
// The login token is kept in sessionStorage: it is gone when the tab closes, and it is not
// sent automatically like a cookie (so no CSRF). Trade-off: any script on the page could read
// it, which is why the page allows no inline or third-party scripts (see the CSP in nginx.conf).

const API = "/api";
const KEY = "jobmatcher.session";

export const session = {
  get() {
    try { return JSON.parse(sessionStorage.getItem(KEY)); } catch { return null; }
  },
  set(token, user) { sessionStorage.setItem(KEY, JSON.stringify({ token, user })); },
  clear() { sessionStorage.removeItem(KEY); },
  get user() { return this.get()?.user || null; },
  get isStaff() { return ["admin", "recruiter"].includes(this.user?.role); },
  get isAdmin() { return this.user?.role === "admin"; },
};

export class ApiError extends Error {
  constructor(status, message, detail) { super(message); this.status = status; this.detail = detail; }
}

/** Turn FastAPI's error bodies into one readable sentence. */
function errorMessage(status, body) {
  const detail = body?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {  // validation errors: [{loc: [...], msg: "..."}]
    return detail.map((d) => `${(d.loc || []).filter((x) => x !== "body").join(".")}: ${d.msg}`).join("; ");
  }
  if (detail?.message) return detail.message;
  return `Request failed (HTTP ${status})`;
}

function buildUrl(path, query) {
  const url = new URL(API + path, location.origin);
  for (const [key, value] of Object.entries(query || {})) {
    if (value === undefined || value === null || value === "") continue;
    for (const v of Array.isArray(value) ? value : [value]) url.searchParams.append(key, v);
  }
  return url;
}

async function send(method, path, { query, json, form, body } = {}) {
  const headers = {};
  const token = session.get()?.token;
  if (token) headers.Authorization = `Bearer ${token}`;
  if (json !== undefined) { headers["Content-Type"] = "application/json"; body = JSON.stringify(json); }
  if (form !== undefined) body = new URLSearchParams(form);

  const response = await fetch(buildUrl(path, query), { method, headers, body });
  if (response.status === 401 && token) {  // expired or revoked: back to the login page
    session.clear();
    location.hash = "#/login";
  }
  if (!response.ok) {
    let data = null;
    try { data = await response.json(); } catch { /* not JSON */ }
    throw new ApiError(response.status, errorMessage(response.status, data), data?.detail);
  }
  return response;
}

export const api = {
  get: async (path, query) => (await send("GET", path, { query })).json(),
  post: async (path, json, query) => (await send("POST", path, { json, query })).json(),
  del: async (path) => (await send("DELETE", path)).json(),
  postForm: async (path, form) => (await send("POST", path, { form })).json(),
  upload: async (path, formData) => (await send("POST", path, { body: formData })).json(),

  /** Exports need the token, so a plain <a href> won't do: fetch the file, then "click" a blob link. */
  async download(path, query) {
    const response = await send("GET", path, { query });
    const disposition = response.headers.get("Content-Disposition") || "";
    const name = /filename="([^"]+)"/.exec(disposition)?.[1] || "export";
    const url = URL.createObjectURL(await response.blob());
    const a = Object.assign(document.createElement("a"), { href: url, download: name });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    return name;
  },
};
