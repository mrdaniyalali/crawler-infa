# SiteGraph Intelligence

A relationship-based website architecture discovery platform for websites you own or are explicitly authorized to assess.

## Run from the terminal

```bash
python -m venv .venv
source .venv/bin/activate       # Windows: .venv\\Scripts\\activate
pip install -r requirements.txt
python app.py
```

The default command prompts for a target domain and optional explicitly authorized subdomains, then starts a bounded, robots-aware discovery scan. Results are stored in SQLite. When the scan finishes, the CLI automatically generates JSON, CSV, TXT, HTML, Markdown, and GraphML reports under `exports/{scan_id}/`. The dashboard also provides download links, and the API can regenerate individual formats on demand.

## Dashboard

```bash
python app.py --dashboard
```

Open http://127.0.0.1:8000 and enter the authorized domain. The dashboard includes scan controls, live progress, a resource inventory, passive API/form references, scan history, scan comparison API, and report downloads.

### Architecture canvas

The relationship explorer uses the Excalidraw editor. The crawler's nodes and relationships are arranged into an editable architecture diagram. You can move and annotate elements, rebuild the diagram from scan data, save a scene in the current browser, open an existing `.excalidraw` scene, or export PNG, SVG, and scene JSON.

The editor is loaded from the Excalidraw CDN at runtime, so the browser needs access to `esm.sh` to load the editor. The rest of the dashboard and scan API are served locally by FastAPI. Browser-saved scenes are local to that browser; export a scene file to move it to another device.

The canvas displays up to 140 nodes and 220 relationships to keep editing responsive. The complete discovered inventory and relationships remain available through the resource table and JSON/CSV/GraphML exports.

## JavaScript-rendered pages (optional)

Install the Chromium browser once:

```bash
playwright install chromium
```

Then enable **Render JavaScript** in the dashboard, or run:

```bash
python app.py --render-javascript
```

When rendering is enabled, Playwright only allows in-scope GET/HEAD document and asset requests. It blocks third-party hosts, form submissions, XHR/fetch, WebSockets, and non-GET methods. Browser rendering is disabled by default because it is slower and can be unnecessary for mostly static sites.

## Discovery model

Discovery is relationship-driven. The crawler follows links found in fetched pages, sitemap indexes and entries, robots.txt sitemap declarations, JavaScript resource references, and CSS imports/URLs. It does not use directory brute-force wordlists or guessed endpoint dictionaries.

Only the seed host is in scope by default. Explicit subdomains can be added with `--allow-subdomain` or in dashboard settings. Third-party dependencies and external links are recorded but never crawled. Forms and publicly referenced API routes are inventoried as references only; the tool does not submit forms, invoke API actions, bypass authentication, or access private backend data.

## Safety and limits

- Crawl only systems you own or have permission to assess.
- Respect robots.txt by default.
- HTTP and HTTPS only, on their standard ports; reject localhost, private, loopback, link-local, and reserved IP destinations.
- Validate every redirect and discovered URL against the configured scope.
- Apply request delays, response-size limits, and a maximum page/depth bound.
- Do not brute-force paths, authenticate, submit forms, or execute discovered API requests.
- Large linked files are inventoried with HEAD metadata and are not downloaded by default.
- Playwright rendering is optional and applies the same host/method restrictions.
- Scans run sequentially in this release to keep request pacing deterministic.

## Persistence and output

SQLite stores scan metadata, domains, discovered nodes, relationships, forms, endpoint references, observations, a resumable queue, content hashes, technology fingerprints, and scan history.

Supported exports: JSON, CSV, TXT, HTML, Markdown, and GraphML. Use the dashboard export links or:

```text
GET /api/export/{scan_id}/{format}
```

Resume an interrupted scan:

```bash
python app.py --resume SCAN_ID
```

Compare two scans:

```text
GET /api/compare/{older_scan_id}/{newer_scan_id}
```

## Configuration

Settings are in `config.json` and can be overridden using matching `SITEGRAPH_...` environment variables. For example, `SITEGRAPH_MAX_PAGES=1000`.

## Tests

```bash
pytest -q
```

A GitHub Actions workflow runs the Python test suite for pushes and pull requests. Docker users can build and run the dashboard with:

```bash
docker build -t sitegraph-intelligence .
docker run --rm -p 8000:8000 -v "$PWD/data:/app/data" -v "$PWD/exports:/app/exports" sitegraph-intelligence
```

## Current coverage

This release includes bounded HTTP discovery, SQLite persistence, the Excalidraw architecture editor, resource and interface inventories, exports, scan history, and optional Playwright rendering. Historical archive integrations (Wayback/Common Crawl), Google Search Console import, PostgreSQL backend, and distributed/concurrent crawling are not included. Content behind authentication, unreferenced files, and browser workflows requiring user interaction are intentionally out of scope.
