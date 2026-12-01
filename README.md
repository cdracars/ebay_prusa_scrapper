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

## Input formats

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
