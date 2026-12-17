// extension.mjs - the firstboat extension of GitHub Copilot CLI: the first mate says something in a Copilot window the
// owner has open, and gets the answer to that message only.
//
// It runs inside the open session (joinSession). On load it listens on 127.0.0.1 (a free port) with a secret key of 64 hex
// digits, and writes the address to <firstboat home>/copilot-windows/<session id>.json, readable by the owner only
// (file 600, folder 700). The file goes when the process ends. firstboat home: FIRSTBOAT_HOME, else
// <CLAUDE_CONFIG_DIR or ~/.claude>/firstboat, as fb_common.home() has it.
//
// One JSON line in, one JSON line out: {key, op, ...} -> {ok: true, ...} or {ok: false, error, code}, as fb_copilot.py.
//   hello              the session id, idle or busy, whether a message of the first mate waits. Nothing of the conversation.
//   say {text, wait_seconds}   puts text in as a user message, marked "[from the first mate] " so the owner sees who wrote
//                      it; the reply is the text of the assistant messages that follow it, up to session.idle. Nothing else.
//                      A user message of the owner in between ends it: {state: "ended", ended: "the owner typed in the window"}.
//                      Not done in time: {state: "working"}, and "answer" gives it later.
//   answer {wait_seconds}      the last answer, from memory only; it is dropped once given.
//
// What it never does: answer a permission request, change a setting, write any file but the address file, print or log
// anything of the conversation (stdout may be the line to the CLI: nothing is written to it).
// Exit codes in "code": 2 bad input, 3 refused, 5 unreachable (as fb_common.py).
//
// UNTESTED with a real signed-in Copilot: it is tested with fake_sdk.mjs only. Every name of the SDK is in the adapter below.
// The names are those of Copilot CLI 1.0.128's own package (copilot-sdk/docs and its *.d.ts, read by the first mate): the import
// @microsoft/copilot-sdk/extension, which the CLI resolves itself; session.sessionId; session.send({prompt}); session.log; the
// events user.message (data.content, data.source, data.isAutopilotContinuation), assistant.message (data.content,
// data.parentToolCallId) and session.idle (data.aborted), with agentId on the event of a sub-agent. An extension runs in its
// own process and talks to the CLI over stdin and stdout: nothing is ever printed on stdout. A failed import or join is one
// line on stderr (Copilot keeps it in the extension's log), the start one line through session.log; never conversation text.

import crypto from "node:crypto";
import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";

// ---------------------------------------------------------------- the adapter: every touch of the Copilot SDK

const SDK_SPECIFIER = "@microsoft/copilot-sdk/extension";
const JOIN_OPTIONS = {};                 // no permission handler, no tools, no hooks: the window's own stay the owner's
const MARK = "[from the first mate] ";
const ECHOES_OWN_MESSAGE = true;         // send() gives a user.message event for our own message too

async function loadSdk() {
  // FB_COPILOT_SDK: a module file in place of the SDK (the tests load fake_sdk.mjs this way).
  const spec = process.env.FB_COPILOT_SDK ? pathToFileURL(path.resolve(process.env.FB_COPILOT_SDK)).href : SDK_SPECIFIER;
  return import(spec);
}

async function join(sdk) {
  return sdk.joinSession(JOIN_OPTIONS);
}

function sessionId(session) {
  return String(session.sessionId ?? "");
}

function sayInWindow(session, text) {
  // one line the owner sees in the window (session.log), never conversation text
  try {
    if (typeof session.log === "function") Promise.resolve(session.log(text)).catch(() => {});
  } catch {}
}

async function sendUserMessage(session, text) {
  await session.send({ prompt: text });
}

function onEvent(session, name, handler) {
  session.on(name, handler);
}

function dataOf(event) {
  return event && typeof event === "object" && event.data && typeof event.data === "object" ? event.data : {};
}

function fromSubAgent(event) {
  // an event of a sub-agent carries agentId beside data; its text and messages are not the window's own
  return Boolean(event && typeof event === "object" && event.agentId);
}

function typedByOwner(event) {
  // Only a message of the main agent that nothing injected is the owner's: data.source is set for injected ones (skill-...,
  // agent-<id>), data.isAutopilotContinuation marks autopilot. What source says for a typed message is not known: absent and
  // "user" count as typed.
  const data = dataOf(event);
  if (fromSubAgent(event) || data.isAutopilotContinuation) return false;
  return data.source === undefined || data.source === null || data.source === "" || data.source === "user";
}

function contentOf(event) {
  const data = event && typeof event === "object" && event.data && typeof event.data === "object" ? event.data : event;
  const content = data && typeof data === "object" ? data.content : data;
  return typeof content === "string" ? content : "";
}

// ---------------------------------------------------------------- the rest knows no SDK name

const BAD_INPUT = 2, REFUSED = 3, UNREACHABLE = 5;
const TEXT_MAX = 100000;                 // characters of the first mate's message
const ANSWER_MAX = 400000;               // characters of the answer kept in memory
const OWNER_TYPED = "the owner typed in the window";

function firstboatHome() {
  if (process.env.FIRSTBOAT_HOME) return path.resolve(process.env.FIRSTBOAT_HOME);
  const config = process.env.CLAUDE_CONFIG_DIR || path.join(os.homedir(), ".claude");
  return path.resolve(config, "firstboat");
}

function hash(text) {
  return crypto.createHash("sha256").update(String(text)).digest();
}

function sameKey(given, key) {
  return crypto.timingSafeEqual(hash(given), hash(key));   // same length always: no early end
}

class Window {
  constructor(session) {
    this.session = session;
    this.id = sessionId(session);
    this.key = crypto.randomBytes(32).toString("hex");
    this.state = "idle";                 // busy from a user message to session.idle
    this.wrongKeys = 0;
    this.pending = null;                 // {seenOwn, texts, done, ended, waiters}: the first mate's last message
    onEvent(session, "user.message", (event) => this.userMessage(event));
    onEvent(session, "assistant.message", (event) => this.assistantMessage(event));
    onEvent(session, "session.idle", (event) => this.idle(event));
  }

  userMessage(event) {
    if (fromSubAgent(event)) return;
    this.state = "busy";
    const pending = this.pending;
    if (!pending || pending.done) return;
    if (!pending.seenOwn && contentOf(event).startsWith(MARK)) {
      pending.seenOwn = true;            // our own message, echoed
      return;
    }
    if (!typedByOwner(event)) return;    // a skill, another agent or autopilot: not the owner
    pending.texts = [];                  // the owner typed: nothing more goes back
    this.finish(pending, OWNER_TYPED);
  }

  assistantMessage(event) {
    const pending = this.pending;
    if (!pending || pending.done || !pending.seenOwn) return;
    if (fromSubAgent(event) || dataOf(event).parentToolCallId) return;   // a sub-agent's text is not the answer
    const text = contentOf(event);
    if (text) pending.texts.push(text);
  }

  idle(event) {
    if (fromSubAgent(event)) return;
    this.state = "idle";
    const pending = this.pending;
    if (pending && !pending.done && pending.seenOwn) {
      pending.aborted = Boolean(dataOf(event).aborted);
      this.finish(pending, null);
    }
  }

  finish(pending, ended) {
    pending.done = true;
    pending.ended = ended;
    for (const wake of pending.waiters.splice(0)) wake();
  }

  waitFor(pending, seconds) {
    if (pending.done || !(seconds > 0)) return Promise.resolve();
    return new Promise((resolve) => {
      const timer = setTimeout(resolve, Math.min(seconds, 86400) * 1000);
      pending.waiters.push(() => { clearTimeout(timer); resolve(); });
    });
  }

  result(pending) {
    if (!pending.done) return { state: "working" };
    if (this.pending === pending) this.pending = null;     // given once, then gone
    if (pending.ended) return { state: "ended", ended: pending.ended };
    let text = pending.texts.join("\n\n");
    if (text.length > ANSWER_MAX) text = text.slice(0, ANSWER_MAX);
    return pending.aborted ? { state: "aborted", text, note: "the turn was aborted, not done" } : { state: "done", text };
  }

  async dispatch(request) {
    const op = request.op;
    const seconds = Number(request.wait_seconds ?? 0);
    if (op === "hello") {
      return { session: this.id, state: this.state, waiting: Boolean(this.pending && !this.pending.done),
               wrong_keys: this.wrongKeys };
    }
    if (op === "say") {
      const text = request.text;
      if (typeof text !== "string" || !text.trim()) throw refusal(BAD_INPUT, "say needs a text");
      if (text.length > TEXT_MAX) throw refusal(BAD_INPUT, "the text is longer than " + TEXT_MAX + " characters");
      if (this.pending && !this.pending.done) {
        throw refusal(REFUSED, "a message of the first mate still waits for its answer (answer " + this.id + ")");
      }
      if (this.state === "busy") {
        throw refusal(REFUSED, "the window is busy with a turn of the owner; try again when it is idle");
      }
      const pending = { seenOwn: !ECHOES_OWN_MESSAGE, texts: [], done: false, ended: null, waiters: [] };
      this.pending = pending;            // before send: the echo may come before send returns
      try {
        await sendUserMessage(this.session, MARK + text);
      } catch (error) {
        if (this.pending === pending) this.pending = null;
        throw refusal(UNREACHABLE, "the window did not take the message (" + (error && error.name || "Error") + ")");
      }
      await this.waitFor(pending, seconds);
      return Object.assign({ session: this.id }, this.result(pending));
    }
    if (op === "answer") {
      const pending = this.pending;
      if (!pending) throw refusal(REFUSED, "no message of the first mate waits for an answer in " + this.id);
      await this.waitFor(pending, seconds);
      return Object.assign({ session: this.id }, this.result(pending));
    }
    throw refusal(BAD_INPUT, "unknown call " + JSON.stringify(String(op)));
  }

  handle(socket) {
    let raw = Buffer.alloc(0);
    let answered = false;
    const reply = (record) => {
      if (answered) return;
      answered = true;
      socket.end(JSON.stringify(record) + "\n");
    };
    socket.setTimeout(30000, () => { if (!raw.includes(10)) socket.destroy(); });
    socket.on("error", () => {});
    socket.on("data", async (piece) => {
      if (answered || raw.includes(10)) return;
      raw = Buffer.concat([raw, piece]);
      if (raw.length > 2000000) return reply({ ok: false, error: "too long", code: BAD_INPUT });
      const end = raw.indexOf(10);
      if (end < 0) return;
      socket.setTimeout(0);
      let request;
      try {
        request = JSON.parse(raw.subarray(0, end).toString("utf8"));
      } catch {
        return reply({ ok: false, error: "SyntaxError", code: BAD_INPUT });
      }
      if (!request || typeof request !== "object" || !sameKey(request.key ?? "", this.key)) {
        this.wrongKeys += 1;
        return reply({ ok: false, error: "wrong key", code: REFUSED });
      }
      try {
        reply(Object.assign({ ok: true }, await this.dispatch(request)));
      } catch (error) {
        reply({ ok: false, error: error.refusal ? error.message : "failed", code: error.code || REFUSED });
      }
    });
  }
}

function refusal(code, message) {
  const error = new Error(message);
  error.code = code;
  error.refusal = true;
  return error;
}

function writePrivate(file, text) {
  const dir = path.dirname(file);
  fs.mkdirSync(dir, { recursive: true, mode: 0o700 });
  if (process.platform !== "win32") fs.chmodSync(dir, 0o700);
  const tmp = file + "." + process.pid + ".tmp";
  const handle = fs.openSync(tmp, "w", 0o600);
  try {
    fs.writeSync(handle, text);
  } finally {
    fs.closeSync(handle);
  }
  fs.renameSync(tmp, file);
}

function alive(pid) {
  try {
    process.kill(pid, 0);
    return true;
  } catch (error) {
    return error.code === "EPERM";
  }
}

function dropDeadFiles(folder, own) {
  // On Windows the CLI kills an extension at once, so an address file (with its key) stays behind: the files of windows whose
  // process is gone are deleted at every start.
  let names = [];
  try {
    names = fs.readdirSync(folder);
  } catch {
    return;
  }
  for (const name of names) {
    if (!name.endsWith(".json") || name === own) continue;
    const file = path.join(folder, name);
    try {
      const pid = Number(JSON.parse(fs.readFileSync(file, "utf8")).pid);
      if (Number.isInteger(pid) && pid > 0 && !alive(pid)) fs.unlinkSync(file);
    } catch {}
  }
}

async function main() {
  let sdk, session;
  try {
    sdk = await loadSdk();
    session = await join(sdk);
  } catch (error) {
    process.stderr.write("firstboat: the extension could not join the session (" + (error && error.name || "Error") + ": " +
                         String(error && error.message || "").slice(0, 200).replace(/\s+/g, " ") + ")\n");
    return;
  }
  const window = new Window(session);
  if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(window.id)) {   // no address file for a name that is no plain id
    sayInWindow(session, "The first mate cannot write to this window: its session id is not a plain id.");
    return;
  }
  const server = net.createServer((socket) => window.handle(socket));
  server.on("error", () => {});
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const file = path.join(firstboatHome(), "copilot-windows", window.id + ".json");
  dropDeadFiles(path.dirname(file), window.id + ".json");
  const address = { host: "127.0.0.1", port: server.address().port, key: window.key, pid: process.pid, session: window.id };
  writePrivate(file, JSON.stringify(address) + "\n");
  process.on("exit", () => {
    try {   // only while the file is still this process's: a newer window of the same session may have written its own
      if (JSON.parse(fs.readFileSync(file, "utf8")).key === window.key) fs.unlinkSync(file);
    } catch {}
  });
  if (process.listenerCount("SIGTERM") === 0) process.on("SIGTERM", () => process.exit(143));
  server.unref();        // the extension never keeps the window's process alive by itself
  sayInWindow(session, "The first mate can write to this window.");
}

main().catch((error) => {   // one line on stderr, which Copilot keeps in the extension's log; nothing on stdout
  try { process.stderr.write("firstboat: the extension stopped (" + (error && error.name || "Error") + ")\n"); } catch {}
});
