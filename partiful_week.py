#!/usr/bin/env python3
"""
partiful_week.py — Partiful Event Aggregator

Scrapes partiful.com/explore/<city> using a headless browser, clicks through
every category tab and carousel section to collect all public events, then
filters to the target city and prints them chronologically.

Output:
    - Rich table printed to the terminal
    - partiful_events.md written to the current directory (full links, grouped by day)

Usage:
    python partiful_week.py                    # NYC, next 7 days
    python partiful_week.py --city la          # Los Angeles
    python partiful_week.py --days 3           # next 3 days
    python partiful_week.py --week 2026-05-19  # starting from given date
    python partiful_week.py --debug            # dump raw HTML/JSON to /tmp

Supported cities: nyc, la, sf, chicago, miami, austin, boston, dc, london

Requirements:
    pip install -r requirements.txt
    playwright install chromium
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from dateutil import parser as dateparser
from rich.console import Console
from rich.table import Table
from rich import box

try:
    from playwright.sync_api import sync_playwright
    HAS_PLAYWRIGHT = True
except ImportError:
    HAS_PLAYWRIGHT = False

NYC = ZoneInfo("America/New_York")
console = Console()

# (url_slug, state_code_to_keep, display_name, timezone)
# state_code None means non-US city — skip the state filter
CITIES: dict[str, tuple[str, str | None, str, str]] = {
    "nyc":     ("nyc",           "NY", "New York City",   "America/New_York"),
    "la":      ("la",            "CA", "Los Angeles",     "America/Los_Angeles"),
    "sf":      ("sf",           "CA", "San Francisco",   "America/Los_Angeles"),
    "chicago": ("chi",  "IL", "Chicago",       "America/Chicago"),
    "miami":   ("mia",  "FL", "Miami",         "America/New_York"),
    "austin":  ("aus",  "TX", "Austin",        "America/Chicago"),
    "boston":  ("bos",  "MA", "Boston",        "America/New_York"),
    "dc":      ("dc",   "DC", "Washington DC", "America/New_York"),
    "london":  ("lon",  None, "London",        "Europe/London"),
}


# ─────────────────────────────────────────────────────────────────────────────
# DATE HELPERS
# ─────────────────────────────────────────────────────────────────────────────

def week_bounds(anchor: str | None, days: int) -> tuple[datetime, datetime]:
    if anchor:
        start = dateparser.parse(anchor).replace(tzinfo=NYC)
    else:
        today = datetime.now(NYC)
        start = today.replace(hour=0, minute=0, second=0, microsecond=0)
    return start, start + timedelta(days=days)


def fmt_dt(dt: datetime) -> str:
    if dt is None:
        return "?"
    return dt.astimezone(NYC).strftime("%a %b %-d  %-I:%M %p")


# ─────────────────────────────────────────────────────────────────────────────
# SCRAPER
# ─────────────────────────────────────────────────────────────────────────────

def scrape_public_events(
    start: datetime,
    end: datetime,
    city: str = "nyc",
    debug: bool = False,
) -> list[dict]:
    if not HAS_PLAYWRIGHT:
        console.print("[yellow]playwright not installed. Run: pip install playwright && playwright install chromium[/yellow]")
        return []

    slug, state_code, display_name, _ = CITIES[city]
    url = f"https://partiful.com/explore/{slug}"
    console.print(f"[cyan]Scraping Partiful {display_name}…[/cyan]")
    events: list[dict] = []
    api_blobs: list[str] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()

        def handle_response(response):
            if "json" not in response.headers.get("content-type", ""):
                return
            if not any(kw in response.url for kw in ("event", "discover", "partiful", "firestore", "firebase")):
                return
            try:
                text = response.body().decode("utf-8", errors="ignore")
                if len(text) > 100:
                    api_blobs.append(text)
            except Exception:
                pass

        page.on("response", handle_response)
        page.goto(url, wait_until="networkidle", timeout=30_000)

        def scroll_full_page():
            page.keyboard.press("Home")
            page.wait_for_timeout(300)
            for _ in range(30):
                page.keyboard.press("PageDown")
                page.wait_for_timeout(150)
            page.wait_for_timeout(500)

        def click_all_chevrons() -> int:
            clicked = 0
            for btn in page.query_selector_all("button:not([disabled])"):
                try:
                    if not btn.query_selector("use[href*='icon-chevron-right']"):
                        continue
                    if not btn.is_visible():
                        continue
                    btn.scroll_into_view_if_needed()
                    btn.click()
                    page.wait_for_timeout(700)
                    clicked += 1
                except Exception:
                    continue
            return clicked

        def exhaust_carousels(max_rounds: int = 6) -> int:
            total = 0
            for _ in range(max_rounds):
                scroll_full_page()
                n = click_all_chevrons()
                total += n
                if n == 0:
                    break
            return total

        # Initial render
        for _ in range(3):
            page.keyboard.press("End")
            page.wait_for_timeout(800)
        page.keyboard.press("Home")
        page.wait_for_timeout(500)

        # Collect category tabs
        category_buttons = []
        for btn in page.query_selector_all("button, [role='button'], [role='tab']"):
            try:
                label = (btn.inner_text() or "").strip()
                text_only = re.sub(r"[^\w\s]", "", label).strip()
                if not text_only or text_only.isdigit() or len(label) > 50:
                    continue
                category_buttons.append((btn, label))
            except Exception:
                continue

        if debug:
            console.print(f"[dim]Debug: {len(category_buttons)} category tabs[/dim]")

        for btn, label in category_buttons:
            try:
                if debug:
                    console.print(f"[dim]Debug: category → {label!r}[/dim]")
                btn.scroll_into_view_if_needed()
                btn.click()
                page.wait_for_timeout(1500)
                n = exhaust_carousels()
                if debug:
                    console.print(f"[dim]Debug:   ↳ {n} chevron clicks[/dim]")
            except Exception:
                continue

        page.wait_for_timeout(2000)

        if debug:
            console.print(f"[dim]Debug: {len(api_blobs)} API responses captured[/dim]")
            with open("/tmp/partiful_page.html", "w") as f:
                f.write(page.content())
            console.print("[dim]Debug: page HTML → /tmp/partiful_page.html[/dim]")
            # Save first blob that contains event-shaped objects for inspection
            for blob in api_blobs:
                try:
                    data = json.loads(blob)
                    sample = _find_first_event(data)
                    if sample:
                        with open("/tmp/partiful_sample_event.json", "w") as f:
                            json.dump(sample, f, indent=2)
                        console.print("[dim]Debug: sample event → /tmp/partiful_sample_event.json[/dim]")
                        break
                except Exception:
                    continue

        # Parse intercepted API responses
        for blob in api_blobs:
            try:
                _walk_for_events(json.loads(blob), events, start, end, state_code)
            except Exception:
                pass

        # Also parse __NEXT_DATA__
        next_data = page.evaluate("""
            () => { const el = document.getElementById('__NEXT_DATA__'); return el ? el.textContent : null; }
        """)
        if next_data:
            if debug:
                with open("/tmp/partiful_next_data.json", "w") as f:
                    f.write(next_data)
                console.print("[dim]Debug: __NEXT_DATA__ → /tmp/partiful_next_data.json[/dim]")
            _walk_for_events(json.loads(next_data), events, start, end, state_code)
        else:
            events.extend(_parse_dom_cards(page, start, end))

        browser.close()

    console.print(f"  [bold]{len(events)}[/bold] events found (pre-dedup)")
    return events


# ─────────────────────────────────────────────────────────────────────────────
# EVENT PARSING
# ─────────────────────────────────────────────────────────────────────────────

def _find_first_event(obj, depth: int = 0) -> dict | None:
    if depth > 12:
        return None
    if isinstance(obj, list):
        for item in obj:
            if _looks_like_event(item):
                return item
            result = _find_first_event(item, depth + 1)
            if result:
                return result
    elif isinstance(obj, dict):
        if _looks_like_event(obj):
            return obj
        for v in obj.values():
            result = _find_first_event(v, depth + 1)
            if result:
                return result
    return None


def _walk_for_events(obj, found: list, start: datetime, end: datetime, state_code: str | None, depth: int = 0):
    if depth > 12:
        return
    if isinstance(obj, list):
        for item in obj:
            if _looks_like_event(item):
                ev = _normalize_event(item, state_code)
                if ev and start <= ev["dt"] < end:
                    found.append(ev)
            else:
                _walk_for_events(item, found, start, end, state_code, depth + 1)
    elif isinstance(obj, dict):
        if _looks_like_event(obj):
            ev = _normalize_event(obj, state_code)
            if ev and start <= ev["dt"] < end:
                found.append(ev)
        else:
            for v in obj.values():
                _walk_for_events(v, found, start, end, state_code, depth + 1)


def _looks_like_event(obj) -> bool:
    if not isinstance(obj, dict):
        return False
    keys = obj.keys()
    has_time = "startTime" in keys or "start_time" in keys or "startDate" in keys
    has_title = "title" in keys or "name" in keys
    return has_time and has_title


def _normalize_event(obj: dict, state_code: str | None = None) -> dict | None:
    try:
        raw_time = obj.get("startTime") or obj.get("start_time") or obj.get("startDate")
        if not raw_time:
            return None
        if isinstance(raw_time, (int, float)):
            dt = datetime.fromtimestamp(raw_time / 1000, tz=timezone.utc).astimezone(NYC)
        else:
            dt = dateparser.parse(str(raw_time))
            dt = dt.replace(tzinfo=NYC) if dt.tzinfo is None else dt.astimezone(NYC)

        loc_info = obj.get("locationInfo") or {}
        maps_info = loc_info.get("mapsInfo") or {}
        approx = maps_info.get("approximateLocation") or ""

        # If we know the target state, drop events that list a different US state
        if state_code:
            state_match = re.search(r",\s*([A-Z]{2})\b", approx)
            if state_match and state_match.group(1) != state_code:
                return None

        location = (
            obj.get("locationName")
            or obj.get("location_name")
            or obj.get("address")
            or obj.get("neighborhood")
            or maps_info.get("name")
            or approx
            or ""
        )

        event_id = obj.get("id") or obj.get("eventId") or ""
        rsvp = obj.get("goingCount") or obj.get("rsvp_count") or obj.get("attendeeCount") or ""

        return {
            "title": obj.get("title") or obj.get("name") or "Untitled",
            "dt": dt,
            "location": location,
            "url": f"https://partiful.com/e/{event_id}" if event_id else "",
            "rsvp": rsvp,
        }
    except Exception:
        return None


def _parse_dom_cards(page, start: datetime, end: datetime) -> list[dict]:
    events = []
    for card in page.query_selector_all("[class*='EventCard'], [class*='event-card'], article"):
        try:
            title = card.query_selector("h2, h3, [class*='title']")
            date_el = card.query_selector("[class*='date'], time")
            link_el = card.query_selector("a")
            title_text = title.inner_text().strip() if title else "?"
            date_text = date_el.inner_text().strip() if date_el else ""
            href = link_el.get_attribute("href") if link_el else ""
            dt = _fuzzy_parse_date(date_text)
            if dt and start <= dt < end:
                events.append({
                    "title": title_text,
                    "dt": dt,
                    "location": "",
                    "url": f"https://partiful.com{href}" if href and href.startswith("/") else href or "",
                    "rsvp": "",
                })
        except Exception:
            continue
    return events


def _fuzzy_parse_date(text: str) -> datetime | None:
    try:
        dt = dateparser.parse(text, fuzzy=True)
        if dt:
            return dt.replace(tzinfo=NYC) if dt.tzinfo is None else dt.astimezone(NYC)
    except Exception:
        pass
    return None


# ─────────────────────────────────────────────────────────────────────────────
# OUTPUT
# ─────────────────────────────────────────────────────────────────────────────

def print_events(events: list[dict], start: datetime, end: datetime, city_name: str = "NYC"):
    if not events:
        console.print("\n[bold red]No events found in this window.[/bold red]")
        return

    seen: set[str] = set()
    unique = []
    for ev in events:
        key = ev["url"] or ev["title"]
        if key not in seen:
            seen.add(key)
            unique.append(ev)
    unique.sort(key=lambda e: e["dt"])

    window_str = f"{start.strftime('%b %-d')} – {end.strftime('%b %-d, %Y')}"
    console.print(f"\n[bold magenta]🗓  Partiful {city_name} · {window_str}[/bold magenta]\n")

    table = Table(box=box.ROUNDED, show_header=True, header_style="bold cyan", expand=True)
    table.add_column("When", style="yellow", no_wrap=True, min_width=20)
    table.add_column("Event", style="white", ratio=3)
    table.add_column("Where", style="dim", ratio=2)
    table.add_column("Link", style="blue", ratio=2)

    for ev in unique:
        rsvp_note = f"  ({ev['rsvp']} going)" if ev.get("rsvp") else ""
        table.add_row(
            fmt_dt(ev["dt"]),
            ev["title"] + rsvp_note,
            ev["location"] or "—",
            ev["url"],
        )

    console.print(table)
    console.print(f"\n[dim]{len(unique)} events[/dim]\n")

    # Write markdown file with full links
    md_path = "partiful_events.md"
    with open(md_path, "w") as f:
        f.write(f"# Partiful {city_name} · {window_str}\n\n")
        current_day = None
        for ev in unique:
            day = ev["dt"].astimezone(NYC).strftime("%A, %B %-d")
            if day != current_day:
                f.write(f"\n## {day}\n\n")
                current_day = day
            time_str = ev["dt"].astimezone(NYC).strftime("%-I:%M %p")
            rsvp_note = f" · {ev['rsvp']} going" if ev.get("rsvp") else ""
            location = ev["location"] or ""
            loc_str = f" @ {location}" if location else ""
            link = ev["url"]
            f.write(f"- **{time_str}** [{ev['title']}]({link}){loc_str}{rsvp_note}\n")
    console.print(f"[dim]Saved to {md_path}[/dim]")


# ─────────────────────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────────────────────

def main():
    ap = argparse.ArgumentParser(description="Partiful event aggregator")
    ap.add_argument("--city", default="nyc", choices=list(CITIES),
                    metavar="CITY", help=f"City to scrape ({', '.join(CITIES)}). Default: nyc")
    ap.add_argument("--week", metavar="YYYY-MM-DD", help="Start date (default: today)")
    ap.add_argument("--days", type=int, default=7, help="Days to look ahead (default: 7)")
    ap.add_argument("--debug", action="store_true", help="Dump raw scraped data")
    args = ap.parse_args()

    _, _, display_name, _ = CITIES[args.city]
    start, end = week_bounds(args.week, args.days)
    events = scrape_public_events(start, end, city=args.city, debug=args.debug)
    print_events(events, start, end, city_name=display_name)


if __name__ == "__main__":
    main()
