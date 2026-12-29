// Small behaviours on top of server-rendered pages. Text from stories is only ever set as text.

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

async function api(method, path, body = {}) {
  let response;
  try {
    response = await fetch(path, {
      method,
      headers: { "Content-Type": "application/json" },
      body: method === "GET" ? undefined : JSON.stringify(body),
    });
  } catch {
    throw { message: "The app is not responding.", hint: "Check that it is still running, then try again." };
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw data.error ?? { message: "Something went wrong.", hint: "Try again." };
  return data;
}

let toastTimer;
function toast(message) {
  let box = $(".toast");
  if (!box) {
    box = document.createElement("div");
    box.className = "toast";
    box.setAttribute("role", "status");
    document.body.append(box);
  }
  box.textContent = message;
  box.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (box.hidden = true), 5000);
}
const explain = (error) => [error.message, error.hint].filter(Boolean).join(" ");

async function busy(button, action) {
  button.disabled = true;
  try {
    return await action();
  } catch (error) {
    toast(explain(error));
  } finally {
    button.disabled = false;
  }
}

// Forms: keep what was typed, mark the fields that need fixing, and move focus to the first one.
function showErrors(form, error) {
  clearErrors(form);
  const box = $("#form-error", form);
  const names = Object.keys(error.fields ?? {});
  let first;
  for (const name of names) {
    const input = form.elements[name];
    const message = $(`#${name}-error`, form);
    if (!message) continue;
    message.textContent = error.fields[name];
    message.hidden = false;
    if (input instanceof HTMLElement) {
      input.setAttribute("aria-invalid", "true");
      input.closest("details")?.setAttribute("open", "");
      first ??= input;
    }
  }
  if (first) return first.focus();
  box.replaceChildren();
  const text = document.createElement("p");
  text.textContent = explain(error);
  box.append(text);
  if (error.kind === "missing_key") {
    const link = document.createElement("a");
    link.href = "/settings";
    link.textContent = "Open Settings";
    box.append(link);
  }
  box.hidden = false;
  box.focus();
}
function clearErrors(form) {
  $("#form-error", form).hidden = true;
  $$(".error", form).forEach((item) => (item.hidden = true));
  $$("[aria-invalid]", form).forEach((item) => item.removeAttribute("aria-invalid"));
}
function onSubmit(form, action) {
  form?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = event.submitter ?? $("[type=submit]", form);
    button.disabled = true;
    try {
      await action(new FormData(form));
    } catch (error) {
      showErrors(form, error);
      button.disabled = false;
    }
  });
}

// Write
const length = $("#length");
length?.addEventListener("input", () => ($("#length-value").textContent = Number(length.value).toLocaleString("en")));
onSubmit($("#brief-form"), async (data) => {
  const brief = Object.fromEntries(data);
  brief.target_word_count = Number(brief.target_word_count);
  brief.source_urls = brief.source_urls.split(/\s+/).filter(Boolean);
  const story = await api("POST", "/api/stories", brief);
  location.assign(story.url);
});
$$("[data-demo]").forEach((button) =>
  button.addEventListener("click", () =>
    busy(button, async () => location.assign((await api("POST", "/api/demo")).url)),
  ),
);

// Progress
const progress = $("#progress");
if (progress?.dataset.status === "running") {
  const path = `/api/stories/${progress.dataset.story}`;
  let failures = 0;
  const update = async () => {
    try {
      const story = await api("GET", path);
      failures = 0;
      if (story.status !== "running") return location.reload();
      for (const row of story.progress) {
        const item = $(`[data-stage="${row.stage}"]`);
        const changed = !item.classList.contains(`stage-${row.state}`);
        item.className = `stage stage-${row.state}`;
        if (row.state === "done") {
          $(".stage-dot", item).innerHTML = '<svg class="icon" aria-hidden="true"><use href="/static/icons.svg#check"/></svg>';
        }
        $("div", item).lastElementChild.replaceChildren(
          ...row.messages.map((message) => Object.assign(document.createElement("p"), { textContent: message })),
        );
        if (changed && row.state === "active") $("#live-status").textContent = `Now: ${row.name}`;
      }
    } catch (error) {
      if (++failures === 3) toast(explain(error));
    }
    setTimeout(update, 1000);
  };
  setTimeout(update, 600);
  $("[data-cancel]").addEventListener("click", (event) => {
    event.currentTarget.disabled = true;
    $("#live-status").textContent = "Stopping after the current step.";
    api("POST", `${path}/cancel`).catch((error) => toast(explain(error)));
  });
}

// Story: tabs
const story = $("#story");
const storyPath = `/api/stories/${story?.dataset.story}`;
const tabs = $$("[role=tab]");
function showTab(name, focus = false) {
  for (const tab of tabs) {
    const selected = tab.id === `tab-${name}`;
    tab.setAttribute("aria-selected", selected);
    tab.tabIndex = selected ? 0 : -1;
    $(`#${tab.getAttribute("aria-controls")}`).hidden = !selected;
    if (selected && focus) tab.focus();
  }
}
tabs.forEach((tab, index) => {
  tab.addEventListener("click", () => showTab(tab.id.slice(4)));
  tab.addEventListener("keydown", (event) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
    if (step) showTab(tabs[(index + step + tabs.length) % tabs.length].id.slice(4), true);
  });
});
function openSource(id) {
  const source = document.getElementById(id);
  if (!source) return;
  showTab("sources");
  $$(".source.is-active").forEach((item) => item.classList.remove("is-active"));
  source.classList.add("is-active");
  source.scrollIntoView({ block: "center" });
  source.focus({ preventScroll: true });
}

if (story) {
  document.addEventListener("click", (event) => {
    const link = event.target.closest('a[href^="#source-"]');
    if (link) {
      event.preventDefault();
      event.stopPropagation();
      openSource(link.hash.slice(1));
    }
  }, true);

  // Story: marks and their notes light up together
  const activate = (id, scrollTo) => {
    $$(".mark.is-active, .note.is-active").forEach((item) => item.classList.remove("is-active"));
    const mark = $(`.mark[data-claim="${id}"]`);
    const note = $(`.note[data-claim="${id}"]`);
    mark?.classList.add("is-active");
    note?.classList.add("is-active");
    if (scrollTo) (mark ?? note)?.scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  };
  $$(".mark[data-claim]").forEach((mark) => {
    mark.tabIndex = 0;
    mark.setAttribute("aria-describedby", `note-${mark.dataset.claim}`);
    const open = () => {
      activate(mark.dataset.claim);
      $(`#note-${mark.dataset.claim} details`)?.setAttribute("open", "");
    };
    mark.addEventListener("click", open);
    mark.addEventListener("keydown", (event) => event.key === "Enter" && event.target === mark && open());
  });
  $$(".note").forEach((note) => note.addEventListener("click", () => activate(note.dataset.claim)));

  let position = -1;
  $("[data-next-open]")?.addEventListener("click", () => {
    const open = $$(".note-open, .note-changed");
    if (!open.length) return;
    showTab("article");
    position = (position + 1) % open.length;
    activate(open[position].dataset.claim, true);
  });

  $$("[data-review]").forEach((button) =>
    button.addEventListener("click", () =>
      busy(button, async () => {
        await api("POST", `${storyPath}/claims/${button.dataset.review}`, { reviewed: button.dataset.value === "true" });
        sessionStorage.setItem("scroll", scrollY);
        location.reload();
      }),
    ),
  );
  const saved = sessionStorage.getItem("scroll");
  if (saved) {
    sessionStorage.removeItem("scroll");
    scrollTo(0, Number(saved));
  }

  // Story: copy keeps headings and links when pasted into a document
  $("[data-copy]").addEventListener("click", (event) =>
    busy(event.currentTarget, async () => {
      const read = async (kind) => {
        const response = await fetch(`${storyPath}/export/${kind}`);
        if (!response.ok) throw { message: "The article could not be copied." };
        return response.text();
      };
      const [html, text] = await Promise.all([read("html"), read("md")]);
      const body = new DOMParser().parseFromString(html, "text/html").body.innerHTML;
      try {
        await navigator.clipboard.write([
          new ClipboardItem({
            "text/html": new Blob([body], { type: "text/html" }),
            "text/plain": new Blob([text], { type: "text/plain" }),
          }),
        ]);
      } catch {
        throw { message: "The browser blocked copying.", hint: "Use Download instead." };
      }
      toast("Article copied, with its sources.");
    }),
  );
  $$(".menu a").forEach((link) => link.addEventListener("click", () => link.closest("details").removeAttribute("open")));
  document.addEventListener("click", (event) => {
    if (!event.target.closest(".menu")) $(".menu").removeAttribute("open");
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && $(".menu[open]")) {
      $(".menu").removeAttribute("open");
      $(".menu summary").focus();
    }
  });

  // Story: editing
  const form = $("#edit-form");
  let dirty = false;
  const editing = (on) => {
    showTab("article");
    $("#edit-view").hidden = !on;
    $("#proof").hidden = on;
    if ($(".unplaced")) $(".unplaced").hidden = on;
    $(".story-bar").hidden = on;
    $(".tabs").hidden = on;
    if (on) $("#body").focus({ preventScroll: true });
    scrollTo(0, 0);
  };
  form.addEventListener("input", () => (dirty = true));
  addEventListener("beforeunload", (event) => dirty && event.preventDefault());
  $("[data-edit]").addEventListener("click", () => editing(true));
  $("[data-cancel-edit]").addEventListener("click", () => {
    if (dirty && !confirm("Discard your changes?")) return;
    form.reset();
    clearErrors(form);
    dirty = false;
    editing(false);
    $("[data-edit]").focus();
  });
  onSubmit(form, async (data) => {
    await api("PUT", `${storyPath}/article`, Object.fromEntries(data));
    dirty = false;
    location.reload();
  });
  $("[data-restore]")?.addEventListener("click", (event) => {
    if (!confirm("Replace your version with the one the agent wrote? Your edits will be lost.")) return;
    busy(event.currentTarget, async () => {
      await api("POST", `${storyPath}/restore`);
      dirty = false;
      location.reload();
    });
  });
}

// Deleting, from the list or from a story
const dialog = $("#delete-dialog");
let target;
$$("[data-delete]").forEach((button) =>
  button.addEventListener("click", () => {
    target = button;
    dialog.showModal();
  }),
);
$("[data-close-dialog]")?.addEventListener("click", () => dialog.close());
$("[data-confirm-delete]")?.addEventListener("click", (event) =>
  busy(event.currentTarget, async () => {
    await api("DELETE", `/api/stories/${target.dataset.delete}`);
    dialog.close();
    const row = target.closest(".story-row");
    if (!row) return location.assign("/stories");
    row.remove();
    toast("Story deleted.");
    if (!$(".story-row")) location.reload();
  }),
);

$("#filter")?.addEventListener("input", (event) => {
  const words = event.target.value.toLowerCase().split(/\s+/).filter(Boolean);
  let shown = 0;
  for (const row of $$(".story-row")) {
    row.hidden = !words.every((word) => row.dataset.text.includes(word));
    shown += !row.hidden;
  }
  $("#no-match").hidden = shown > 0;
});

// Settings
onSubmit($("#settings-form"), async (data) => {
  const change = Object.fromEntries(data);
  change.remember = data.has("remember");
  for (const name of ["google_api_key", "serpapi_api_key"]) if (!change[name].trim()) delete change[name];
  await api("PUT", "/api/settings", change);
  sessionStorage.setItem("toast", "Settings saved.");
  location.reload();
});
$$("[data-remove-key]").forEach((button) =>
  button.addEventListener("click", () => {
    if (!confirm("Remove this key from the app?")) return;
    busy(button, async () => {
      await api("PUT", "/api/settings", { [button.dataset.removeKey]: "", remember: true });
      location.reload();
    });
  }),
);
$$("[data-test]").forEach((button) =>
  button.addEventListener("click", async () => {
    const result = $(`[data-test-result="${button.dataset.test}"]`);
    button.disabled = true;
    result.textContent = "Testing…";
    result.className = "";
    try {
      result.textContent = (await api("POST", `/api/settings/test/${button.dataset.test}`)).message;
      result.className = "is-blue";
    } catch (error) {
      result.textContent = explain(error);
      result.className = "is-red";
    }
    button.disabled = false;
  }),
);
const waiting = sessionStorage.getItem("toast");
if (waiting) {
  sessionStorage.removeItem("toast");
  toast(waiting);
}
