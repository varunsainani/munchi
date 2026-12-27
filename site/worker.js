// Delivers the page, and joins the installer from its parts, because one stored file may only have 25 MB.
export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url), { pathname } = url;
    if (url.protocol === "http:" && url.hostname.endsWith(".dev")) {
      url.protocol = "https:"; // browsers refuse programs that arrive without it
      return Response.redirect(url.href, 301);
    }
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
