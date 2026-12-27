// People who ask for an invite code on the website. Only the owner of the server can read the list.
//
// POST   /codes/ask          { name, contact, plan }   from the website
// GET    /codes/asked        the list                  with the secret OWNER_KEY
// DELETE /codes/asked/<id>   answered, forget it       with the secret OWNER_KEY
import { DurableObject } from "cloudflare:workers";

const PLANS = new Set(["Basic", "Plus", "Band"]);
const KEEP = 90 * 24 * 3600 * 1000, MOST = 300, PER_HOUR = 5;
const MAIL = /^[^\s@<>"']+@[^\s@<>"']+\.[^\s@<>"']{2,}$/, PHONE = /^\+?[\d ()-]{8,22}$/;

const say = (status, words) => Response.json(status < 400 ? { ok: words } : { error: words }, { status, headers: { "Cache-Control": "no-store" } });
const line = (words, most) => (typeof words === "string" ? words.normalize("NFC").replace(/[\p{C}\p{Zl}\p{Zp}]+/gu, " ").replace(/\s+/g, " ").trim().slice(0, most) : "");

export class Asked extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    ctx.storage.sql.exec("CREATE TABLE IF NOT EXISTS asked (id INTEGER PRIMARY KEY AUTOINCREMENT, at INTEGER, name TEXT, contact TEXT UNIQUE, plan TEXT)");
    this.lately = new Map(); // address -> times of the last hour, only in memory
  }

  async ask({ name, contact, plan }, address) {
    const now = Date.now(), times = (this.lately.get(address) ?? []).filter((t) => now - t < 3600e3), { sql } = this.ctx.storage;
    if (times.length >= PER_HOUR) return "busy";
    if (this.lately.size > 5000) this.lately.clear();
    this.lately.set(address, [...times, now]);
    this.forgetOld();
    const again = sql.exec("SELECT id FROM asked WHERE contact = ?", contact).toArray().length;
    if (!again && sql.exec("SELECT COUNT(*) AS n FROM asked").one().n >= MOST) return "full";
    sql.exec("INSERT INTO asked (at, name, contact, plan) VALUES (?, ?, ?, ?) ON CONFLICT (contact) DO UPDATE SET at = excluded.at, name = excluded.name, plan = excluded.plan", now, name, contact, plan);
    if (!(await this.ctx.storage.getAlarm())) await this.ctx.storage.setAlarm(now + KEEP + 1000);
    return "kept";
  }

  list() {
    this.forgetOld();
    return this.ctx.storage.sql.exec("SELECT id, at, name, contact, plan FROM asked ORDER BY at").toArray();
  }

  answered(id) {
    return this.ctx.storage.sql.exec("DELETE FROM asked WHERE id = ? RETURNING id", id).toArray().length;
  }

  forgetOld() {
    this.ctx.storage.sql.exec("DELETE FROM asked WHERE at < ?", Date.now() - KEEP);
  }

  // Nothing is kept longer than promised, even when nobody visits the site.
  async alarm() {
    this.forgetOld();
    const [first] = this.list();
    if (first) await this.ctx.storage.setAlarm(first.at + KEEP + 1000);
  }
}

async function owner(request, env) {
  const given = (request.headers.get("Authorization") ?? "").replace(/^Bearer /, "");
  if (!env.OWNER_KEY || !given) return false;
  const [a, b] = await Promise.all([given, env.OWNER_KEY].map((w) => crypto.subtle.digest("SHA-256", new TextEncoder().encode(w))));
  return crypto.subtle.timingSafeEqual(a, b);
}

export async function codes(request, env, path) {
  const desk = env.ASKED.get(env.ASKED.idFromName("desk"));

  if (path === "/codes/ask") {
    if (request.method !== "POST") return say(405, "Not allowed.");
    const text = await request.text();
    if (text.length > 2000) return say(413, "That is too long.");
    let asked;
    try {
      asked = JSON.parse(text) ?? {};
    } catch {
      return say(400, "That could not be read.");
    }
    if (asked.website) return say(200, "Thank you."); // people don't see this field, only programs fill it in
    const name = line(asked.name, 60), contact = line(asked.contact, 100), plan = asked.plan;
    if (name.length < 2) return say(400, "Please write your name.");
    if (!MAIL.test(contact) && !PHONE.test(contact)) return say(400, "Please write an email address or a WhatsApp number with its country code.");
    if (!PLANS.has(plan)) return say(400, "Please choose a plan.");
    const result = await desk.ask({ name, contact: contact.toLowerCase(), plan }, request.headers.get("CF-Connecting-IP") ?? "here");
    if (result === "busy") return say(429, "That was a lot of requests. Please try again in an hour.");
    if (result === "full") return say(503, "The list is full right now. Please try again in a few days.");
    return say(200, "Thank you.");
  }

  if (!(await owner(request, env))) return say(401, "Only for the owner.");
  if (path === "/codes/asked" && request.method === "GET") return Response.json(await desk.list(), { headers: { "Cache-Control": "no-store" } });
  const id = path.match(/^\/codes\/asked\/(\d{1,9})$/)?.[1];
  if (id && request.method === "DELETE") return (await desk.answered(Number(id))) ? say(200, "Forgotten.") : say(404, "Not in the list.");
  return say(404, "Not found.");
}
