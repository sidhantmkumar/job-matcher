// Log in (any role) or sign up as a candidate. Staff accounts are created by an admin (decision 2.3).
import { api, session } from "../api.js";
import { h, mount, toast } from "../dom.js";
import { goHome } from "../nav.js";

export async function loginPage(root) {
  if (session.user) return goHome();
  let mode = "login";

  function render() {
    const error = h("p", { class: "error-text" });
    const email = h("input", { type: "email", required: true, autocomplete: "username", placeholder: "you@example.com" });
    const password = h("input", {
      type: "password", required: true, minlength: mode === "register" ? 8 : null,
      autocomplete: mode === "login" ? "current-password" : "new-password",
    });
    const submit = h("button", { type: "submit" }, mode === "login" ? "Log in" : "Create candidate account");

    async function onsubmit(event) {
      event.preventDefault();
      submit.disabled = true;
      error.textContent = "";
      try {
        const result = mode === "login"
          ? await api.postForm("/auth/login", { username: email.value, password: password.value })  // OAuth2 form
          : await api.post("/auth/register", { email: email.value, password: password.value });
        session.set(result.access_token, result.user);
        toast(`Welcome, ${result.user.email}`);
        goHome();
      } catch (err) {
        error.textContent = err.message;
        submit.disabled = false;
      }
    }

    mount(root, h("div", { class: "card narrow" },
      h("h1", {}, mode === "login" ? "Log in" : "Sign up as a candidate"),
      h("form", { onsubmit, class: "stack" },
        h("label", {}, "Email", email),
        h("label", {}, "Password", password),
        submit, error),
      mode === "login"
        ? h("p", { class: "muted" }, "Looking for a job? ",
            h("button", { class: "link", onclick: () => { mode = "register"; render(); } }, "Create a candidate account"))
        : h("p", { class: "muted" }, "Already registered? ",
            h("button", { class: "link", onclick: () => { mode = "login"; render(); } }, "Log in")),
      h("p", { class: "muted small" }, "Demo staff logins are the SEED_* users in .env."),
    ));
    email.focus();
  }
  render();
}
