# Prusa Market — saved-file analysis

Import saved eBay HTML, JSON snapshots and CSV exports into a local SQLite
database, then generate a standalone market report. This path reads files only:
it does not fetch listings, execute saved page scripts, upload files or require
an eBay account or API key.

## Start on Windows

With [uv](https://docs.astral.sh/uv/) installed, double-click
`scripts/prusa-market.cmd`. Select one or more saved result files in the native
file picker. An import receipt records failed files and row issues; the local
HTML report opens in your default browser. Identical files are not imported
again. The first launch installs the pinned Python environment and dependencies;
later analysis uses that local environment.

Or install and use the CLI from the repository root:

```powershell
uv sync --locked --python 3.10
uv run --locked prusa-market import "C:\Saved eBay Results"
uv run --locked prusa-market report --open
uv run --locked prusa-market summary
uv run --locked prusa-market history 820394366257
```

Directories are searched recursively for `.html`, `.htm`, `.json` and `.csv`.
Use a results folder rather than an entire home directory. Import and report
are separate commands so you can inspect the import receipt first. An import
returns exit code 1 if a file failed or any row issues need attention; accepted
observations remain available for reporting. Existing observations are retained.

The default database, report and desktop import receipt are under
`%LOCALAPPDATA%\PrusaMarket`. To keep an independent dataset, put the global
database option before the command:

```powershell
uv run --locked prusa-market --database "C:\Analysis\prusa.sqlite3" import "C:\Saved Results"
uv run --locked prusa-market --database "C:\Analysis\prusa.sqlite3" report --output "C:\Analysis\report.html"
```

## Refresh through the local browser (all Prusa families)

Wield's local browser route is the acquisition adapter. It needs Node.js 20+
and a one-time unpacked extension install in Edge or Chrome. No Wield account,
eBay developer key or hosted API key is needed. Local runs are free according
to [Wield's pricing](https://wield.run/pricing); site limits still apply.

```powershell
uv sync --locked --python 3.10
uv run --locked python scripts/setup-wield.py
```

Setup verifies the SHA-512 of `wield-mcp@0.1.5`, runs its local installer with
all optional AI app registration declined, and narrows the prepared extension
to `https://www.ebay.com/*` with no optional hosts. It registers the native
messaging helper for Chromium browsers under the current user and creates `~/.wield`.
Telemetry is off. Rerunning upstream `wield init` can restore its broader
extension manifest; rerun our setup script before loading or reloading it.

Then, in Edge, open `edge://extensions`, turn on Developer mode, choose
**Load unpacked**, and select `C:\Users\cdrac\.wield\extension` (or the matching
folder under your home directory). Review and approve the installation yourself.
Expected extension ID: `mkgnkapppehppdfjgohaoclabmjgfkgn`.

```powershell
uv run --locked prusa-market wield-status
uv run --locked prusa-market collect --open
# Optional larger bounded sample: two pages per query, six recipe calls
uv run --locked prusa-market collect --pages 2 --open
```

Double-click `scripts\refresh-prusa-market.cmd` for the default collection and
report. Keep the browser open. `scripts\prusa-market.cmd` still opens the saved
file importer. The collector searches **Prusa printer**, **Prusa kit** and
**Prusa**, rather than a fixed model list. One page per query is the default;
at most three pages per query (nine calls) are allowed per invocation. This is
a bounded US eBay sample, not exhaustive coverage or sold-price evidence.

Every run saves raw pages, normalized `listings.json` and `receipt.json` under
the database's adjacent `captures` directory. Receipts record queries, pages,
reported totals, exclusions and conflicts. A failed page withholds the whole
run from the database. Captures already read remain for diagnosis. There are
no automatic retries, background refreshes, paid/hosted fallbacks or challenge
workarounds. A successful run with row exclusions imports valid observations,
writes a report, and exits 1 so exclusions receive attention. Query matches
collapse by item ID; conflicting duplicates are quarantined.

The main price table separates whole printers, complete-kit candidates and
bundles. Parts/upgrades and unclassified results have their own expandable
table. Model inference supports MK generations (including decimal variants),
MINI, CORE ONE/L, XL, SL1/S, HT90, SLX, AFS and Signature Oak. Prusa printer/kit
titles with unrecognized model names stay eligible as `Unknown`. A kit label
does not verify completeness. Classification is inferred from titles and
reapplied when reporting existing observations, without deleting history or
using price thresholds. Price ranges are excluded; unknown shipping remains
unknown, and asking prices are separated from current bids.

Verification on December 1, 2026: local MCP initialization and registry/signature
checks passed with telemetry off; the extension reported offline. A replay of
the earlier hosted Wield probe retained 26 of 29 listing records (two ranges
and one unrelated title excluded). This verifies real-output parsing, not a
fresh local-browser collection. Local collection acceptance remains pending
until the prepared extension is loaded. The legacy scheduled scraper remains
a separate entry point.

The final title-classifier replay places 24 of those 26 retained observations
in parts/upgrades and two in printer bundles. It found no standalone printer
or complete-kit candidates in that small MK4S-focused probe. These counts are
classification evidence, not a Prusa-wide market estimate.

## Saved input formats

All files must be UTF-8 and at most 25 MiB each.

- **JSON:** the existing scraper's `{ "timestamp": "...", "listings": [...] }`
  snapshots, or an array of listing objects. `total_listings`, if provided,
  must agree with the array length. Metadata/summary JSON is reported as an
  unsupported input instead of an empty result.
- **CSV:** a header with `title`, `price`, and either `item_id` or `link`.
  Optional fields: `shipping_cost`, `currency`, `condition`, `price_kind`,
  `observed_at`. Aliases: `name`, `asking_price`, `id`, `url`, `shipping`,
  `timestamp`. Prices must be single amounts; ranges are rejected.
- **HTML:** saved result cards with the `.s-item` or `.s-card` title/price
  structure and an eBay item link. Unsupported layouts and error pages report
  an import failure. Parsing has synthetic fixtures; actual saved-page layouts
  may need additional adapters. No fresh readable saved HTML was available
  during verification.

For example:

```csv
title,price,shipping_cost,currency,item_id,condition,price_kind,observed_at
Prusa MK4S 3D Printer,450.00,,USD,123000000001,used,asking,2026-12-01T12:00:00Z
Prusa MINI+ 3D Printer,200.00,25.00,USD,123000000002,used,current_bid,2026-12-01T12:00:00Z
```

Those example item IDs and prices are synthetic. `price_kind` accepts `asking`,
`current_bid` or `mixed`, as well as the old `Buy It Now`, `Auction` and `Hybrid`
values. An empty shipping field means unknown; explicit `Free shipping` means
zero. Currency defaults to USD when absent, matching the legacy archive. Set it
explicitly for other currencies. Missing timestamps use the file modification
time and label capture time unknown. Naive source timestamps are interpreted as
UTC and explicitly flagged because their original timezone is unknown.

## What the analysis means

Headline medians (including delivered prices) are weighted by observation age.
Weight halves every seven days, down to 0.1%; unknown/uncertain or future capture
dates receive 0.1% too. Effective items sum these weights. A group without reliable
observations in the last 28 days is labelled old or uncertain, not a current market
estimate. Raw counts and min/max ranges retain all observations. Age refers to
the listing observation, not the printer model. Historical item records remain
unchanged; importing an old file again does not make its source date fresh.

Each eBay item ID counts once in the latest-known summary, even if it appears
in many snapshots or queries. Earlier observations remain accessible through
`history`. Identical rows within one file collapse; conflicting duplicate IDs
are excluded from that file. File provenance and import issues appear in the
report. The summary groups by inferred model/category, recorded condition,
currency and asking price versus current bid. It shows count, min, median and
max, plus a delivered-price median for the subset with known shipping.

These are observations of asking prices and bids, not confirmed sales or proof
of current availability. Old snapshots stay visibly dated. Shipping totals
exclude tax and fees. Title-based model/category inference is approximate and
does not use the old MSRP or price thresholds; a low asking price alone does
not turn a printer into a part. Conditions are not inferred when missing.

## Verification

```powershell
$env:PYTHONPATH = "src;src/ebay_prusa_scrapper"
uv run --locked python -m unittest discover -s tests -p 'test_*.py' -v
```

The suite covers imports, deduplication, latest-observation ordering, history,
unknown shipping, separated currencies/bids, malformed input and report HTML
escaping, plus the legacy publication guard. Independent replay also imported
the repository's February 13 and September 2, 2025 snapshots: 276 observations
were retained, with 43 row issues reported from the older file. This was a
small archive verification set, not a complete archive review or current market
sample. Runtime files remain outside Git.

The old network scraper remains available as a separate legacy entry point;
its failure behavior and limitations are documented in
[publication-guard.md](docs/publication-guard.md). The local tool does not run
that workflow or change any production schedule.

## Compatible webview feed

Every successful `collect` now also writes a web feed to
`%LOCALAPPDATA%\PrusaMarket\web\data`. Set `--web-data` to the webview's
`public\data` directory to update its local feed directly:

```powershell
uv run --locked prusa-market collect --web-data "C:\Users\cdrac\code\prusa-market-analysis\public\data"
uv run --locked prusa-market export-web "C:\path\to\capture\receipt.json" --web-data "C:\Users\cdrac\code\prusa-market-analysis\public\data"
```

`export-web` reuses the adjacent normalized `listings.json` from a completed
collection and makes no new browser requests. The feed uses the existing
`timestamp`, `total_listings`, `listings` envelope and numeric legacy fields.
Schema 2 adds `listing_kind` (printer, printer_kit, printer_bundle,
parts_or_upgrade, unclassified), currency, condition, price kind, per-item dates
and bounded-search coverage. Unknown shipping, seller metrics, MSRP deltas and
auction end times are not invented. Local capture paths are excluded.

The exporter saves historical snapshots and metadata, then atomically replaces
`current/listings.json`. An unsuccessful collection cannot update that file.
Only observations from the selected successful capture are exported; unrelated
older database observations are not mixed into a new snapshot. This does not
commit data, push branches, dispatch a deployment or change an existing schedule.
The webview can open the exported JSON directly, without publishing anything.

If exporting into a sparse checkout, hydrate its existing `public/data` first;
otherwise excluded historical metadata is not present to preserve. The default
export location is outside Git to avoid overwriting an unhydrated archive.

Contract replay on December 1, 2026: the saved Wield hosted probe passed through
this Python exporter and the new webview reader with 26 items and zero reader
rejections (two bundles, 24 parts/upgrades). It is labeled saved capture replay;
this does not establish a fresh local-browser acquisition.
