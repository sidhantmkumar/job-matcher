// Small navigation helpers shared by the router (app.js) and the pages.
import { session } from "./api.js";

export function homeFor(user) {
  if (!user) return "#/login";
  return user.role === "candidate" ? "#/me" : "#/tasks";
}

export function goHome() {
  location.hash = homeFor(session.user);
}

/** "#/jobs/abc?q=x" -> {path: "/jobs/abc", query: URLSearchParams} */
export function currentLocation() {
  const [path, qs] = (location.hash.slice(1) || "/").split("?");
  return { path: path || "/", query: new URLSearchParams(qs || "") };
}

/** Put search filters into the URL (so back/refresh keep them) without re-rendering the page. */
export function setQuery(params) {
  const { path } = currentLocation();
  const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== "" && v != null && v !== false));
  history.replaceState(null, "", `#${path}${qs.toString() ? "?" + qs : ""}`);
}
