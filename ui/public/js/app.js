// Entry point: top bar + a small hash router ("#/jobs/abc" -> jobs detail page).
//
// Hash routing means nginx only ever serves index.html, and every page has a URL you can
// bookmark or use with the back button, with no server-side routing.
import { session } from "./api.js";
import { h, mount, toast } from "./dom.js";
import { currentLocation, homeFor } from "./nav.js";
import { adminPage } from "./pages/admin.js";
import { candidateDetailPage, candidatesPage } from "./pages/candidates.js";
import { jobDetailPage, jobsPage } from "./pages/jobs.js";
import { loginPage } from "./pages/login.js";
import { mePage } from "./pages/me.js";
import { taskDetailPage, tasksPage } from "./pages/tasks.js";
import { uploadPage } from "./pages/upload.js";

// [pattern, page, who may open it]. ":id" captures one path part.
const ROUTES = [
  ["/login", loginPage, "anyone"],
  ["/tasks", tasksPage, "staff"],
  ["/tasks/:id", taskDetailPage, "user"],
  ["/upload", uploadPage, "staff"],
  ["/jobs", jobsPage, "user"],
  ["/jobs/:id", jobDetailPage, "user"],
  ["/candidates", candidatesPage, "staff"],
  ["/candidates/:id", candidateDetailPage, "staff"],
  ["/me", mePage, "candidate"],
  ["/admin", adminPage, "admin"],
];

function allowed(rule, user) {
  if (rule === "anyone") return true;
  if (!user) return false;
  if (rule === "user") return true;
  if (rule === "staff") return user.role !== "candidate";
  return user.role === rule;  // "candidate" or "admin"
}

function match(path) {
  for (const [pattern, page, rule] of ROUTES) {
    const names = [];
    const regex = new RegExp("^" + pattern.replace(/:(\w+)/g, (_, n) => (names.push(n), "([^/]+)")) + "$");
    const m = regex.exec(path);
    if (m) return { page, rule, params: Object.fromEntries(names.map((n, i) => [n, decodeURIComponent(m[i + 1])])) };
  }
  return null;
}

function renderTopbar() {
  const user = session.user;
  const link = (href, text) => h("a", { href, class: location.hash.startsWith(href) ? "active" : "" }, text);
  const nav = !user ? [] : user.role === "candidate"
    ? [link("#/me", "My profile"), link("#/jobs", "Jobs")]
    : [link("#/tasks", "Tasks"), link("#/upload", "Upload resumes"), link("#/jobs", "Jobs"),
       link("#/candidates", "Candidates"), user.role === "admin" && link("#/admin", "Admin")];
  mount(document.getElementById("topbar"),
    h("a", { href: homeFor(user), class: "brand" }, "Job Matcher"),
    h("nav", {}, nav),
    h("span", { class: "spacer" }),
    h("a", { href: `${location.protocol}//${location.hostname}:8000/docs`, target: "_blank", rel: "noopener" }, "API docs"),
    user && h("span", { class: "who" }, `${user.email} (${user.role})`),
    user && h("button", { class: "link", onclick: logout }, "Log out"),
  );
}

function logout() {
  session.clear();
  location.hash = "#/login";
}

let cleanup = null;  // pages that poll return a function that stops the polling

async function route() {
  if (cleanup) { cleanup(); cleanup = null; }
  const user = session.user;
  const { path, query } = currentLocation();
  const found = match(path);
  if (!found || !allowed(found.rule, user)) {
    const target = user ? homeFor(user) : "#/login";
    if (location.hash !== target) { location.hash = target; return; }
  }
  renderTopbar();
  const root = document.getElementById("app");
  mount(root, h("p", { class: "muted" }, "Loading…"));
  try {
    cleanup = (await (found || match("/login")).page(root, found?.params || {}, query)) || null;
  } catch (err) {
    mount(root, h("div", { class: "card error" }, h("h2", {}, "Something went wrong"), h("p", {}, err.message)));
    if (err.status !== 404) toast(err.message, "error");
  }
}

window.addEventListener("hashchange", route);
route();
