// Background tasks: start a crawl or a re-match, list tasks, and watch one live (progress + logs).
//
// Live updates are plain polling (decision 2.12): the list refreshes every 2 s while something is
// queued or running; a task page asks for new log lines only (?after_id=<last seen>) every second.
import { api, session } from "../api.js";
import { fmtDate, h, mount, toast } from "../dom.js";
import { progressBar, statusBadge } from "../components.js";

const ACTIVE = ["queued", "running"];

// Suggested seeds. Inside docker compose the worker reaches DevBoard as http://mock-site/;
// when running locally without Docker it is http://localhost:8080/.
const SEEDS = {
  fake_python_jobs: "https://realpython.github.io/fake-jobs/",
  devboard: "http://mock-site/",
};

function taskSummary(t) {
  const p = t.params || {};
  if (t.type === "crawl") return p.seed_url;
  if (t.type === "resume") return `${(p.files || []).length} file(s)`;
  if (t.type === "match") {
    const parts = [];
    if (p.candidate_ids) parts.push(`${p.candidate_ids.length} candidate(s)`);
    if (p.job_ids) parts.push(`${p.job_ids.length} job(s)`);
    return (parts.join(" × ") || "everything") + (p.reason ? ` — ${p.reason}` : "");
  }
  return "";
}

function crawlForm(onCreated) {
  const extractor = h("select", {}, h("option", { value: "" }, "Loading…"));
  const seed = h("input", { type: "url", required: true, placeholder: "https://..." });
  const depth = h("input", { type: "number", min: 0, max: 10, value: 2 });
  const pages = h("input", { type: "number", min: 1, max: 5000, value: 30 });
  const browser = h("select", {},
    h("option", { value: "" }, "Auto (HTTP first, browser if needed)"),
    h("option", { value: "true" }, "Always headless browser"),
    h("option", { value: "false" }, "Never (HTTP only)"));
  const button = h("button", { type: "submit" }, "Start crawl");

  api.get("/tasks/crawl/extractors").then((list) => {
    mount(extractor, list.map((e) => h("option", { value: e.name },
      `${e.name}${e.needs_browser ? " (JavaScript site)" : ""} — ${e.domains.join(", ")}`)));
    seed.value = SEEDS[extractor.value] || "";
  });
  extractor.addEventListener("change", () => { seed.value = SEEDS[extractor.value] || ""; });

  async function onsubmit(event) {
    event.preventDefault();
    button.disabled = true;
    try {
      const task = await api.post("/tasks/crawl", {
        seed_url: seed.value, extractor: extractor.value || null,
        max_depth: Number(depth.value), max_pages: Number(pages.value),
        use_browser: browser.value === "" ? null : browser.value === "true",
      });
      toast("Crawl queued");
      onCreated(task);
    } catch (err) { toast(err.message, "error"); }
    button.disabled = false;
  }

  return h("form", { class: "card", onsubmit },
    h("h2", {}, "Start a crawl"),
    h("div", { class: "grid" },
      h("label", {}, "Site (extractor)", extractor),
      h("label", { class: "wide" }, "Start URL", seed),
      h("label", {}, "Max depth", depth),
      h("label", {}, "Max pages", pages),
      h("label", {}, "Headless browser", browser)),
    h("p", { class: "muted small" }, "Without Docker, DevBoard runs at http://localhost:8080/. Only domains on the server allow-list can be crawled."),
    button);
}

export async function tasksPage(root) {
  const filters = { type: "", status: "" };
  const list = h("div");
  let timer = null;
  let stopped = false;

  const select = (key, options) => h("select", {
    onchange: (e) => { filters[key] = e.target.value; refresh(); },
  }, h("option", { value: "" }, `All ${key === "type" ? "types" : "statuses"}`), options.map((o) => h("option", { value: o }, o)));

  async function refresh() {
    clearTimeout(timer);
    try {
      const page = await api.get("/tasks", { ...filters, limit: 50 });
      mount(list, page.items.length ? h("table", {},
        h("thead", {}, h("tr", {}, ["Type", "Status", "Progress", "What", "Created", "Finished"].map((t) => h("th", {}, t)))),
        h("tbody", {}, page.items.map((t) => h("tr", { class: "clickable", onclick: () => (location.hash = `#/tasks/${t.id}`) },
          h("td", {}, h("a", { href: `#/tasks/${t.id}` }, t.type)),
          h("td", {}, statusBadge(t.status)),
          h("td", {}, progressBar(t.progress_done, t.progress_total)),
          h("td", { class: "truncate" }, taskSummary(t)),
          h("td", { class: "small" }, fmtDate(t.created_at)),
          h("td", { class: "small" }, fmtDate(t.finished_at)))))) : h("p", { class: "muted" }, "No tasks yet."));
      // Keep polling only while something is still happening.
      if (!stopped && page.items.some((t) => ACTIVE.includes(t.status))) timer = setTimeout(refresh, 2000);
    } catch (err) { toast(err.message, "error"); }
  }

  const rematch = h("button", { class: "secondary", onclick: async () => {
    try {
      const task = await api.post("/tasks/match", { reason: "re-match all (UI)" });
      toast("Re-match of everything queued");
      location.hash = `#/tasks/${task.id}`;
    } catch (err) { toast(err.message, "error"); }
  } }, "Re-match all candidates × jobs");

  mount(root,
    h("h1", {}, "Tasks"),
    crawlForm((task) => (location.hash = `#/tasks/${task.id}`)),
    h("div", { class: "card" },
      h("div", { class: "toolbar" }, h("h2", {}, "Recent tasks"), select("type", ["crawl", "resume", "match"]),
        select("status", ["queued", "running", "completed", "failed", "cancelled"]),
        h("button", { class: "secondary", onclick: refresh }, "Refresh"), rematch),
      list));
  await refresh();
  return () => { stopped = true; clearTimeout(timer); };
}

// ------------------------------------------------------------------ one task
function resultView(task) {
  const r = task.result || {};
  if (!Object.keys(r).length) return null;
  const numbers = Object.entries(r).filter(([, v]) => typeof v === "number");
  const blocks = [h("div", { class: "kv" }, numbers.map(([k, v]) => h("div", {}, h("span", {}, k.replaceAll("_", " ")), h("strong", {}, v))))];
  if (r.match_task_id) {
    blocks.push(h("p", {}, "Scores are being updated in ", h("a", { href: `#/tasks/${r.match_task_id}` }, "this match task"), "."));
  }
  if (r.errors && Object.keys(r.errors).length) {
    blocks.push(h("p", {}, h("strong", {}, "Errors: "), Object.entries(r.errors).map(([k, v]) => `${k} × ${v}`).join(", ")));
  }
  if (Array.isArray(r.files)) {  // resume task: one line per file
    blocks.push(h("table", {}, h("tbody", {}, r.files.map((f) => h("tr", {},
      h("td", {}, f.file),
      h("td", {}, statusBadge(f.outcome)),
      h("td", {}, f.candidate_id && session.isStaff ? h("a", { href: `#/candidates/${f.candidate_id}` }, "open candidate") : ""),
      h("td", { class: "small" }, f.error || (f.warnings || []).join("; ")))))));
  }
  if (Array.isArray(r.biggest_changes) && r.biggest_changes.length) {  // match task
    blocks.push(h("h3", {}, "Biggest score changes"), h("table", {}, h("tbody", {}, r.biggest_changes.map((c) => h("tr", {},
      h("td", {}, session.isStaff ? h("a", { href: `#/candidates/${c.candidate_id}` }, "candidate") : "candidate"),
      h("td", {}, h("a", { href: `#/jobs/${c.job_id}` }, c.job_title)),
      h("td", {}, `${c.old} → ${c.new}`))))));
  }
  return h("div", { class: "card" }, h("h2", {}, "Result"), blocks);
}

export async function taskDetailPage(root, { id }) {
  let lastLogId = 0;
  let timer = null;
  let stopped = false;
  const showDebug = h("input", { type: "checkbox" });
  const logBox = h("div", { class: "logs" });
  const header = h("div");
  const result = h("div");

  showDebug.addEventListener("change", () => logBox.classList.toggle("show-debug", showDebug.checked));

  async function tick() {
    try {
      const [task, lines] = await Promise.all([api.get(`/tasks/${id}`), api.get(`/tasks/${id}/logs`, { after_id: lastLogId })]);
      const stickToBottom = logBox.scrollTop + logBox.clientHeight >= logBox.scrollHeight - 20;
      for (const line of lines) {
        logBox.append(h("div", { class: `log ${line.level}` },
          h("span", { class: "time" }, new Date(line.at).toLocaleTimeString()), h("span", { class: "lvl" }, line.level), line.message));
        lastLogId = line.id;
      }
      if (stickToBottom) logBox.scrollTop = logBox.scrollHeight;

      const active = ACTIVE.includes(task.status);
      mount(header, h("div", { class: "card" },
        h("div", { class: "toolbar" }, h("h1", {}, `${task.type} task`), statusBadge(task.status),
          active ? h("button", { class: "danger", onclick: () => cancel(task) }, task.status === "running" ? "Cancel (stops after the current step)" : "Cancel") : null),
        progressBar(task.progress_done, task.progress_total),
        h("p", { class: "muted small" }, taskSummary(task), " · created ", fmtDate(task.created_at),
          task.finished_at ? ` · finished ${fmtDate(task.finished_at)}` : ""),
        task.error ? h("p", { class: "error-text" }, task.error) : null));
      mount(result, resultView(task));
      if (!stopped && active) timer = setTimeout(tick, 1000);
    } catch (err) {
      if (err.status === 404) throw err;
      toast(err.message, "error");
      if (!stopped) timer = setTimeout(tick, 3000);
    }
  }

  async function cancel(task) {
    try { await api.post(`/tasks/${task.id}/cancel`); toast("Cancel requested"); tick(); }
    catch (err) { toast(err.message, "error"); }
  }

  mount(root,
    h("p", {}, h("a", { href: session.isStaff ? "#/tasks" : "#/me" }, "‹ Back")),
    header, result,
    h("div", { class: "card" }, h("div", { class: "toolbar" }, h("h2", {}, "Log"),
      h("label", { class: "inline" }, showDebug, " show DEBUG lines")), logBox));
  await tick();
  return () => { stopped = true; clearTimeout(timer); };
}
