// Pieces used on several pages: pager, progress bar, weight sliders, match tables, export buttons.
import { api } from "./api.js";
import { chips, debounce, h, safeLink, scoreBadge, toast } from "./dom.js";

export const DEFAULT_WEIGHTS = { required: 70, nice_to_have: 15, experience: 10, location: 5 };

export function pager(total, limit, offset, onPage) {
  const page = Math.floor(offset / limit) + 1;
  const pages = Math.max(1, Math.ceil(total / limit));
  return h("div", { class: "pager" },
    h("button", { disabled: offset === 0, onclick: () => onPage(Math.max(0, offset - limit)) }, "‹ Prev"),
    h("span", {}, `Page ${page} of ${pages} · ${total} result${total === 1 ? "" : "s"}`),
    h("button", { disabled: offset + limit >= total, onclick: () => onPage(offset + limit) }, "Next ›"));
}

export function progressBar(done, total) {
  const pct = total ? Math.min(100, Math.round((100 * done) / total)) : null;
  const bar = h("div", { class: `bar ${pct === null ? "indeterminate" : ""}` });
  // Set through el.style, not a style="" attribute: the CSP blocks inline style attributes.
  if (pct !== null) bar.style.width = `${pct}%`;
  return h("div", { class: "progress", title: total ? `${done} / ${total}` : `${done} done` },
    bar, h("span", {}, total ? `${done} / ${total}` : `${done}`));
}

export function statusBadge(status) {
  return h("span", { class: `status ${status}` }, status);
}

/**
 * Four sliders for the score weights. onChange(weights|null) is called (debounced) while sliding;
 * null means "defaults", so the page shows the STORED scores (with their score history).
 */
export function weightsPanel(onChange) {
  const values = { ...DEFAULT_WEIGHTS };
  const labels = { required: "Required skills", nice_to_have: "Nice-to-have", experience: "Experience", location: "Location" };
  const outputs = {};
  const sliders = {};
  const fire = debounce(() => {
    const isDefault = Object.keys(values).every((k) => values[k] === DEFAULT_WEIGHTS[k]);
    onChange(isDefault ? null : { ...values });
  }, 350);

  const rows = Object.keys(labels).map((key) => {
    outputs[key] = h("output", {}, values[key]);
    sliders[key] = h("input", {
      type: "range", min: 0, max: 100, step: 5, value: values[key], "aria-label": labels[key],
      oninput: (e) => { values[key] = Number(e.target.value); outputs[key].textContent = values[key]; fire(); },
    });
    return h("label", { class: "slider" }, h("span", {}, labels[key]), sliders[key], outputs[key]);
  });
  const reset = h("button", { class: "secondary", onclick: () => {
    Object.assign(values, DEFAULT_WEIGHTS);
    for (const key of Object.keys(values)) { sliders[key].value = values[key]; outputs[key].textContent = values[key]; }
    onChange(null);
  } }, "Reset to 70 / 15 / 10 / 5");
  return h("details", { class: "card weights" },
    h("summary", {}, "Scoring weights (try other weights; nothing is saved)"),
    h("p", { class: "muted small" }, "Weights are scaled so the best possible score is always 100. Moving a slider re-scores this list on the fly; stored scores and score history stay unchanged."),
    rows, reset);
}

/** Turns weights into the API's query parameters (w_required=...). */
export function weightsQuery(weights) {
  if (!weights) return {};
  return { w_required: weights.required, w_nice: weights.nice_to_have, w_experience: weights.experience, w_location: weights.location };
}

/** "Has 4 of 5 required skills ..." with the per-part points underneath. */
function breakdownLine(b) {
  const part = (name, label) => b?.[name] ? `${label} ${b[name].points}/${b[name].max}` : null;
  return [part("required", "required"), part("nice_to_have", "nice"), part("experience", "experience"), part("location", "location")]
    .filter(Boolean).join(" · ");
}

function matchedChips(items) {
  // "Python (implied by Django)" gets its own style so implied skills stand out.
  return h("span", { class: "chips" }, (items || []).map((s) =>
    h("span", { class: `chip ${s.includes("(implied by") ? "implied" : "have"}` }, s)));
}

export function matchDetails(m) {
  return h("div", { class: "match-details" },
    h("div", {}, h("strong", {}, "Matched: "), m.matched_skills.length ? matchedChips(m.matched_skills) : h("span", { class: "muted" }, "none")),
    h("div", {}, h("strong", {}, "Missing (required): "), m.missing_skills.length ? chips(m.missing_skills, "missing") : h("span", { class: "muted" }, "none")),
    m.breakdown?.missing_nice_to_have?.length
      ? h("div", {}, h("strong", {}, "Missing (nice-to-have): "), chips(m.breakdown.missing_nice_to_have, "missing-nice")) : null,
    h("div", { class: "muted small" }, breakdownLine(m.breakdown)),
    h("p", { class: "explanation" }, m.explanation));
}

/** Best jobs for a candidate (candidate page and /me). */
export function jobMatchesTable(list) {
  if (!list.items.length) return h("p", { class: "muted" }, "No scores yet. They appear once the match task has run.");
  return h("table", { class: "matches" },
    h("thead", {}, h("tr", {}, h("th", {}, "#"), h("th", {}, "Score"), h("th", {}, "Job"), h("th", {}, "Why"))),
    h("tbody", {}, list.items.map((m) => h("tr", {},
      h("td", {}, m.rank),
      h("td", {}, scoreBadge(m.score, list.custom_weights ? null : m.previous_score)),
      h("td", {},
        h("a", { href: `#/jobs/${m.job_id}` }, m.job.title),
        h("div", { class: "muted small" }, `${m.job.company} · ${m.job.is_remote ? "Remote" : m.job.location || "location unknown"}`),
        m.job.apply_url ? h("div", { class: "small" }, safeLink(m.job.apply_url, "Apply ↗")) : null),
      h("td", {}, matchDetails(m))))));
}

/** Best candidates for a job (job page). */
export function candidateMatchesTable(list) {
  if (!list.items.length) return h("p", { class: "muted" }, "No candidates scored yet.");
  return h("table", { class: "matches" },
    h("thead", {}, h("tr", {}, h("th", {}, "#"), h("th", {}, "Score"), h("th", {}, "Candidate"), h("th", {}, "Why"))),
    h("tbody", {}, list.items.map((m) => h("tr", {},
      h("td", {}, m.rank),
      h("td", {}, scoreBadge(m.score, list.custom_weights ? null : m.previous_score)),
      h("td", {},
        h("a", { href: `#/candidates/${m.candidate_id}` }, m.candidate.name || "(no name)"),
        h("div", { class: "muted small" },
          [m.candidate.current_title, m.candidate.city, m.candidate.years_experience != null ? `${m.candidate.years_experience} yrs` : null]
            .filter(Boolean).join(" · "))),
      h("td", {}, matchDetails(m))))));
}

export function exportButtons(path, getQuery, extra = null) {
  const go = async (format) => {
    try {
      const name = await api.download(path, { ...getQuery(), format });
      toast(`Downloaded ${name}`);
    } catch (err) { toast(err.message, "error"); }
  };
  return h("span", { class: "exports" }, "Export: ",
    h("button", { class: "secondary", onclick: () => go("csv") }, "CSV"),
    h("button", { class: "secondary", onclick: () => go("json") }, "JSON"), extra);
}
