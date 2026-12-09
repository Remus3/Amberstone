// rc-shell/src/update_prompt_page.js
//
// REL-4: page-side script of the update prompt (update_prompt.html). A plain
// browser script in the prompt window, and a CommonJS module under node so
// rc-shell/test/update_channel.test.js drives render() through a DOM stub.
//
// The view comes from update_ui.promptView through the least-privilege
// bridge window.rcUpdate (update_prompt_preload.js):
//   {kind, title, body, buttons: [{id, label, primary}]}
// Everything is written with textContent - a view never reaches an HTML
// parsing sink. A button click sends its id back; Escape = the non-primary
// choice (Later / Hide), the same as clicking it.
//
// ASCII only.

"use strict";

(function (root, factory) {
  const api = factory();
  if (typeof module === "object" && module && module.exports) {
    module.exports = api;
  } else if (root && root.document && root.rcUpdate) {
    const bridge = root.rcUpdate;
    const choose = (id) => bridge.choose(id);
    const draw = (view) => api.render(root.document, view, choose);
    bridge.onView(draw);
    bridge.getView().then(draw).catch(() => {});
    root.document.addEventListener("keydown", (e) => {
      const id = api.escapeChoice(api.lastView);
      if (e.key === "Escape" && id) {
        e.preventDefault();
        choose(id);
      }
    });
  }
})(typeof window !== "undefined" ? window : null, function () {
  const MAX_BUTTONS = 3;
  const api = { lastView: null };

  function text(v) {
    return typeof v === "string" ? v : "";
  }

  // Escape picks the first non-primary button (Later / Hide), else the only one.
  api.escapeChoice = function (view) {
    const buttons = view && Array.isArray(view.buttons) ? view.buttons : [];
    const soft = buttons.find((b) => b && !b.primary);
    const pick = soft || (buttons.length === 1 ? buttons[0] : null);
    return pick && typeof pick.id === "string" ? pick.id : null;
  };

  api.render = function (doc, view, choose) {
    if (!doc) {
      return false;
    }
    api.lastView = view && typeof view === "object" ? view : null;
    const box = doc.getElementById("prompt");
    const title = doc.getElementById("title");
    const body = doc.getElementById("body");
    const actions = doc.getElementById("actions");
    if (!box || !title || !body || !actions) {
      return false;
    }
    if (!api.lastView) {
      box.hidden = true;
      return true;
    }
    box.hidden = false;
    box.className = "prompt " + (/^[a-z]{1,16}$/.test(text(view.kind)) ? view.kind : "info");
    title.textContent = text(view.title);
    body.textContent = text(view.body);
    while (actions.firstChild) {
      actions.removeChild(actions.firstChild);
    }
    // No autofocus: the window is shown inactive (never steals focus); the
    // buttons are in DOM order for Tab once the operator clicks into it.
    const buttons = Array.isArray(view.buttons) ? view.buttons.slice(0, MAX_BUTTONS) : [];
    for (const b of buttons) {
      if (!b || typeof b.id !== "string") {
        continue;
      }
      const el = doc.createElement("button");
      el.type = "button";
      el.className = b.primary ? "btn primary" : "btn";
      el.textContent = text(b.label);
      el.addEventListener("click", () => {
        if (typeof choose === "function") {
          choose(b.id);
        }
      });
      actions.appendChild(el);
    }
    return true;
  };

  return api;
});
