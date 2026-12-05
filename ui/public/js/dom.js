// Tiny helpers for building the page.
//
// SECURITY: job text comes from crawled websites and candidate data comes from uploaded PDFs,
// so ALL of it is untrusted. We never put data into innerHTML. h() sets text with
// textContent, so "<script>" in a job title is shown as text, not run (no XSS).

/** h("a", {href: "#/jobs", class: "btn"}, "Jobs", child, ...) -> a DOM element. */
export function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key.startsWith("on")) el.addEventListener(key.slice(2), value);  // onclick -> click
    else if (key === "class") el.className = value;
    else if (key === "value") el.value = value;
    else if (key === "checked") el.checked = Boolean(value);
    else el.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    el.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return el;
}

/** Replace everything inside `parent`. */
export function mount(parent, ...children) {
  parent.replaceChildren(...children.flat(Infinity).filter((c) => c !== null && c !== undefined && c !== false));
}

/** Only http(s) links are clickable: a scraped "javascript:..." apply URL becomes plain text. */
export function safeLink(url, text) {
  try {
    const parsed = new URL(url);
    if (parsed.protocol === "http:" || parsed.protocol === "https:") {
      return h("a", { href: parsed.href, target: "_blank", rel: "noopener noreferrer" }, text || url);
    }
  } catch { /* not a URL */ }
  return h("span", {}, text || url || "");
}

let toastTimer;
export function toast(message, kind = "info") {
  const box = document.getElementById("toast");
  box.className = `show ${kind}`;
  box.textContent = message;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (box.className = ""), kind === "error" ? 6000 : 3000);
}

export function fmtDate(value) {
  if (!value) return "";
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? String(value) : d.toLocaleString();
}

export function fmtSalary(job) {
  if (job.salary_min == null && job.salary_max == null) return "";
  const n = (x) => (x == null ? "?" : Number(x).toLocaleString());
  const range = job.salary_min === job.salary_max ? n(job.salary_min) : `${n(job.salary_min)}–${n(job.salary_max)}`;
  return `${job.salary_currency || ""} ${range}${job.salary_period ? " / " + job.salary_period : ""}`.trim();
}

export function chips(items, kind = "") {
  return h("span", { class: "chips" }, (items || []).map((s) => h("span", { class: `chip ${kind}` }, s)));
}

/** A coloured score badge: green >= 75, amber >= 50, grey below. */
export function scoreBadge(score, previous) {
  const cls = score >= 75 ? "good" : score >= 50 ? "ok" : "low";
  const badge = h("span", { class: `score ${cls}` }, Number(score).toFixed(1));
  if (previous == null || previous === score) return badge;
  const up = score > previous;
  return h("span", { class: "score-wrap" }, badge,
    h("span", { class: `delta ${up ? "up" : "down"}`, title: "Change since the last resume/job update" },
      `${up ? "▲" : "▼"} from ${Number(previous).toFixed(1)}`));
}

/** Small debounce for search boxes and sliders. */
export function debounce(fn, ms = 300) {
  let t;
  return (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), ms); };
}
