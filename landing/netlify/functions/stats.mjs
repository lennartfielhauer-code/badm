// Aggregates the recorded events for traction.html. Protected by the TRACTION_KEY environment variable.
import { getStore } from "@netlify/blobs";

const count = (map, key, n = 1) => map.set(key, (map.get(key) || 0) + n);
const sorted = (map) => [...map].sort((a, b) => b[1] - a[1]);

export default async (req) => {
  const key = Netlify.env.get("TRACTION_KEY");
  if (!key) return Response.json({ error: "TRACTION_KEY is not set in Netlify" }, { status: 403 });
  if (req.headers.get("x-key") !== key) return Response.json({ error: "Wrong key" }, { status: 401 });

  const { blobs } = await getStore("traction").list();
  const days = new Map(), visitors = new Set(), sources = new Map(), referrers = new Map();
  const formVisitors = new Set(), ctaVisitors = new Set(), startVisitors = new Set();
  const demoVisitors = new Set(), demoReadyVisitors = new Set();
  let views = 0;
  for (const { key: k } of blobs) {
    const [day, event, visitor, source, referrer] = k.split("/");
    if (!days.has(day)) days.set(day, { views: 0, visitors: new Set(), forms: 0 });
    const d = days.get(day);
    if (event === "view") {
      views++; d.views++; d.visitors.add(visitor);
      if (!visitors.has(visitor)) {
        // Attribute each visitor to the source of their first recorded visit.
        count(sources, source === "-" ? "direct" : source);
        if (referrer !== "-") count(referrers, referrer);
      }
      visitors.add(visitor);
    }
    if (event === "cta") ctaVisitors.add(visitor);
    if (event === "start") startVisitors.add(visitor);
    if (event === "demo") demoVisitors.add(visitor);
    if (event === "demo_ready") demoReadyVisitors.add(visitor);
    if (event === "form") { formVisitors.add(visitor); d.forms++; }
  }
  return Response.json({
    visitors: visitors.size,
    views,
    cta_clicks: ctaVisitors.size,
    form_starts: startVisitors.size,
    demo_starts: demoVisitors.size,
    demos_ready: demoReadyVisitors.size,
    forms: formVisitors.size,
    days: [...days].sort((a, b) => b[0].localeCompare(a[0]))
      .map(([day, d]) => ({ day, views: d.views, visitors: d.visitors.size, forms: d.forms })),
    sources: sorted(sources),
    referrers: sorted(referrers),
  });
};

export const config = { path: "/api/stats" };
