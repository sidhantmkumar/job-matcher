// Candidate self-service: my profile, upload a new resume version, my best jobs with score
// changes ("▲ from 62.0"), my resume history with rollback, and "delete my account".
import { api, session } from "../api.js";
import { jobMatchesTable, weightsPanel, weightsQuery } from "../components.js";
import { h, mount, toast } from "../dom.js";
import { profileCard, versionsTable, waitForTask } from "./candidates.js";
import { resumeUploader } from "./upload.js";

export async function mePage(root) {
  let weights = null;
  const profile = h("div");
  const matches = h("div");
  const versions = h("div");

  // After an upload: wait for the parse task, then for the match task it queues, then reload.
  const afterUpload = (result) => {
    toast("Reading your resume…");
    const poll = async () => {
      try {
        const t = await api.get(`/tasks/${result.task.id}`);
        if (["queued", "running"].includes(t.status)) return setTimeout(poll, 1500);
        if (t.status !== "completed") return toast(`Upload ${t.status}: ${t.error || ""}`, "error");
        const file = t.result.files?.[0];
        if (file?.outcome === "failed") return toast(file.error, "error");
        if (file?.outcome === "duplicate") return toast("This exact file was already uploaded", "error");
        await loadAll();
        waitForTask(t.result.match_task_id, loadMatches);
      } catch (err) { toast(err.message, "error"); }
    };
    setTimeout(poll, 1000);
  };

  async function loadMatches() {
    try {
      const list = await api.get("/me/matches", { limit: 10, ...weightsQuery(weights) });
      mount(matches, list.custom_weights ? h("p", { class: "notice" }, "Scored with your custom weights (not saved).") : null,
        h("p", { class: "muted small" }, "▲/▼ shows how a score changed after your last resume update."),
        jobMatchesTable(list));
    } catch (err) { toast(err.message, "error"); }
  }

  async function activate(v) {
    if (!confirm(`Go back to version ${v.version_no} of your resume?`)) return;
    try {
      const r = await api.post(`/me/versions/${v.id}/activate`);
      toast(`Version ${v.version_no} is now current; updating scores…`);
      await loadAll();
      waitForTask(r.match_task_id, loadMatches);
    } catch (err) { toast(err.message, "error"); }
  }

  async function deleteMe() {
    if (!confirm("Delete your account, your profile, every resume you uploaded and all your matches? This cannot be undone.")) return;
    try {
      await api.del("/me");
      session.clear();
      toast("Your account and data were deleted");
      location.hash = "#/login";
    } catch (err) { toast(err.message, "error"); }
  }

  async function loadAll() {
    let me;
    try {
      me = await api.get("/me/profile");
    } catch (err) {
      if (err.status !== 404) throw err;
      // No resume yet: just the welcome + upload box.
      mount(root,
        h("div", { class: "card" }, h("h1", {}, "Welcome!"),
          h("p", {}, "Upload your resume (PDF) and we'll show the jobs that fit you best, with the skills you match and the ones you're missing."),
          resumeUploader({ multiple: false, onUploaded: afterUpload })),
        dangerZone());
      return;
    }
    mount(profile, profileCard(me));
    mount(versions, versionsTable(await api.get("/me/versions"), activate));
    if (!root.contains(profile)) {
      mount(root,
        profile,
        h("div", { class: "card" }, h("h2", {}, "Update your resume"),
          h("p", { class: "muted small" }, "Uploading a new PDF creates a new version; your old versions stay in your history."),
          resumeUploader({ multiple: false, onUploaded: afterUpload })),
        h("h2", {}, "Your best-fit jobs"),
        weightsPanel((w) => { weights = w; loadMatches(); }),
        matches,
        h("h2", {}, "Your resume history"),
        h("div", { class: "card" }, versions),
        dangerZone());
    }
    await loadMatches();
  }

  const dangerZone = () => h("div", { class: "card danger-zone" },
    h("h2", {}, "Delete my data"),
    h("p", { class: "muted" }, "Deletes your login, profile, every resume you uploaded and all matches."),
    h("button", { class: "danger", onclick: deleteMe }, "Delete my account"));

  await loadAll();
}
