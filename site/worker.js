// Joins the installer from its parts, because one stored file may only have 25 MB, and hands requests for a code to Munchi's server.
export default {
  async fetch(request, env, ctx) {
    const { pathname } = new URL(request.url);
    if (pathname === "/ask") return ask(request, env);
    if (pathname !== "/download/Munchi-Setup.exe") return env.ASSETS.fetch(request);
    if (request.method !== "GET" && request.method !== "HEAD") return new Response("Not allowed\n", { status: 405 });

    const get = (path) => env.ASSETS.fetch(new URL(path, request.url));
    const { size, parts, sha256 } = await (await get("/download/parts/list.json")).json();
    const headers = {
      "Content-Type": "application/vnd.microsoft.portable-executable",
      "Content-Disposition": 'attachment; filename="Munchi-Setup.exe"',
      "Content-Length": String(size),
      "Cache-Control": "no-cache",
      ETag: `"${sha256}"`,
      "X-Content-Type-Options": "nosniff",
    };
    if (request.method === "HEAD") return new Response(null, { headers });
    const { readable, writable } = new FixedLengthStream(size);
    ctx.waitUntil((async () => {
      for (const part of parts) await (await get(part)).body.pipeTo(writable, { preventClose: true });
      await writable.close();
    })().catch((error) => writable.abort(error).catch(() => {})));
    return new Response(readable, { headers });
  },
};

async function ask(request, env) {
  if (request.method !== "POST") return Response.redirect(new URL("/#get-code", request.url), 303);
  if (Number(request.headers.get("Content-Length") ?? 0) > 4000) return Response.json({ error: "That is too long." }, { status: 413 });
  // A page without its script sends a plain form.
  const plain = (request.headers.get("Content-Type") ?? "").startsWith("application/x-www-form-urlencoded");
  const body = plain ? JSON.stringify(Object.fromEntries(await request.formData())) : await request.text();
  const headers = { "CF-Connecting-IP": request.headers.get("CF-Connecting-IP") ?? "" };
  const reply = await env.MUNCHI.fetch("https://munchi/codes/ask", { method: "POST", headers, body });
  if (!plain) return reply;
  const words = reply.ok ? "Thank you. We'll write to you." : (await reply.json()).error;
  return new Response(`<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Munchi</title><link rel="stylesheet" href="/style.css"><body class="plain"><main class="reading"><h1>Munchi</h1><p class="intro">${words}</p><p><a href="/#get-code">Back</a></p></main></body></html>`, { status: reply.status, headers: { "Content-Type": "text/html; charset=utf-8" } });
}
