# SiteGraph Intelligence

A relationship-based website architecture discovery platform for websites you own or are explicitly authorized to assess.

## Run

```bash
python -m venv .venv
source .venv/bin/activate       # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

The default command prompts for a target domain and starts a bounded, robots-aware discovery scan. Results are stored in SQLite and exported into the `exports/` directory.

Start the interactive dashboard instead:

```bash
python app.py --dashboard
```

Then open http://127.0.0.1:8000 and enter the authorized domain in the dashboard.

## Discovery model

Discovery is relationship-driven. The crawler follows links found in fetched pages, sitemap indexes and entries, robots.txt sitemap declarations, JavaScript references, and CSS imports/URLs. It does not use directory brute-force wordlists or guessed endpoint dictionaries.

Only the seed host is in scope by default. Explicit subdomains can be added with `--allow-subdomain` or in dashboard settings. Third-party dependencies and external links are recorded but never crawled. Forms and publicly referenced API routes are inventoried as references only; the tool does not submit forms, invoke API actions, bypass authentication, or access private backend data.

## Safety and limits

- Crawl only systems you own or have permission to assess.
- Respect robots.txt by default.
- HTTP and HTTPS only; reject localhost, private, loopback, link-local, and reserved IP destinations.
- Validate every redirect and discovered URL against the configured scope.
- Apply request delays, concurrency limits, response-size limits, and a maximum page count.
- Do not brute-force paths, authenticate, submit forms, or execute discovered API requests.
- Large binary resources are inventoried from response metadata; they are not downloaded.
- Browser rendering and historical data integrations are not enabled in this initial release.

## Persistence and output

SQLite stores scan metadata, domains, discovered nodes, relationships, forms, endpoint references, observations, and the resumable scan queue. Exports include JSON, CSV, TXT, Markdown, GraphML, and an HTML report.

Use the scan ID shown in the terminal/dashboard to resume an interrupted scan:

```bash
python app.py --resume SCAN_ID
```

## Configuration

Settings can be overridden through command-line arguments and environment variables. See `config.json` and `app.py --help`.

## Tests

```bash
pytest -q
```

## Current scope

The release implements the working HTTP discovery, persistence, dashboard, graph, and export path. It does not claim exhaustive coverage of content behind authentication, browser-only interactions, unreferenced resources, or historical archives.
