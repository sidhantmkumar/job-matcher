// Candidates (staff): search table, and a candidate page with best-fit jobs, resume history and delete.
import { api, session } from "../api.js";
import { exportButtons, jobMatchesTable, pager, weightsPanel, weightsQuery } from "../components.js";
import { chips, debounce, fmtDate, h, mount, toast } from "../dom.js";
import { setQuery } from "../nav.js";

const LIMIT = 20;

export async function candidatesPage(root, _params, query) {
  const state = {
    q: query.get("q") || "", skill: query.get("skill") || "", city: query.get("city") || "",
    min_years: query.get("min_years") || "", offset: Number(query.get("offset") || 0),
  };
  const results = h("div");
  const apiQuery = () => ({
    q: state.q, city: state.city, min_years: state.min_years,
    skill: state.skill.split(",").map((s) => s.trim()).filter(Boolean),
  });

  async function load() {
    setQuery(state);
    try {
      const page = await api.get("/candidates", { ...apiQuery(), limit: LIMIT, offset: state.offset });
      // No email/phone here on purpose: lists never carry contact details (decision 8.2).
      mount(results, page.items.length ? h("table", {},
        h("thead", {}, h("tr", {}, ["Name", "Title", "City", "Years", "Skills", "Updated"].map((t) => h("th", {}, t)))),
        h("tbody", {}, page.items.map((c) => h("tr", {},
          h("td", {}, h("a", { href: `#/candidates/${c.candidate_id}` }, c.name || "(no name)"), c.parsed_with_ocr ? h("span", { class: "tag-ocr", title: "Read with OCR" }, "OCR") : null),
          h("td", {}, c.current_title || ""),
          h("td", {}, c.city || ""),
          h("td", {}, c.years_experience ?? "?"),
          h("td", {}, chips(c.skills.slice(0, 8)), c.skills.length > 8 ? h("span", { class: "muted small" }, ` +${c.skills.length - 8}`) : null),
          h("td", { class: "small" }, fmtDate(c.updated_at)))))) : h("p", { class: "muted" }, "No candidates match these filters."),
      pager(page.total, LIMIT, state.offset, (offset) => { state.offset = offset; load(); }));
    } catch (err) { toast(err.message, "error"); }
  }

  const search = debounce(load, 300);
  const field = (key, placeholder, type = "search") => h("input", {
    type, placeholder, value: state[key], min: type === "number" ? 0 : null,
    oninput: (e) => { state[key] = e.target.value; state.offset = 0; search(); },
  });

  // Contact details in an export: admin only, and only when ticked (decision 8.8).
  const includeContact = h("input", { type: "checkbox" });
  const contactToggle = session.isAdmin ? h("label", { class: "inline small" }, includeContact, " include email/phone") : null;

  mount(root,
    h("div", { class: "toolbar" }, h("h1", {}, "Candidates"),
      exportButtons("/export/candidates", () => ({ ...apiQuery(), include_contact: includeContact.checked || null }), contactToggle),
      h("span", { class: "exports" }, h("button", { class: "secondary", onclick: async () => {
        try { toast(`Downloaded ${await api.download("/export/matches", { format: "csv", top: 10 })}`); }
        catch (err) { toast(err.message, "error"); }
      } }, "Match table (top 10 per candidate, CSV)"))),
    h("div", { class: "card" },
      h("div", { class: "filters" },
        field("q", "Search name, title, summary"),
        field("skill", "Skills, comma separated"),
        field("city", "City"),
        field("min_years", "Min. years", "number")),
      results));
  await load();
}

// ------------------------------------------------------------------ shared with /me
export function profileCard(c, { note } = {}) {
  const edu = (c.education || []).map((e) => [e.degree, e.institution, e.year].filter(Boolean).join(", "));
  return h("div", { class: "card" },
    h("h1", {}, c.name || "(name not found)"),
    h("p", { class: "lead" }, [c.current_title, c.city].filter(Boolean).join(" · ") || "No title or city found"),
    h("div", { class: "kv" },
      h("div", {}, h("span", {}, "Email"), h("strong", {}, c.email || "not found")),
      h("div", {}, h("span", {}, "Phone"), h("strong", {}, c.phone || "not found")),
      h("div", {}, h("span", {}, "Experience"), h("strong", {}, c.years_experience != null ? `${c.years_experience} years` : "unknown")),
      h("div", {}, h("span", {}, "Parsed from"), h("strong", {}, c.source_file || ""), c.parsed_with_ocr ? h("span", { class: "tag-ocr" }, "OCR") : null)),
    h("p", {}, h("strong", {}, "Skills: "), c.skills.length ? chips(c.skills, "have") : h("span", { class: "muted" }, "none found")),
    edu.length ? h("p", {}, h("strong", {}, "Education: "), edu.join("; ")) : null,
    c.summary ? h("p", { class: "muted" }, c.summary) : null,
    note ? h("p", { class: "muted small" }, note) : null);
}

export function versionsTable(versions, onActivate) {
  if (!versions.length) return h("p", { class: "muted" }, "No versions.");
  return h("table", {},
    h("thead", {}, h("tr", {}, ["Version", "File", "Uploaded", "Title", "Years", "Skills", ""].map((t) => h("th", {}, t)))),
    h("tbody", {}, versions.map((v) => h("tr", { class: v.is_current ? "current" : "" },
      h("td", {}, `v${v.version_no}`, v.is_current ? h("span", { class: "status completed" }, "current") : null),
      h("td", { class: "small" }, v.original_filename, v.file_retained ? null : h("div", { class: "muted small", title: "Raw PDF deleted by the retention policy; parsed data kept" }, "PDF purged")),
      h("td", { class: "small" }, fmtDate(v.uploaded_at)),
      h("td", {}, v.current_title || ""),
      h("td", {}, v.years_experience ?? "?"),
      h("td", {}, chips(v.skills)),
      h("td", {}, v.is_current ? "" : h("button", { class: "secondary", onclick: () => onActivate(v) }, "Make current"))))));
}

// ------------------------------------------------------------------ one candidate
export async function candidateDetailPage(root, { id }) {
  let weights = null;
  const profile = h("div");
  const matches = h("div");
  const versions = h("div");

  async function loadProfile() {
    const c = await api.get(`/candidates/${id}`);  // this view is written to the audit log
    mount(profile, profileCard(c, { note: "Contact details are shown to staff; this view was recorded in the audit log." }));
  }
  async function loadMatches() {
    try {
      const list = await api.get(`/candidates/${id}/matches`, { limit: 10, ...weightsQuery(weights) });
      mount(matches, list.custom_weights ? h("p", { class: "notice" }, "Scored on the fly with your custom weights (not saved).") : null,
        jobMatchesTable(list));
    } catch (err) { toast(err.message, "error"); }
  }
  async function loadVersions() {
    const list = await api.get(`/candidates/${id}/versions`);
    mount(versions, versionsTable(list, activate));
  }
  async function activate(v) {
    if (!confirm(`Make version ${v.version_no} the current resume? Scores will be recalculated.`)) return;
    try {
      const r = await api.post(`/candidates/${id}/versions/${v.id}/activate`);
      toast(`Version ${v.version_no} is current; re-scoring in the background`);
      await Promise.all([loadProfile(), loadVersions()]);
      waitForTask(r.match_task_id, loadMatches);
    } catch (err) { toast(err.message, "error"); }
  }
  async function remove() {
    if (!confirm("Delete this candidate permanently? Their profile, every resume version and PDF, and all matches are deleted. This cannot be undone.")) return;
    try {
      const r = await api.del(`/candidates/${id}`);
      toast(`Deleted: ${r.versions_deleted} version(s), ${r.files_deleted} file(s), ${r.matches_deleted} match(es)`);
      location.hash = "#/candidates";
    } catch (err) { toast(err.message, "error"); }
  }

  mount(root,
    h("p", {}, h("a", { href: "#/candidates" }, "‹ All candidates")),
    profile,
    h("h2", {}, "Best-fit jobs"),
    weightsPanel((w) => { weights = w; loadMatches(); }),
    matches,
    h("h2", {}, "Resume history"),
    h("div", { class: "card" }, versions),
    session.isAdmin ? h("div", { class: "card danger-zone" },
      h("h2", {}, "Right to be forgotten"),
      h("p", { class: "muted" }, "Deletes the profile, every resume version and PDF, and all matches. The audit log keeps only the id."),
      h("button", { class: "danger", onclick: remove }, "Delete candidate")) : null);
  await Promise.all([loadProfile(), loadMatches(), loadVersions()]);
}

/** Poll a task until it finishes, then call `then` (e.g. reload the scores). */
export function waitForTask(taskId, then) {
  if (!taskId) return;
  const check = async () => {
    try {
      const t = await api.get(`/tasks/${taskId}`);
      if (["queued", "running"].includes(t.status)) return setTimeout(check, 1500);
      if (t.status === "completed") { toast("Scores updated"); then(); }
      else toast(`Re-scoring ${t.status}`, "error");
    } catch { /* page changed or logged out: stop quietly */ }
  };
  setTimeout(check, 1000);
}
