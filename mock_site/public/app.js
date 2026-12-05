// DevBoard: a deliberately JavaScript-only job board, used to demo headless-browser scraping.
// All text is inserted with textContent (never innerHTML), so job data can't inject HTML.
(function () {
  const PAGE_SIZE = 15;
  const app = document.getElementById("app");
  const params = new URLSearchParams(location.search);

  function el(tag, attrs, text) {
    const node = document.createElement(tag);
    Object.entries(attrs || {}).forEach(([k, v]) => node.setAttribute(k, v));
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  function renderList(jobs) {
    const page = Math.max(1, parseInt(params.get("page") || "1", 10));
    const pages = Math.ceil(jobs.length / PAGE_SIZE);
    const slice = jobs.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
    app.replaceChildren(el("h1", {}, `Tech jobs (page ${page} of ${pages})`));
    const list = el("section", { class: "job-list" });
    slice.forEach((job) => {
      const card = el("article", { class: "job-card", "data-job-id": job.id });
      const h2 = el("h2");
      h2.appendChild(el("a", { class: "job-link", href: `job.html?id=${job.id}` }, job.title));
      card.append(h2, el("p", { class: "company" }, job.company), el("p", { class: "location" }, job.location));
      list.appendChild(card);
    });
    app.appendChild(list);
    const nav = el("nav", { class: "pagination" });
    if (page > 1) nav.appendChild(el("a", { class: "prev", href: `index.html?page=${page - 1}` }, "← Previous"));
    if (page < pages) nav.appendChild(el("a", { class: "next", href: `index.html?page=${page + 1}` }, "Next →"));
    app.appendChild(nav);
  }

  function renderDetail(jobs) {
    const job = jobs.find((j) => String(j.id) === params.get("id"));
    if (!job) {
      app.replaceChildren(el("h1", { class: "not-found" }, "Job not found"));
      return;
    }
    const article = el("article", { class: "job-detail", "data-job-id": job.id });
    article.append(
      el("h1", { class: "job-title" }, job.title),
      el("p", { class: "company" }, job.company),
      el("p", { class: "location" }, job.location),
      el("p", { class: "job-type" }, job.job_type)
    );
    if (job.salary) article.appendChild(el("p", { class: "salary" }, job.salary));
    article.appendChild(el("p", { class: "posted" }, `Posted: ${job.posted}`));
    if (job.tags.length) {
      const tags = el("ul", { class: "tags" });
      job.tags.forEach((t) => tags.appendChild(el("li", { class: "tag" }, t)));
      article.appendChild(tags);
    }
    const desc = el("div", { class: "description" });
    job.description.forEach((block) => {
      if (block.type === "ul") {
        const ul = el("ul");
        block.items.forEach((i) => ul.appendChild(el("li", {}, i)));
        desc.appendChild(ul);
      } else {
        desc.appendChild(el(block.type, {}, block.text));
      }
    });
    article.appendChild(desc);
    article.appendChild(el("a", { class: "apply", href: `${location.origin}/apply.html?id=${job.id}` }, "Apply now"));
    app.replaceChildren(article);
    document.title = `${job.title} - DevBoard`;
  }

  // Small delay like a real single-page app talking to an API.
  setTimeout(() => {
    fetch("data/jobs.json")
      .then((r) => r.json())
      .then((jobs) => (app.dataset.page === "detail" ? renderDetail(jobs) : renderList(jobs)))
      .catch(() => app.replaceChildren(el("p", { class: "error" }, "Could not load jobs.")));
  }, 300);
})();
