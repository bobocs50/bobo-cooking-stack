// fake_sdk.mjs - a stand-in for the Copilot SDK, for test_fb_copilot_window.py: `node extension.mjs` with
// FB_COPILOT_SDK=<this file>. No Copilot, no login, no network.
//
// FAKE_SDK_DIR: sdk.log there gets one JSON line for each thing the extension does to the session (join, send, any other
// property it touches) and for the permission request offered (and "permission_answered" if anything answers it).
// control.json there is read at each send: {"answer": "text" | ["text", ...], "delay": seconds,
// "owner_types": true (the owner types a message after ours, before the answer), "noise": true (an assistant message of
// the owner's earlier turn comes before the echo of ours), "injected": true (a skill's message, data.source "skill-x", and an
// autopilot continuation come in the middle: neither is the owner), "subagent": true (a sub-agent's user.message, its
// assistant.message with agentId, one with data.parentToolCallId, and its session.idle come in the middle), "aborted": true
// (session.idle has data.aborted), "own_source": a data.source for the echo of our own message}.
// FAKE_SDK_SESSION_ID: the session id (session.sessionId, as the real SDK has it). FAKE_SDK_FAIL=1: joinSession throws.
// session.log(text) is logged as "session_log".
//
// At join the fake plays an earlier turn of the owner (OWNER-PRIVATE text) and offers a permission request: nothing of the
// first should reach the first mate, the second should stay unanswered.

import fs from "node:fs";
import path from "node:path";

const DIR = process.env.FAKE_SDK_DIR || ".";
const KNOWN = new Set(["sessionId", "on", "send", "log", "then", "constructor", "toJSON"]);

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
  if (process.env.FAKE_SDK_FAIL) throw new Error("not attached to a session");
  const handlers = new Map();
  const emit = (name, data, extra = {}) => {
    for (const handler of handlers.get(name) || []) handler(Object.assign({ type: name, data }, extra));
  };
  const later = (seconds, action) => setTimeout(action, seconds * 1000);
  const base = {
    sessionId: process.env.FAKE_SDK_SESSION_ID || "fake-session-1",
    async log(text) {
      log("session_log", { text: String(text) });
    },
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
      const own = { content: prompt, messageId: "m-own" };
      if (plan.own_source !== undefined) own.source = plan.own_source;
      emit("user.message", own);    // at once, before send returns, as a CLI may
      const answers = Array.isArray(plan.answer) ? plan.answer : [plan.answer || "ANSWER to: " + prompt];
      const delay = Number(plan.delay || 0.05);
      if (plan.owner_types) {
        later(delay / 2, () => {
          emit("user.message", { content: "OWNER-PRIVATE the owner typed this" });
          emit("assistant.message", { content: "OWNER-PRIVATE answer to the owner" });
        });
      }
      if (plan.injected) {
        later(delay / 3, () => {
          emit("user.message", { content: "SKILL-TEXT injected", source: "skill-review" });
          emit("user.message", { content: "go on", source: "user", isAutopilotContinuation: true });
        });
      }
      if (plan.subagent) {
        later(delay / 3, () => {
          emit("user.message", { content: "SUBAGENT-TEXT task" }, { agentId: "agent-7" });
          emit("assistant.message", { content: "SUBAGENT-TEXT result" }, { agentId: "agent-7" });
          emit("assistant.message", { content: "SUBAGENT-TEXT tool child", parentToolCallId: "call-3" });
          emit("session.idle", { aborted: false }, { agentId: "agent-7" });
        });
      }
      later(delay, () => {
        for (const text of answers) emit("assistant.message", { content: text });
        emit("session.idle", { aborted: Boolean(plan.aborted) });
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
