// The way to Google for friends with an invite code. The key is added here and never leaves the server.
//
// INVITES is a secret: { "<sha-256 of a code>": "name" }. Codes themselves are stored nowhere.

const LIVE = "/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent";
const ASK = "/v1beta/interactions";
const MODELS = new Set(["gemini-3.1-flash-lite", "gemini-3.5-flash-lite", "gemini-2.5-flash-lite", "gemini-transcribe-1"]);
const BIGGEST = 6 * 1024 * 1024; // a picture of the screen or half a minute of sound

const say = (status, words) => Response.json({ error: words }, { status });

async function guest(request, env) {
  const code = (request.headers.get("Authorization") ?? "").match(/^Bearer (MUNCHI(?:-[0-9A-Z]{4}){2})$/)?.[1];
  if (!code || !env.INVITES) return null;
  const hash = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(code));
  const name = [...new Uint8Array(hash)].map((b) => b.toString(16).padStart(2, "0")).join("");
  const invites = JSON.parse(env.INVITES);
  return Object.hasOwn(invites, name) ? invites[name] : null;
}

export async function google(request, env, path) {
  const name = await guest(request, env);
  if (name === null) return say(401, "This invite code is not valid.");
  if (!env.FRIENDS_GEMINI_KEY) return say(503, "The server has no key.");
  const base = env.GOOGLE ?? "https://generativelanguage.googleapis.com";
  const key = { "x-goog-api-key": env.FRIENDS_GEMINI_KEY };

  if (path === "/ai/check" && request.method === "GET") return Response.json({ name });

  if (path === "/ai/live") {
    if (request.headers.get("Upgrade") !== "websocket") return say(426, "Expected a WebSocket.");
    // Handing the answer on as it is joins the two ends. From then on the sound doesn't pass through this code.
    const answer = await fetch(base + LIVE, { headers: { ...key, Upgrade: "websocket" } });
    return answer.webSocket ? new Response(null, { status: 101, webSocket: answer.webSocket }) : say(502, `Google answered ${answer.status}.`);
  }

  if (path === "/ai/interactions" && request.method === "POST") {
    if (Number(request.headers.get("Content-Length") ?? 0) > BIGGEST) return say(413, "That is too big.");
    const text = await request.text();
    if (text.length > BIGGEST) return say(413, "That is too big.");
    let asked;
    try {
      asked = JSON.parse(text);
    } catch {
      return say(400, "That is not JSON.");
    }
    if (!MODELS.has(asked?.model)) return say(403, "Munchi doesn't use that model.");
    const answer = await fetch(base + ASK, { method: "POST", headers: { ...key, "Content-Type": "application/json" }, body: JSON.stringify({ ...asked, store: false }) });
    return new Response(answer.body, { status: answer.status, headers: { "Content-Type": answer.headers.get("Content-Type") ?? "application/json" } });
  }
  return say(404, "Not found.");
}
