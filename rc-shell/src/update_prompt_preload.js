// rc-shell/src/update_prompt_preload.js
//
// REL-4: preload for the update prompt window ONLY (update_prompt.html).
// Least privilege, the toggle_preload.js pattern: the page gets exactly the
// prompt protocol - read the view, send one choice, hear view changes - never
// the overlay bridge in ./preload.js, and never the raw ipcRenderer. main.js
// (update_ui.createPromptController) accepts a choice only from this window's
// own webContents and only one of update_ui.CHOICES.
//
// ASCII only.

"use strict";

const { contextBridge, ipcRenderer } = require("electron");

function plain(view) {
  // Only data crosses: a view is {kind, title, body, buttons[{id, label, primary}]}.
  if (!view || typeof view !== "object") {
    return null;
  }
  const buttons = Array.isArray(view.buttons) ? view.buttons.slice(0, 3).map((b) => ({
    id: String(b && b.id),
    label: String(b && b.label),
    primary: !!(b && b.primary),
  })) : [];
  return { kind: String(view.kind), title: String(view.title), body: String(view.body), buttons };
}

contextBridge.exposeInMainWorld("rcUpdate", {
  // -> Promise<view | null>
  getView: () => ipcRenderer.invoke("rc-shell:update-prompt:get").then(plain),
  // choice: "restart" | "later" | "dismiss" (one-way)
  choose: (choice) => ipcRenderer.send("rc-shell:update-prompt:choice", { choice: String(choice) }),
  // cb(view | null) on every change.
  onView: (cb) => {
    ipcRenderer.on("rc-shell:update-prompt:view", (_event, view) => {
      try {
        cb(plain(view));
      } catch (_e) {
        // a page-side render error must not break the bridge
      }
    });
  },
});
