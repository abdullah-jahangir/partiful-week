# partiful_week

Scrapes the Partiful Explore page for any supported city and prints upcoming public events chronologically — in your terminal and as a markdown file.

## How it works

1. Opens the Partiful explore page in a headless Chromium browser
2. Clicks through every category tab (All, Music, Community, Arts, Fitness, Food, etc.)
3. For each category, scrolls the full page and clicks every carousel right-arrow to load all events
4. Intercepts the API responses the page makes in the background to capture full event data
5. Filters to the target city using the `approximateLocation` field on each event
6. Deduplicates (same event appears across multiple categories), sorts chronologically, and prints

## Setup

```bash
pip install -r requirements.txt
playwright install chromium
```

## Usage

```bash
python partiful_week.py                     # NYC, next 7 days
python partiful_week.py --days 3            # next 3 days
python partiful_week.py --city la           # Los Angeles
python partiful_week.py --city sf --days 3
python partiful_week.py --week 2026-05-23   # starting from a specific date
python partiful_week.py --debug             # dump raw HTML/JSON to /tmp
```

## Supported cities

| Flag      | City           |
|-----------|----------------|
| `nyc`     | New York City  |
| `la`      | Los Angeles    |
| `sf`      | San Francisco  |
| `chicago` | Chicago        |
| `miami`   | Miami          |
| `austin`  | Austin         |
| `boston`  | Boston         |
| `dc`      | Washington DC  |
| `london`  | London         |

## Output

- Prints a rich table to the terminal
- Writes `partiful_events.md` to the current directory with full untruncated links, grouped by day
