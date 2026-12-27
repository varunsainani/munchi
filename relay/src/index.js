// Munchi relay. Passes sealed frames between one phone and one laptop.
// It cannot read them: the pairing key never leaves the two devices.
import { DurableObject } from "cloudflare:workers";
import { codes } from "./asked.js";
import { google } from "./google.js";

export { Asked } from "./asked.js";

const ROLES = { phone: "laptop", laptop: "phone" };
const MAX_FRAME = 256 * 1024;

export class Room extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    ctx.setWebSocketAutoResponse(new WebSocketRequestResponsePair("ping", "pong"));
  }

  async fetch(request) {
    const role = new URL(request.url).searchParams.get("role");
    const [client, server] = Object.values(new WebSocketPair());

    // A reconnecting device replaces its own stale connection.
    for (const old of this.ctx.getWebSockets(role)) old.close(4000, "replaced");
    this.ctx.acceptWebSocket(server, [role]);

    const others = this.ctx.getWebSockets(ROLES[role]);
    server.send(JSON.stringify({ peer: others.length ? "up" : "down" }));
    for (const other of others) send(other, JSON.stringify({ peer: "up" }));
    return new Response(null, { status: 101, webSocket: client });
  }

  webSocketMessage(socket, frame) {
    if (typeof frame === "string") return;
    if (frame.byteLength > MAX_FRAME) return socket.close(1009, "frame too large");
    const [role] = this.ctx.getTags(socket);
    for (const other of this.ctx.getWebSockets(ROLES[role])) send(other, frame);
  }

  webSocketClose(socket) {
    // Answer the goodbye at once, or the device waits 10 seconds before it can reconnect.
    socket.close(1000, "bye");
    this.left(socket);
  }

  webSocketError(socket) {
    this.left(socket);
  }

  left(socket) {
    const [role] = this.ctx.getTags(socket);
    // If a newer connection already took this place, the device is still here.
    const replaced = this.ctx.getWebSockets(role).some((s) => s !== socket && s.readyState === WebSocket.OPEN);
    if (replaced) return;
    for (const other of this.ctx.getWebSockets(ROLES[role])) send(other, JSON.stringify({ peer: "down" }));
  }
}

function send(socket, data) {
  try {
    socket.send(data);
  } catch {
    // The other side is closing. It will reconnect by itself.
  }
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === "/") return new Response("Munchi relay is running.\n");
    if (url.pathname.startsWith("/ai/")) return google(request, env, url.pathname);
    if (url.pathname.startsWith("/codes/")) return codes(request, env, url.pathname);

    const room = url.pathname.match(/^\/r\/([0-9a-f]{32})$/)?.[1];
    if (!room || !(url.searchParams.get("role") in ROLES)) return new Response("Not found\n", { status: 404 });
    if (request.headers.get("Upgrade") !== "websocket") return new Response("Expected a WebSocket\n", { status: 426 });
    return env.ROOM.get(env.ROOM.idFromName(room)).fetch(request);
  },
};
