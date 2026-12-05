// Jobs: search table (everyone) and a job page with the best-fit candidates (staff).
import { api, session } from "../api.js";
import { candidateMatchesTable, exportButtons, pager, weightsPanel, weightsQuery } from "../components.js";
import { chips, debounce, fmtSalary, h, mount, safeLink, toast } from "../dom.js";
import { setQuery } from "../nav.js";

const LIMIT = 20;

export async function jobsPage(root, _params, query) {
  // Filters live in the URL (#/jobs?q=python&skill=Docker) so refresh and back keep them.
  const state = {
    q: query.get("q") || "", skill: query.get("skill") || "", city: query.get("city") || "",
    remote: query.get("remote") || "", offset: Number(query.get("offset") || 0),
  };
  const results = h("div");

  const apiQuery = () => ({
    q: state.q, city: state.city, remote: state.remote,
    // "python, docker" -> two skill filters; all must match
    skill: state.skill.split(",").map((s) => s.trim()).filter(Boolean),
  });

  async function load() {
    setQuery(state);
    try {
      const page = await api.get("/jobs", { ...apiQuery(), limit: LIMIT, offset: state.offset });
      mount(results, page.items.length ? h("table", {},
        h("thead", {}, h("tr", {}, ["Title", "Company", "Location", "Salary", "Required skills", "Posted"].map((t) => h("th", {}, t)))),
        h("tbody", {}, page.items.map((j) => h("tr", {},
          h("td", {}, h("a", { href: `#/jobs/${j.job_id}` }, j.title)),
          h("td", {}, j.company),
          h("td", {}, j.is_remote ? "Remote" : j.location || ""),
          h("td", { class: "small" }, fmtSalary(j)),
          h("td", {}, chips(j.required_skills)),
          h("td", { class: "small" }, j.posted_date || ""))))) : h("p", { class: "muted" }, "No jobs match these filters."),
      pager(page.total, LIMIT, state.offset, (offset) => { state.offset = offset; load(); }));
    } catch (err) { toast(err.message, "error"); }
  }

  const search = debounce(load, 300);
  const field = (key, placeholder) => h("input", {
    type: "search", placeholder, value: state[key],
    oninput: (e) => { state[key] = e.target.value; state.offset = 0; search(); },
  });
  const remote = h("select", { onchange: (e) => { state.remote = e.target.value; state.offset = 0; load(); } },
    h("option", { value: "" }, "Remote or not"), h("option", { value: "true" }, "Remote only"), h("option", { value: "false" }, "On-site only"));
  remote.value = state.remote;

  mount(root,
    h("div", { class: "toolbar" }, h("h1", {}, "Jobs"),
      session.isStaff ? exportButtons("/export/jobs", apiQuery) : null),
    h("div", { class: "card" },
      h("div", { class: "filters" },
        field("q", "Search title, company, description"),
        field("skill", "Skills, comma separated (e.g. react, docker)"),
        field("city", "City"), remote),
      results));
  await load();
}

export async function jobDetailPage(root, { id }) {
  const job = await api.get(`/jobs/${id}`);
  const matches = h("div");
  let weights = null;

  async function loadMatches() {
    try {
      const list = await api.get(`/jobs/${id}/matches`, { limit: 10, ...weightsQuery(weights) });
      mount(matches, list.custom_weights ? h("p", { class: "notice" }, "Scored on the fly with your custom weights (not saved).") : null,
        candidateMatchesTable(list));
    } catch (err) { toast(err.message, "error"); }
  }

  mount(root,
    h("p", {}, h("a", { href: "#/jobs" }, "‹ All jobs")),
    h("div", { class: "card" },
      h("h1", {}, job.title),
      h("p", { class: "lead" }, `${job.company} · ${job.is_remote ? "Remote" : job.location || "location unknown"}`,
        job.job_type ? ` · ${job.job_type}` : ""),
      h("div", { class: "kv" },
        h("div", {}, h("span", {}, "Salary"), h("strong", {}, fmtSalary(job) || "not stated")),
        h("div", {}, h("span", {}, "Min. experience"), h("strong", {}, job.min_experience_years != null ? `${job.min_experience_years} years` : "not stated")),
        h("div", {}, h("span", {}, "Posted"), h("strong", {}, job.posted_date || "unknown")),
        h("div", {}, h("span", {}, "Source"), h("strong", {}, job.source))),
      h("p", {}, h("strong", {}, "Required: "), chips(job.required_skills, "req")),
      job.nice_to_have_skills.length ? h("p", {}, h("strong", {}, "Nice to have: "), chips(job.nice_to_have_skills)) : null,
      job.apply_url ? h("p", {}, safeLink(job.apply_url, "Apply on the original site ↗")) : null,
      h("details", {}, h("summary", {}, "Full description"), h("pre", { class: "description" }, job.description || "(none)"))),
    session.isStaff ? [
      h("h2", {}, "Best-fit candidates"),
      weightsPanel((w) => { weights = w; loadMatches(); }),
      matches,
    ] : null);
  if (session.isStaff) await loadMatches();
}
