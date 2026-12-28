// Runs the real Worker on this computer against a pretend Google: npm test
import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { createServer } from "node:http";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { WebSocket, WebSocketServer } from "ws";

const KEY = "secret-key-that-must-never-be-seen", CODE = "MUNCHI-TEST-2222", PORT = 8791, OWNER = "only-the-owner-has-this";
const seen = [];
const server = createServer((request, response) => {
  let body = "";
  request.on("data", (d) => (body += d)).on("end", () => {
    seen.push({ path: request.url, key: request.headers["x-goog-api-key"], auth: request.headers.authorization, body });
    if (JSON.parse(body).stream) {  // an answer that is still being written
      response.writeHead(200, { "Content-Type": "text/event-stream" }).write('data: {"delta":{"type":"text","text":"first"}}\n\n');
      return setTimeout(() => response.end('data: {"event_type":"interaction.completed"}\n\n'), 1500);
    }
    response.writeHead(200, { "Content-Type": "application/json", "x-debug-key": KEY }).end(JSON.stringify({ steps: [], heard: JSON.parse(body).input }));
  });
});
const sockets = new WebSocketServer({ server });
sockets.on("connection", (socket, request) => {
  seen.push({ path: request.url, key: request.headers["x-goog-api-key"], auth: request.headers.authorization });
  socket.on("message", (data, binary) => socket.send(binary ? data : `google heard ${data}`));
});
await new Promise((done) => server.listen(0, "127.0.0.1", done));

const store = mkdtempSync(join(tmpdir(), "munchi-relay-"));
const invites = JSON.stringify({ [createHash("sha256").update(CODE).digest("hex")]: "Test guest" });
const worker = spawn("npx", ["wrangler", "dev", "--port", String(PORT), "--var", `GOOGLE:http://127.0.0.1:${server.address().port}`, `FRIENDS_GEMINI_KEY:${KEY}`, `INVITES:${invites}`, `OWNER_KEY:${OWNER}`, "--persist-to", store], { stdio: ["ignore", "pipe", "pipe"], detached: true });
let log = "";
for (const out of [worker.stdout, worker.stderr]) out.on("data", (d) => (log += d));
const at = `http://127.0.0.1:${PORT}`;
for (let i = 0; i < 80; i++) {
  if (await fetch(at).then((r) => r.ok, () => false)) break;
  await new Promise((r) => setTimeout(r, 250));
}

let wrong = 0;
const check = (name, ok, more = "") => { wrong += !ok; console.log(ok ? "ok   " : "WRONG", name, ok ? "" : more); };
const all = [];
const ask = async (path, { code = CODE, ...rest } = {}) => {
  const reply = await fetch(at + path, { ...rest, headers: { ...(code ? { Authorization: `Bearer ${code}` } : {}), ...rest.headers } });
  const text = await reply.text();
  all.push(text, ...[...reply.headers].flat());
  return { status: reply.status, text };
};
const post = (model, more) => ({ method: "POST", body: JSON.stringify({ model, input: "hello", store: true }), ...more });

check("a valid code is greeted by name", (await ask("/ai/check")).text === '{"name":"Test guest"}');
for (const [name, code] of [["no code", ""], ["a wrong code", "MUNCHI-AAAA-BBBB"], ["a small letter", CODE.toLowerCase()], ["__proto__", "__proto__"], ["half a code", "MUNCHI-TEST"]])
  for (const [path, options] of [["/ai/check", {}], ["/ai/interactions", post("gemini-3.1-flash-lite")]]) check(`${name} is refused at ${path}`, (await ask(path, { ...options, code })).status === 401);
check("nothing reached Google without a code", seen.length === 0);

const good = await ask("/ai/interactions", post("gemini-3.1-flash-lite"));
check("a question reaches Google with the key", good.status === 200 && seen[0].key === KEY && JSON.parse(seen[0].body).input === "hello", good.text);
check("the code itself is not passed on", !seen[0].auth);
check("Google is told not to keep it", JSON.parse(seen[0].body).store === false);
const began = Date.now(), writing = await fetch(at + "/ai/interactions", { method: "POST", headers: { Authorization: `Bearer ${CODE}` }, body: JSON.stringify({ model: "gemini-3.5-flash-lite", stream: true }) });
const pieces = [];
for await (const piece of writing.body) pieces.push([Date.now() - began, Buffer.from(piece).toString()]);
check("code arrives while it is being written", pieces[0][0] < 1200 && pieces[0][1].includes("first") && pieces.at(-1)[0] >= 1400 && pieces.at(-1)[1].includes("completed"), JSON.stringify(pieces));
check("other models are refused", (await ask("/ai/interactions", post("gemini-9-expensive"))).status === 403);
check("broken words are refused", (await ask("/ai/interactions", { method: "POST", body: "{" })).status === 400);
check("too much is refused", (await ask("/ai/interactions", { method: "POST", body: "x".repeat(6 * 1024 * 1024 + 1) })).status === 413);
check("other doors are closed", (await ask("/ai/v1beta/models")).status === 404 && (await ask("/ai/")).status === 404);

const live = (code) => new Promise((done) => {
  const socket = new WebSocket(`ws://127.0.0.1:${PORT}/ai/live`, { headers: { Authorization: `Bearer ${code}` } });
  const got = [];
  socket.on("open", () => { socket.send("hello"); socket.send(Buffer.from([1, 2, 3])); });
  socket.on("message", (d) => { got.push(d.toString("latin1")); if (got.length === 2) { socket.close(); done(got); } });
  socket.on("unexpected-response", (_, r) => done(r.statusCode)).on("error", () => {});
});
const heard = await live(CODE);
all.push(...[heard].flat().map(String));
check("live voice goes both ways", heard[0] === "google heard hello" && heard[1] === "\x01\x02\x03", String(heard));
check("live voice uses the hidden key", seen.at(-1).key === KEY && !seen.at(-1).auth && !seen.at(-1).path.includes("key"));
check("live voice needs a code", (await live("MUNCHI-AAAA-BBBB")) === 401);
check("the relay for phones still works", (await fetch(`${at}/r/${"a".repeat(32)}?role=phone`)).status === 426);

// People who ask for a code on the website
const wish = (more, from) => fetch(`${at}/codes/ask`, { method: "POST", headers: from ? { "CF-Connecting-IP": from } : {}, body: typeof more === "string" ? more : JSON.stringify({ name: "Sara", contact: "sara@example.com", plan: "Basic", ...more }) }).then(async (r) => ({ status: r.status, ...(await r.json()) }));
const list = (key = OWNER, more = "", method = "GET") => fetch(`${at}/codes/asked${more}`, { method, headers: key ? { Authorization: `Bearer ${key}` } : {} });
check("someone can ask for a code", (await wish()).status === 200);
for (const [name, more] of [["no name", { name: " " }], ["no way to answer", { contact: "call me" }], ["a made-up plan", { plan: "Gold" }], ["a name that is a list", { name: ["x"] }], ["broken words", "{"], ["nothing", "null"], ["a very long text", "x".repeat(3000)]])
  check(`${name} is refused`, [400, 413].includes((await wish(more, "10.0.0.2")).status));
check("a program that fills in everything is not kept", (await wish({ website: "http://x", contact: "bot@example.com" }, "10.0.0.2")).status === 200);
check("a phone number works, and hidden signs are taken out", (await wish({ name: "Ali\u001b[2J\nKhan", contact: "+92 300 0000000", plan: "Plus" }, "10.0.0.3")).status === 200);
check("asking again changes the plan", (await wish({ contact: "SARA@example.com", plan: "Plus" }, "10.0.0.3")).status === 200);
check("the list needs the owner's key", (await list("")).status === 401 && (await list("wrong")).status === 401 && (await list(CODE)).status === 401);
const people = await (await list()).json();
check("the owner sees both, each once", people.length === 2 && people.every((p) => p.plan === "Plus") && people.map((p) => p.name).sort().join() === "Ali [2J Khan,Sara", JSON.stringify(people));
check("nobody else can remove one", (await list("wrong", `/${people[0].id}`, "DELETE")).status === 401);
check("an answered one is forgotten", (await list(OWNER, `/${people[0].id}`, "DELETE")).status === 200 && (await list(OWNER, `/${people[0].id}`, "DELETE")).status === 404 && (await (await list()).json()).length === 1);
const many = [];
for (let i = 0; i < 6; i++) many.push((await wish({ contact: `n${i}@example.com` }, "10.0.0.9")).status);
check("six in an hour from one place are too many", many.join() === "200,200,200,200,200,429", many.join());
check("the key was never seen outside", !all.join(" ").includes(KEY));

process.kill(-worker.pid);
rmSync(store, { recursive: true, force: true });
server.close();
console.log(wrong ? `\n${wrong} wrong\n${log.slice(-1500)}` : "\nall fine");
process.exit(wrong ? 1 : 0);
