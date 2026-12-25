# Miami University Chicagoland Alumni — Events

Live site: **https://brendangreenlee.github.io/miami-chicagoland-events/**

An automatically refreshed listing of upcoming events and game watches,
sourced from the community's self-hosted Hi.Events instance
(`events.lakeshore.technology`) and served as a static site from GitHub
Pages.

## How it works

- `.github/workflows/refresh.yml` runs hourly (`cron: 0 * * * *`, plus manual
  `workflow_dispatch`).
- `scripts/build.py` (stdlib only) discovers published events through the
  Hi.Events public sitemap (`/sitemap.xml` → `/sitemap-events-N.xml`), then
  fetches full public data for each event from
  `GET /api/public/events/{id}`.
- It filters out past events, sorts upcoming ones, and commits a snapshot:
  `events.json` (normalized data) and `index.html` (rendered listing).
- GitHub Pages serves the committed `index.html` from `main`.

No API key is required and no secrets are stored in this repository: the
endpoints used are public. Client-side fetching is not possible because the
Hi.Events API restricts CORS to its own origin.

## Files

| Path | Purpose |
|---|---|
| `scripts/build.py` | Data fetch + render (one command, deterministic) |
| `events.json` | Committed snapshot (machine-readable) |
| `index.html` | Committed snapshot (what Pages serves) |

## Notes

- Refresh cadence: hourly. New or cancelled events appear/disappear within the hour.
- Future migration: the plan (issue tracking in the internal workspace) is to
  move CI to a self-hosted Forgejo Actions runner; this GitHub Actions cron is
  the interim until a repo-scoped runner exists for this repository.
