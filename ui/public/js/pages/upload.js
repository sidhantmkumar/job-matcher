// Resume upload. Bad files are rejected by the API immediately with a reason (size, not a PDF,
// password-protected...); good files are parsed by a background task we link to.
import { api } from "../api.js";
import { h, mount, toast } from "../dom.js";

/** The upload box, used here (staff, many files) and on the candidate's own page (one file). */
export function resumeUploader({ multiple, onUploaded }) {
  const input = h("input", { type: "file", accept: "application/pdf,.pdf", multiple });
  const chosen = h("p", { class: "muted small" }, multiple ? "No files chosen (max 50, 20 MB each)" : "No file chosen (max 20 MB)");
  const button = h("button", { type: "submit", disabled: true }, multiple ? "Upload resumes" : "Upload new version");
  const report = h("div");

  const describe = () => {
    const files = [...input.files];
    chosen.textContent = files.length ? files.map((f) => `${f.name} (${(f.size / 1024).toFixed(0)} KB)`).join(", ") : "No file chosen";
    button.disabled = !files.length;
  };
  input.addEventListener("change", describe);

  // Drag and drop onto the box, as well as the normal file picker.
  const drop = h("label", { class: "dropzone" }, input, h("span", {}, multiple ? "Drop PDF resumes here or click to choose" : "Drop your PDF resume here or click to choose"), chosen);
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => {
    e.preventDefault();
    drop.classList.remove("over");
    input.files = e.dataTransfer.files;
    describe();
  });

  const rejectedList = (items) => h("ul", { class: "rejected" }, items.map((r) => h("li", {}, h("strong", {}, r.filename), ": ", r.reason)));

  async function onsubmit(event) {
    event.preventDefault();
    const form = new FormData();
    for (const file of input.files) form.append("files", file);
    button.disabled = true;
    button.textContent = "Uploading…";
    try {
      const result = await api.upload("/resumes/upload", form);
      mount(report, h("div", { class: "card" },
        h("p", {}, `Accepted ${result.accepted.length} file(s). Parsing runs in the background: `,
          h("a", { href: `#/tasks/${result.task.id}` }, "watch the task")),
        result.rejected.length ? [h("p", { class: "error-text" }, `Rejected ${result.rejected.length}:`), rejectedList(result.rejected)] : null));
      toast("Upload accepted");
      input.value = "";
      describe();
      if (onUploaded) onUploaded(result);
    } catch (err) {
      mount(report, h("div", { class: "card error" }, h("p", {}, err.message), err.detail?.rejected ? rejectedList(err.detail.rejected) : null));
      toast(err.message, "error");
    }
    button.textContent = multiple ? "Upload resumes" : "Upload new version";
    button.disabled = !input.files.length;
  }

  return h("div", {}, h("form", { class: "stack", onsubmit }, drop, button), report);
}

export async function uploadPage(root) {
  mount(root,
    h("h1", {}, "Upload resumes"),
    h("div", { class: "card" },
      h("p", { class: "muted" }, "PDF only. Scanned (image-only) resumes are read with OCR. A resume whose email matches an existing candidate becomes a new version of that candidate; the exact same file twice is skipped."),
      resumeUploader({ multiple: true })));
}
