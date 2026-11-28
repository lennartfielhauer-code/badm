// Records one landing-page event (view, cta, start, form, demo, demo_ready) as an empty blob whose key carries the data.
// No IPs, no cookies: the visitor id is a random string from the visitor's localStorage.
import { getStore } from "@netlify/blobs";

const EVENTS = new Set(["view", "cta", "start", "form", "demo", "demo_ready"]);
const clean = (value) => String(value || "").toLowerCase().replace(/[^a-z0-9.-]/g, "").slice(0, 40) || "-";

export default async (req) => {
  if (req.method !== "POST") return new Response("Method not allowed", { status: 405 });
  let data;
  try {
    data = JSON.parse(await req.text());
  } catch {
    return new Response("Bad request", { status: 400 });
  }
  if (!EVENTS.has(data.e)) return new Response("Bad request", { status: 400 });
  const day = new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York" }).format(new Date());
  const rand = Math.random().toString(36).slice(2, 8);
  const key = [day, data.e, clean(data.v), clean(data.src), clean(data.r), `${Date.now()}${rand}`].join("/");
  await getStore("traction").set(key, "");
  return new Response(null, { status: 204 });
};

export const config = { path: "/api/hit" };
