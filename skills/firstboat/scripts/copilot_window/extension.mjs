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

import crypto from "node:crypto";
import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";

// ---------------------------------------------------------------- the adapter: every touch of the Copilot SDK

// CHECK ON THE LAPTOP against copilot-sdk/docs/extensions.md (and examples.md, agent-author.md) of the installed package:
// the import name, joinSession and its options, the session id, send, and the event names and their fields.
const SDK_SPECIFIER = "@github/copilot-sdk";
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
  return String(session.sessionId ?? session.id ?? "");
}

async function sendUserMessage(session, text) {
  await session.send({ prompt: text });
}

function onEvent(session, name, handler) {
  session.on(name, handler);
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
    onEvent(session, "session.idle", () => this.idle());
  }

  userMessage(event) {
    this.state = "busy";
    const pending = this.pending;
    if (!pending || pending.done) return;
    if (!pending.seenOwn && contentOf(event).startsWith(MARK)) {
      pending.seenOwn = true;            // our own message, echoed
      return;
    }
    pending.texts = [];                  // the owner typed: nothing more goes back
    this.finish(pending, OWNER_TYPED);
  }

  assistantMessage(event) {
    const pending = this.pending;
    if (!pending || pending.done || !pending.seenOwn) return;
    const text = contentOf(event);
    if (text) pending.texts.push(text);
  }

  idle() {
    this.state = "idle";
    const pending = this.pending;
    if (pending && !pending.done && pending.seenOwn) this.finish(pending, null);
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
    return { state: "done", text };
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

async function main() {
  const sdk = await loadSdk();
  const session = await join(sdk);
  const window = new Window(session);
  if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(window.id)) return;   // no address file for a name that is no plain id
  const server = net.createServer((socket) => window.handle(socket));
  server.on("error", () => {});
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const file = path.join(firstboatHome(), "copilot-windows", window.id + ".json");
  const address = { host: "127.0.0.1", port: server.address().port, key: window.key, pid: process.pid, session: window.id };
  writePrivate(file, JSON.stringify(address) + "\n");
  process.on("exit", () => {
    try {   // only while the file is still this process's: a newer window of the same session may have written its own
      if (JSON.parse(fs.readFileSync(file, "utf8")).key === window.key) fs.unlinkSync(file);
    } catch {}
  });
  if (process.listenerCount("SIGTERM") === 0) process.on("SIGTERM", () => process.exit(143));
  server.unref();        // the extension never keeps the window's process alive by itself
}

main().catch(() => {});  // nothing printed: the window stays as it was
