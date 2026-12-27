// Runs the real Worker on this computer against a pretend Google: npm test
import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { createServer } from "node:http";
import { WebSocket, WebSocketServer } from "ws";

const KEY = "secret-key-that-must-never-be-seen", CODE = "MUNCHI-TEST-2222", PORT = 8791;
const seen = [];
const server = createServer((request, response) => {
  let body = "";
  request.on("data", (d) => (body += d)).on("end", () => {
    seen.push({ path: request.url, key: request.headers["x-goog-api-key"], auth: request.headers.authorization, body });
    response.writeHead(200, { "Content-Type": "application/json", "x-debug-key": KEY }).end(JSON.stringify({ steps: [], heard: JSON.parse(body).input }));
  });
});
const sockets = new WebSocketServer({ server });
sockets.on("connection", (socket, request) => {
  seen.push({ path: request.url, key: request.headers["x-goog-api-key"], auth: request.headers.authorization });
  socket.on("message", (data, binary) => socket.send(binary ? data : `google heard ${data}`));
});
await new Promise((done) => server.listen(0, "127.0.0.1", done));

const invites = JSON.stringify({ [createHash("sha256").update(CODE).digest("hex")]: "Test guest" });
const worker = spawn("npx", ["wrangler", "dev", "--port", String(PORT), "--var", `GOOGLE:http://127.0.0.1:${server.address().port}`, `FRIENDS_GEMINI_KEY:${KEY}`, `INVITES:${invites}`], { stdio: ["ignore", "pipe", "pipe"], detached: true });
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
check("the key was never seen outside", !all.join(" ").includes(KEY));

process.kill(-worker.pid);
server.close();
console.log(wrong ? `\n${wrong} wrong\n${log.slice(-1500)}` : "\nall fine");
process.exit(wrong ? 1 : 0);
