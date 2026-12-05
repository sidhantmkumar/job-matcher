// Admin: run the retention purge now, and read the audit log (who viewed/exported/deleted what).
import { api } from "../api.js";
import { fmtDate, h, mount, toast } from "../dom.js";

export async function adminPage(root) {
  const log = h("div");
  const action = h("select", { onchange: () => loadAudit() }, h("option", { value: "" }, "All actions"),
    ["view_candidate", "export_jobs", "export_candidates", "export_matches", "delete_candidate", "delete_account",
      "activate_version", "retention_purge", "create_user"].map((a) => h("option", { value: a }, a)));
  const days = h("input", { type: "number", min: 0, max: 3650, placeholder: "default", class: "days" });
  const purgeResult = h("p", { class: "muted small" });

  async function loadAudit() {
    try {
      const rows = await api.get("/admin/audit", { action: action.value, limit: 200 });
      mount(log, rows.length ? h("table", {},
        h("thead", {}, h("tr", {}, ["When", "Action", "Target", "User id"].map((t) => h("th", {}, t)))),
        h("tbody", {}, rows.map((r) => h("tr", {},
          h("td", { class: "small" }, fmtDate(r.at)), h("td", {}, r.action),
          h("td", { class: "small" }, r.target || ""), h("td", { class: "small mono" }, r.user_id || ""))))) : h("p", { class: "muted" }, "No entries."));
    } catch (err) { toast(err.message, "error"); }
  }

  async function purge() {
    const text = days.value === "" ? "past the configured retention period" : `older than ${days.value} day(s)`;
    if (!confirm(`Delete raw resume PDFs ${text}? Parsed data is kept.`)) return;
    try {
      const r = await api.post("/admin/retention/purge", undefined, { days: days.value });
      purgeResult.textContent = `Deleted ${r.version_files_deleted} resume PDF(s) older than ${r.retention_days} day(s) and ${r.orphan_files_deleted} orphan file(s).`;
      loadAudit();
    } catch (err) { toast(err.message, "error"); }
  }

  mount(root,
    h("h1", {}, "Admin"),
    h("div", { class: "card" }, h("h2", {}, "Retention purge"),
      h("p", { class: "muted" }, "Deletes raw resume PDFs older than RAW_PDF_RETENTION_DAYS. Parsed data stays, so matching, history and rollback keep working. The worker also runs this every hour."),
      h("div", { class: "toolbar" }, h("label", { class: "inline" }, "Days (optional) ", days),
        h("button", { class: "danger", onclick: purge }, "Run purge now")),
      purgeResult),
    h("div", { class: "card" }, h("div", { class: "toolbar" }, h("h2", {}, "Audit log"), action,
      h("button", { class: "secondary", onclick: loadAudit }, "Refresh")), log));
  await loadAudit();
}
