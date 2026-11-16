# Athenika landing page

Single-file page (logo and favicon are embedded, no AI calls). Hosted on Netlify, linked to this GitHub repo with
base directory `landing`, so every push to `main` redeploys it. The interest form uses Netlify Forms.

Traction counter (no extra account, no cookies, no IPs):
- `netlify/functions/hit.mjs` (`POST /api/hit`) stores each event (view, cta, form) in Netlify Blobs.
- `netlify/functions/stats.mjs` (`GET /api/stats`) aggregates them; needs the env var `TRACTION_KEY` in Netlify.
- `traction.html` shows the numbers. Opening it marks the browser as the team's own, so its visits are not counted;
  `?notrack=1` on the landing page does the same.
- Campaign links: add `?ref=<name>` (e.g. `?ref=wave3`) to see visitors per campaign.

Setup (once): Netlify → site → Site configuration → Build & deploy → Link repository → GitHub
`lennartfielhauer-code/badm`, branch `main`, base directory `landing`, build command empty, publish directory `.`
(netlify.toml sets it). Then Site configuration → Environment variables → `TRACTION_KEY` = a password of your choice,
and Deploys → Trigger deploy. Form detection stays enabled; submissions appear under Forms → interest.
