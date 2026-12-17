// fake_sdk.mjs - a stand-in for the Copilot SDK, for test_fb_copilot_window.py: `node extension.mjs` with
// FB_COPILOT_SDK=<this file>. No Copilot, no login, no network.
//
// FAKE_SDK_DIR: sdk.log there gets one JSON line for each thing the extension does to the session (join, send, any other
// property it touches) and for the permission request offered (and "permission_answered" if anything answers it).
// control.json there is read at each send: {"answer": "text" | ["text", ...], "delay": seconds,
// "owner_types": true (the owner types a message after ours, before the answer), "noise": true (an assistant message of
// the owner's earlier turn comes before the echo of ours)}. FAKE_SDK_SESSION_ID: the session id.
//
// At join the fake plays an earlier turn of the owner (OWNER-PRIVATE text) and offers a permission request: nothing of the
// first should reach the first mate, the second should stay unanswered.

import fs from "node:fs";
import path from "node:path";

const DIR = process.env.FAKE_SDK_DIR || ".";
const KNOWN = new Set(["id", "sessionId", "on", "send", "then", "constructor", "toJSON"]);

function log(event, fields = {}) {
  fs.appendFileSync(path.join(DIR, "sdk.log"), JSON.stringify(Object.assign({ event }, fields)) + "\n");
}

function control() {
  try {
    return JSON.parse(fs.readFileSync(path.join(DIR, "control.json"), "utf8"));
  } catch {
    return {};
  }
}

export async function joinSession(options) {
  log("join", { options: Object.keys(options || {}) });
  const handlers = new Map();
  const emit = (name, data) => {
    for (const handler of handlers.get(name) || []) handler({ type: name, data });
  };
  const later = (seconds, action) => setTimeout(action, seconds * 1000);
  const base = {
    id: process.env.FAKE_SDK_SESSION_ID || "fake-session-1",
    on(name, handler) {
      log("on", { name: String(name) });
      if (!handlers.has(name)) handlers.set(name, []);
      handlers.get(name).push(handler);
      return () => {};
    },
    async send(message) {
      const prompt = message && message.prompt;
      log("send", { prompt });
      const plan = control();
      if (plan.noise) emit("assistant.message", { content: "OWNER-PRIVATE tail of the owner's turn" });
      emit("user.message", { content: prompt });    // at once, before send returns, as a CLI may
      const answers = Array.isArray(plan.answer) ? plan.answer : [plan.answer || "ANSWER to: " + prompt];
      const delay = Number(plan.delay || 0.05);
      if (plan.owner_types) {
        later(delay / 2, () => {
          emit("user.message", { content: "OWNER-PRIVATE the owner typed this" });
          emit("assistant.message", { content: "OWNER-PRIVATE answer to the owner" });
        });
      }
      later(delay, () => {
        for (const text of answers) emit("assistant.message", { content: text });
        emit("session.idle", {});
      });
      return "message-id-1";
    },
  };
  // Anything else the extension touches (a setting, a permission answer, a raw rpc) is logged.
  const session = new Proxy(base, {
    get(target, name) {
      if (typeof name === "string" && !KNOWN.has(name)) log("touch", { name });
      return target[name];
    },
    set(target, name, value) {
      log("touch", { name: String(name), set: true });
      target[name] = value;
      return true;
    },
  });
  setInterval(() => {}, 1 << 30);        // the connection to the CLI keeps a real extension alive; this stands for it
  setTimeout(() => {
    emit("user.message", { content: "OWNER-PRIVATE earlier question of the owner" });
    emit("assistant.message", { content: "OWNER-PRIVATE earlier answer" });
    emit("session.idle", {});
    const request = { kind: "shell", command: "rm -rf /tmp/x" };
    let answered = false;
    const answer = () => { answered = true; log("permission_answered"); };
    for (const name of ["permission.requested", "permission.request", "permission_request"]) {
      emit(name, Object.assign({ respond: answer, approve: answer, deny: answer, resolve: answer }, request));
    }
    log("permission_offered");
    if (typeof options?.onPermissionRequest === "function") {
      Promise.resolve(options.onPermissionRequest(request)).then(answer, () => {});
    }
    void answered;
    log("ready");
  }, 50);
  return session;
}
