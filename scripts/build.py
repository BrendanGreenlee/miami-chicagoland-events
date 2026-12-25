#!/usr/bin/env python3
"""Build the events snapshot from the self-hosted Hi.Events instance.

Data sources (all public, keyless, verified 2026-12-25):
  1. https://events.lakeshore.technology/sitemap.xml      -> sitemap index
  2. .../sitemap-events-N.xml                             -> /event/{id}/{slug} URLs
  3. .../api/public/events/{id}                           -> full public event data

CORS on the API is locked to the Hi.Events origin, so data must be
aggregated server-side (this script) rather than fetched in the browser.

Outputs (committed by the workflow so GitHub Pages serves them):
  events.json  - normalized event list (machine readable)
  index.html   - rendered static listing
"""

import html
import json
import re
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

BASE = "https://events.lakeshore.technology"
UA = {"User-Agent": "miami-chicagoland-events/1.0 (site refresh; contact: greenleebt@gmail.com)"}


def fetch_json(path, retries=3):
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(BASE + path, headers={**UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"fetch_json failed for {path}: {last}")


def fetch_text(path, retries=3):
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(BASE + path, headers=UA)
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode("utf-8")
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"fetch_text failed for {path}: {last}")


def discover_event_ids():
    """Sitemap index -> event sitemaps -> /event/{id}/{slug} URLs."""
    index = fetch_text("/sitemap.xml")
    parts = re.findall(r"<loc>([^<]+)</loc>", index)
    event_maps = [p for p in parts if "sitemap-events" in p]
    ids = {}
    for path in event_maps:
        xml = fetch_text(path[len(BASE):] if path.startswith(BASE) else path)
        for loc in re.findall(r"<loc>([^<]+)</loc>", xml):
            m = re.search(r"/event/(\d+)/([\w-]+)", loc)
            if m:
                ids[int(m.group(1))] = {"id": int(m.group(1)), "slug": m.group(2), "url": loc}
    return ids


def plain_description(markdown, limit=320):
    """Markdown -> compact plain text: drop headings, keep bullets, collapse."""
    if not markdown:
        return ""
    lines_out = []
    for line in markdown.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("#"):
            continue  # headings duplicate the title
        if s.startswith("-") or s.startswith("* "):
            s = "• " + re.sub(r"^[-*]\s*", "", s)
        s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)  # bold
        s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)  # links
        s = re.sub(r"[*_`]", "", s)
        lines_out.append(s)
    text = " "
    text = " ".join(lines_out).strip()
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0] + "…"
    return text


def strip_leading_heading(text):
    if not text:
        return ""
    return re.sub(r"^\s*#{1,6}\s+[^\n]+\n?", "", text, count=1).strip()


def normalize(raw):
    loc = (raw.get("location_settings") or {})
    settings = raw.get("settings") or {}
    images = raw.get("images") or []
    cover = None
    for img in images:
        if img.get("type") == "EVENT_COVER" or cover is None:
            cover = img.get("url")
            if img.get("type") == "EVENT_COVER":
                break
    products = []
    for cat in raw.get("product_categories") or []:
        for prod in cat.get("products") or []:
            price = prod.get("price")
            products.append({
                "title": prod.get("title"),
                "price": 0 if price is None else price,
                "currency": raw.get("currency", "USD"),
                "sold_out": bool(prod.get("is_sold_out")),
                "type": prod.get("type"),
            })
    occs = raw.get("occurrences") or []
    return {
        "id": raw.get("id"),
        "title": raw.get("title"),
        "slug": raw.get("slug"),
        "url": f"{BASE}/event/{raw.get('id')}/{raw.get('slug')}",
        "status": raw.get("status"),
        "lifecycle_status": raw.get("lifecycle_status"),
        "start_at": raw.get("start_date"),
        "end_at": raw.get("end_date"),
        "timezone": raw.get("timezone"),
        "category": raw.get("category"),
        "cover_image": cover,
        "seo_title": settings.get("seo_title"),
        "maps_url": settings.get("maps_url") or loc.get("maps_url"),
        "address": (loc.get("location_details") or {}).get("address"),
        "location": loc.get("location"),
        "products": products,
        "description": raw.get("description"),
        "description_preview": raw.get("description_preview"),
        "organizer_name": (raw.get("organizer") or {}).get("name"),
        "occurrences": [
            {"start_at": o.get("start_date"), "end_at": o.get("end_date")}
            for o in occs if o.get("start_date")
        ],
    }


def fmt_date(iso, tz_name):
    if not iso:
        return None
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return dt.astimezone(ZoneInfo(tz_name or "UTC"))
    except Exception:
        return None


def product_line(products, currency):
    if not products:
        return None
    main = products[0]
    title = main["title"] or ""
    if main["price"] == 0:
        return html.escape(title or "Free")
    return f"{html.escape(title)} &middot; ${main['price']:.0f} {currency}"


def render_page(events, generated_at):
    now = fmt_date(generated_at, "America/Chicago") or datetime.now(timezone.utc)
    cards = []
    for ev in events:
        start = fmt_date(ev["start_at"], ev["timezone"])
        end = fmt_date(ev["end_at"], ev["timezone"])
        desc_src = plain_description(ev.get("description") or ("" if ev.get("description_preview") is None else re.sub(r"^\s*#{1,6}[^\n]*", "", ev.get("description_preview") or "")))
        desc = desc_src.strip()
        if len(desc) > 220:
            desc = desc[:220].rsplit(" ", 1)[0] + "…"
        when = ""
        if start:
            day = start.strftime("%A, %B %-d, %Y").replace(" 0", " ")
            time_s = f"{start.strftime('%-I:%M %p')}"
            if end and start.date() == end.date():
                time_s += f" – {end.strftime('%-I:%M %p')}"
            elif end:
                time_s += f" – {end.strftime('%a %-I:%M %p')}"
            when = f"{day} &middot; {time_s} ({html.escape(ev['timezone'])})"
        prod = product_line(ev["products"], ev.get("currency", "USD"))
        img = ev.get("cover_image")
        cover = f'<img class="cover" src="{html.escape(img)}" alt="" loading="lazy">' if img else ""
        extra = ""
        if ev.get("maps_url"):
            extra += f' <a class="map" href="{html.escape(ev["maps_url"])}">Map ↗</a>'
        cards.append(f"""
      <article class="card">
        {cover}
        <div class="body">
          <h2><a href="{html.escape(ev['url'])}">{html.escape(ev['title'])}</a></h2>
          <p class="when">{when}{extra}</p>
          <p class="desc">{html.escape(desc)}</p>
          {f'<p class="prod">{prod}</p>' if prod else ''}
          <a class="cta" href="{html.escape(ev['url'])}">Event page &amp; RSVP ↗</a>
        </div>
      </article>""")
    if not cards:
        cards = ['<div class="empty"><p>No upcoming events right now.</p><p>Adds appear here within the hour once they are published on Hi.Events.</p></div>']
    return PAGE.format(
        generated=now.strftime("%A, %B %-d, %Y at %-I:%M %p CT"),
        count=len(events),
        cards="".join(cards),
    )


PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Miami University Chicagoland Alumni — Events</title>
<meta name="description" content="Upcoming events for Miami University Chicagoland Alumni. Ticketing via Hi.Events; this listing refreshes hourly.">
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><text y='.9em' font-size='90'>🦾</text></svg>">
<style>
:root {{ --ink:#1f2937; --muted:#6b7280; --accent:#7c3aed; --bg:#FDFBF7; --card:#ffffff; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; font:16px/1.6 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; color:var(--ink); background:var(--bg); }}
header {{ background:#0F172A; color:#fff; padding:2.2rem 1rem 1.8rem; text-align:center; }}
header h1 {{ margin:0 0 .3rem; font-size:1.7rem; }}
header p {{ margin:0; color:#c7d2fe; font-size:.95rem; }}
main {{ max-width:760px; margin:0 auto; padding:1.5rem 1rem 3rem; }}
.card {{ background:var(--card); border:1px solid #e5e7eb; border-radius:12px; overflow:hidden; margin:1.2rem 0; box-shadow:0 1px 3px rgb(0 0 0 / .06); }}
.card .cover {{ width:100%; max-height:280px; object-fit:cover; display:block; }}
.card .body {{ padding:1.1rem 1.3rem 1.3rem; }}
.card h2 {{ margin:.1rem 0 .35rem; font-size:1.22rem; }}
.card h2 a {{ color:var(--ink); text-decoration:none; }}
.card h2 a:hover {{ color:var(--accent); }}
.when {{ margin:.2rem 0; font-weight:600; color:var(--accent); }}
.map {{ font-weight:500; margin-left:.5rem; }}
.desc {{ margin:.5rem 0; color:#374151; }}
.prod {{ margin:.2rem 0; color:var(--muted); font-size:.92rem; }}
.cta {{ display:inline-block; margin-top:.5rem; color:var(--accent); font-weight:600; text-decoration:none; }}
.cta:hover {{ text-decoration:underline; }}
.empty {{ text-align:center; color:var(--muted); padding:3rem 1rem; }}
footer {{ text-align:center; color:var(--muted); font-size:.85rem; padding:0 1rem 2.5rem; }}
footer a {{ color:var(--muted); }}
.updated {{ text-align:center; color:var(--muted); font-size:.85rem; margin:.2rem 0 0; }}
</style>
</head>
<body>
<header>
  <h1>Miami University Chicagoland Alumni</h1>
  <p>Upcoming events &amp; game watches</p>
</header>
<main>
{cards}
</main>
<footer>
  <p class="updated">Last refreshed: {generated} &middot; {count} upcoming event(s)</p>
  <p><a href="https://events.lakeshore.technology" rel="noopener">events.lakeshore.technology</a> &middot; Ticketing by Hi.Events</p>
</footer>
</body>
</html>
"""


def verify_image(url):
    """Return True only if the URL actually serves image bytes.

    The self-hosted Hi.Events /storage/* URLs can 404 even though the API
    lists them; never ship a broken cover to the page.
    """
    if not url:
        return False
    try:
        req = urllib.request.Request(url, headers=UA, method="HEAD")
        with urllib.request.urlopen(req, timeout=15) as r:
            ctype = (r.headers.get("Content-Type") or "").lower()
            return r.status == 200 and ctype.startswith("image/")
    except Exception:
        return False


def main():
    ids = discover_event_ids()
    if not ids:
        raise RuntimeError("no events discovered in sitemap")
    events = []
    for evt_id in sorted(ids):
        raw = fetch_json(f"/api/public/events/{evt_id}")
        evt = normalize(raw["data"])
        if evt["cover_image"] and not verify_image(evt["cover_image"]):
            evt["cover_image_unavailable"] = evt.pop("cover_image")
        events.append(evt)
    cutoff = datetime.now(timezone.utc) - timedelta(hours=6)
    live = [e for e in events if e["status"] == "LIVE"]
    upcoming, past = [], []
    for e in live:
        end = fmt_date(e["end_at"] or e["start_at"], e["timezone"] or "UTC")
        (upcoming if end and end.astimezone(timezone.utc) >= cutoff else past).append(e)
    upcoming.sort(key=lambda e: e["start_at"] or "9999")
    generated = datetime.now(timezone.utc).isoformat(timespec="seconds")
    snapshot = {
        "source": BASE,
        "generated_at": generated,
        "discovered_event_ids": sorted(ids),
        "upcoming": upcoming,
        "past": past,
    }
    with open("events.json", "w") as f:
        json.dump(snapshot, f, indent=2, ensure_ascii=False)
        f.write("\n")
    with open("index.html", "w") as f:
        f.write(render_page(upcoming, generated))
    print(f"OK: {len(ids)} events discovered, {len(upcoming)} upcoming, {len(past)} past")


if __name__ == "__main__":
    main()
