"""Import saved listing observations and summarize their latest known prices.

This module performs no network requests and never executes saved page scripts.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import sqlite3
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlparse

from bs4 import BeautifulSoup


class ImportFailure(ValueError):
    """The saved file cannot be interpreted as listing results."""


def recency_weight(row: dict, now: datetime) -> Decimal:
    """Weekly half-life; uncertain/future dates carry only 0.1% weight."""
    if "unknown" in row["time_basis"].lower():
        return Decimal("0.001")
    observed = datetime.fromisoformat(row["observed_at"].replace("Z", "+00:00"))
    age_days = (now - observed).total_seconds() / 86400
    if age_days < 0:
        return Decimal("0.001")
    return Decimal(str(max(0.001, 2 ** (-age_days / 7))))


def weighted_median(values: list[tuple[Decimal, Decimal]]) -> Decimal | None:
    if not values:
        return None
    ordered = sorted(values)
    halfway = sum(weight for _, weight in ordered) / 2
    cumulative = Decimal(0)
    for index, (value, weight) in enumerate(ordered):
        cumulative += weight
        if cumulative == halfway and index + 1 < len(ordered):
            return (value + ordered[index + 1][0]) / 2
        if cumulative > halfway:
            return value
    return ordered[-1][0]


@dataclass(frozen=True)
class Observation:
    item_id: str
    title: str
    price: str
    shipping: str | None
    currency: str
    condition: str
    price_kind: str
    model: str
    category: str
    link: str
    observed_at: str
    time_basis: str


def classify(title: str) -> tuple[str, str]:
    """Infer model/category from title only, without price or MSRP assumptions."""
    title = title.upper()
    model = "Unknown"
    patterns = (
        (None, r"\bMK\s*\d+(?:\.\d+)?\s*S?\s*\+?(?![\w.])"),
        (None, r"\bMINI\s*\+?(?!\w)"),
        (None, r"\bCORE\s*(?:ONE|1)\s*L?\s*\+?(?!\w)"),
        (None, r"\bSL1S?(?:\s+SPEED)?\b"),
        (None, r"\b(?:XL\+?|HT90|SLX|AFS)(?!\w)"),
        ("Signature Oak", r"\bSIGNATURE\s+OAK\b"),
    )
    for name, pattern in patterns:
        match = re.search(pattern, title)
        if match:
            model = name or re.sub(r"\s+", "", match.group()).replace("SPEED", "")
            if model.startswith("CORE"):
                model = model.replace("CORE1", "COREONE").replace("CORE", "CORE ")
                model = model.replace("ONEL", "ONE L")
            break
    # Accessory suffixes on a whole-printer listing do not turn it into a part.
    main_title = re.split(r"\s+(?:WITH|W/|INCLUDES?|PLUS|\+)\s+", title)[0]
    parts = re.search(
        r"\b(NOZZLES?|HOT\s*ENDS?|SHEETS?|EXTRUDERS?|THERMISTORS?|SENSORS?|"
        r"SPOOL HOLDERS?|UPGRADES?|CONVERSION|SPARES?|REPLACEMENTS?|"
        r"BUILD\s*PLATES?|PRINT\s*BEDS?|HEAT\s*BEDS?|FANS?|SHROUDS?|"
        r"LOVE\s*BOARD|BOARDS?|MOTORS?|BELTS?|BEARINGS?|FRAMES?|"
        r"PRINTED PARTS|PARTS? (?:KIT|ONLY)|ENCLOSURES?|FILAMENT|MMU\d*|"
        r"PADS?|SCREWS?|HEATER BLOCKS?|PULLEYS?|SOCKS?|SPRINGS?|CASES?|"
        r"DUCTS?|TOOLS?|SCREENS?|DISPLAYS?|CABLES?|POWER SUPPL(?:Y|IES)|"
        r"COVERS?|BRACKETS?|ADAPTERS?|CONNECTORS?|RODS?|NUTS?|WASHERS?|"
        r"GEARS?|FITTINGS?|HEATBREAKS?|WIRING|KNOBS?|REPAIR KITS?|MOD KITS?|"
        r"CW1S?|WASH|CURING|FOR PARTS|INCOMPLETE)\b",
        main_title,
    )
    compatible = re.search(
        r"\bCOMPATIBLE\b|\b(?:FOR|FITS)\s+(?:ORIGINAL\s+)?(?:PRUSA|MK\d|MINI|CORE|XL)\b",
        main_title,
    )
    clone = re.search(r"\b(?:CLONE|ANET|GEEETECH)\b", title)
    recognized = model != "Unknown" or bool(
        re.search(r"\bPRUSA\b.*\b(?:PRINTER|KIT)\b", title)
    )
    if parts or compatible:
        category = "parts_or_upgrade"
    elif clone or not recognized:
        category = "unclassified"
    elif re.search(r"\bKIT\b|\bUNASSEMBLED\b", main_title):
        category = "printer_kit"
    elif re.search(r"\bBUNDLE\b|\s(?:WITH|W/|INCLUDES|PLUS|\+)\s", title):
        category = "printer_bundle"
    else:
        category = "printer"
    return model, category


def money(value: object, *, shipping: bool = False) -> str | None:
    """Parse a single amount; ranges and unknown shipping stay unknown."""
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    if shipping and re.fullmatch(r"free(?: shipping| postage)?", text, re.IGNORECASE):
        return "0.00"
    match = re.fullmatch(
        r"(?:US\s*\$|USD\s*|\$|EUR\s*|€|GBP\s*|£|CAD\s*|C\s*\$|AUD\s*|AU\s*\$)?"
        r"\s*(\d+(?:,\d{3})*(?:\.\d{1,2})?)\s*(?:USD|EUR|GBP|CAD|AUD)?"
        r"(?:\s+(?:shipping|postage))?",
        text,
        re.IGNORECASE,
    )
    if not match:
        return None
    try:
        amount = Decimal(match.group(1).replace(",", ""))
    except InvalidOperation:
        return None
    if not amount.is_finite() or amount < 0 or (not shipping and amount == 0):
        return None
    try:
        return str(amount.quantize(Decimal("0.01")))
    except InvalidOperation:
        return None


def timestamp(value: object, fallback: datetime) -> tuple[str, str]:
    if value not in (None, ""):
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError as exc:
            raise ImportFailure("invalid observation timestamp") from exc
        basis = "source"
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
            basis = "source timezone unknown; interpreted as UTC"
    else:
        parsed, basis = fallback, "file modification time; capture time unknown"
    return parsed.astimezone(timezone.utc).isoformat(), basis


def normalize(row: dict, fallback: datetime, source_time: object = None) -> Observation:
    title = str(row.get("title") or row.get("name") or "").strip()
    raw_price = row.get("price", row.get("asking_price"))
    price = money(raw_price)
    link = str(row.get("link") or row.get("url") or row.get("itemWebUrl") or "").strip()
    item_id = str(row.get("item_id") or row.get("id") or "").strip()
    if link:
        parsed = urlparse(link)
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or not (
                parsed.hostname == "ebay.com" or parsed.hostname.endswith(".ebay.com")
            )
        ):
            raise ImportFailure("listing URL must be an ebay.com item URL")
        found = re.search(r"/itm/(?:[^/]+/)?(\d{9,15})(?:/|$)", parsed.path)
        if not found:
            raise ImportFailure("listing URL has no eBay item ID")
        if item_id and item_id != found.group(1):
            raise ImportFailure("item ID conflicts with URL")
        item_id = found.group(1)
    if not re.fullmatch(r"\d{9,15}", item_id):
        raise ImportFailure("missing or invalid eBay item ID")
    if not title or price is None:
        raise ImportFailure("missing title or invalid single price")
    raw_currency = row.get("currency")
    if raw_currency:
        currency = str(raw_currency).upper().strip()
    else:
        display = str(raw_price)
        if "€" in display or "EUR" in display.upper():
            currency = "EUR"
        elif "£" in display or "GBP" in display.upper():
            currency = "GBP"
        elif re.search(r"CAD|C\s*\$", display, re.IGNORECASE):
            currency = "CAD"
        elif re.search(r"AUD|AU\s*\$", display, re.IGNORECASE):
            currency = "AUD"
        else:
            currency = "USD"
    if not re.fullmatch(r"[A-Z]{3}", currency):
        raise ImportFailure("invalid currency code")
    kind = str(row.get("price_kind") or row.get("auction_type") or "asking").casefold()
    if kind in ("auction", "current_bid", "bid"):
        kind = "current_bid"
    elif kind in ("hybrid", "mixed"):
        kind = "mixed"
    elif kind in ("asking", "buy it now", "fixed_price"):
        kind = "asking"
    else:
        raise ImportFailure("unknown price_kind")
    observed_at, basis = timestamp(
        row.get("observed_at") or row.get("timestamp") or source_time, fallback
    )
    model, category = classify(title)
    return Observation(
        item_id,
        title,
        price,
        money(row.get("shipping_cost", row.get("shipping")), shipping=True),
        currency,
        str(row.get("condition") or "unknown").strip().casefold(),
        kind,
        model,
        category,
        "https://www.ebay.com/itm/" + item_id,
        observed_at,
        basis,
    )


def html_rows(text: str) -> list[dict]:
    soup = BeautifulSoup(text, "html.parser")
    rows = []
    for card in soup.select(".s-item, .s-card"):
        title = card.select_one(".s-item__title, .s-card__title")
        price = card.select_one(".s-item__price, .s-card__price, [itemprop='price']")
        link = card.select_one("a[href*='/itm/']")
        if title and title.get_text(" ", strip=True).casefold().startswith(
            "shop on ebay"
        ):
            continue
        if not title or not price or not link:
            rows.append({})
            continue
        shipping = card.select_one(".s-item__logisticsCost, .s-card__shipping")
        condition = card.select_one(
            ".s-item__subtitle .SECONDARY_INFO, .s-card__subtitle"
        )
        bids = card.select_one(".s-item__bidCount, .s-card__bid-count")
        rows.append(
            {
                "title": title.get_text(" ", strip=True),
                "price": price.get("content") or price.get_text(" ", strip=True),
                "link": link.get("href"),
                "shipping": shipping.get_text(" ", strip=True) if shipping else None,
                "condition": condition.get_text(" ", strip=True) if condition else None,
                "price_kind": "current_bid" if bids else "asking",
            }
        )
    if not rows:
        raise ImportFailure(
            "no recognized listing cards; this is not evidence of an empty market"
        )
    return rows


def parse_file(path: Path, content: bytes) -> tuple[list[Observation], list[str]]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ImportFailure("save or export the file as UTF-8") from exc
    source_time = None
    extension = path.suffix.casefold()
    if extension == ".json":
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ImportFailure("malformed JSON") from exc
        if isinstance(payload, dict) and isinstance(payload.get("listings"), list):
            source_time = payload.get("timestamp")
            rows = payload["listings"]
            if "total_listings" in payload and payload["total_listings"] != len(rows):
                raise ImportFailure("total_listings disagrees with the listing array")
        elif isinstance(payload, list):
            rows = payload
        else:
            raise ImportFailure(
                "JSON must be a listing array or an object containing listings"
            )
    elif extension == ".csv":
        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames:
            raise ImportFailure("CSV has no header")
        reader.fieldnames = [name.strip().casefold() for name in reader.fieldnames]
        if not ({"title", "name"} & set(reader.fieldnames)) or not (
            {"price", "asking_price"} & set(reader.fieldnames)
        ):
            raise ImportFailure("CSV needs title and price columns")
        rows = list(reader)
    elif extension in (".html", ".htm"):
        rows = html_rows(text)
    else:
        raise ImportFailure("supported formats are HTML, JSON and CSV")
    fallback = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
    observations: dict[str, Observation] = {}
    disputed = set()
    issues = []
    for index, row in enumerate(rows, 1):
        try:
            if not isinstance(row, dict):
                raise ImportFailure("listing is not an object")
            observation = normalize(row, fallback, source_time)
            if observation.item_id in disputed:
                raise ImportFailure(
                    "item ID was excluded due to conflicting duplicate rows"
                )
            previous = observations.get(observation.item_id)
            if previous is not None and previous != observation:
                disputed.add(observation.item_id)
                del observations[observation.item_id]
                raise ImportFailure("conflicting duplicate item ID in one file")
            observations[observation.item_id] = observation
        except ImportFailure as exc:
            issues.append(f"row {index}: {exc}")
    if rows and not observations:
        raise ImportFailure(f"no usable observations ({len(issues)} rejected rows)")
    return list(observations.values()), issues


class Market:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(path)
        self.connection.row_factory = sqlite3.Row
        self.connection.executescript("""
            PRAGMA foreign_keys=ON;
            CREATE TABLE IF NOT EXISTS imports (
                digest TEXT PRIMARY KEY, source TEXT NOT NULL, imported_at TEXT NOT NULL,
                count INTEGER NOT NULL, issues TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS observations (
                import_digest TEXT NOT NULL REFERENCES imports(digest),
                item_id TEXT NOT NULL, title TEXT NOT NULL, price TEXT NOT NULL,
                shipping TEXT, currency TEXT NOT NULL, condition TEXT NOT NULL,
                price_kind TEXT NOT NULL, model TEXT NOT NULL, category TEXT NOT NULL,
                link TEXT NOT NULL, observed_at TEXT NOT NULL, time_basis TEXT NOT NULL,
                PRIMARY KEY (import_digest, item_id)
            );
            CREATE INDEX IF NOT EXISTS observation_time ON observations(item_id, observed_at);
        """)

    def close(self) -> None:
        self.connection.close()

    def import_file(self, path: Path) -> dict:
        if path.stat().st_size > 25 * 1024 * 1024:
            raise ImportFailure("file exceeds the 25 MiB limit")
        content = path.read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        existing = self.connection.execute(
            "SELECT count, issues FROM imports WHERE digest=?", (digest,)
        ).fetchone()
        if existing:
            return {
                "source": str(path),
                "status": "already_imported",
                "count": existing["count"],
                "issues": json.loads(existing["issues"]),
            }
        rows, issues = parse_file(path, content)
        columns = list(Observation.__dataclass_fields__)
        with self.connection:
            self.connection.execute(
                "INSERT INTO imports VALUES (?, ?, ?, ?, ?)",
                (
                    digest,
                    str(path.resolve()),
                    datetime.now(timezone.utc).isoformat(),
                    len(rows),
                    json.dumps(issues),
                ),
            )
            self.connection.executemany(
                "INSERT INTO observations (import_digest,"
                + ",".join(columns)
                + ") VALUES ("
                + ",".join("?" for _ in range(len(columns) + 1))
                + ")",
                [(digest, *asdict(row).values()) for row in rows],
            )
        return {
            "source": str(path),
            "status": "imported",
            "count": len(rows),
            "issues": issues,
        }

    def analyze(self, *, now: datetime | None = None) -> dict:
        now = now or datetime.now(timezone.utc)
        imports = [
            dict(row)
            for row in self.connection.execute(
                "SELECT source, imported_at, count, issues FROM imports ORDER BY imported_at, digest"
            )
        ]
        for record in imports:
            record["issues"] = json.loads(record["issues"])
        latest = [
            dict(row)
            for row in self.connection.execute("""
            SELECT * FROM (
                SELECT o.*, i.source, ROW_NUMBER() OVER (
                    PARTITION BY item_id ORDER BY observed_at DESC, i.imported_at DESC, import_digest DESC
                ) AS rank FROM observations o JOIN imports i ON i.digest=o.import_digest
            ) WHERE rank=1 ORDER BY model, currency, item_id
        """)
        ]
        buckets: dict[tuple, list[dict]] = {}
        for row in latest:
            row["model"], row["category"] = classify(row["title"])
            row["recency_weight"] = str(recency_weight(row, now))
            key = tuple(
                row[name]
                for name in ("model", "category", "currency", "condition", "price_kind")
            )
            buckets.setdefault(key, []).append(row)
        groups = []
        for key, rows in sorted(buckets.items()):
            prices = sorted(Decimal(row["price"]) for row in rows)
            weighted_prices = [
                (Decimal(row["price"]), Decimal(row["recency_weight"])) for row in rows
            ]
            delivered = [
                (
                    Decimal(row["price"]) + Decimal(row["shipping"]),
                    Decimal(row["recency_weight"]),
                )
                for row in rows
                if row["shipping"] is not None
            ]
            groups.append(
                dict(
                    zip(
                        ("model", "category", "currency", "condition", "price_kind"),
                        key,
                    )
                )
                | {
                    "count": len(rows),
                    "effective_count": str(
                        sum(weight for _, weight in weighted_prices).quantize(
                            Decimal("0.001")
                        )
                    ),
                    "evidence": (
                        "Recent observations"
                        if any(weight >= Decimal("0.0625") for _, weight in weighted_prices)
                        else "Old or uncertain observations only"
                    ),
                    "minimum": str(min(prices)),
                    "median": str(weighted_median(weighted_prices)),
                    "maximum": str(max(prices)),
                    "known_shipping": len(delivered),
                    "median_delivered": (
                        str(weighted_median(delivered)) if delivered else None
                    ),
                }
            )
        totals = self.connection.execute(
            "SELECT COUNT(*), MIN(observed_at), MAX(observed_at) FROM observations"
        ).fetchone()
        return {
            "generated_at": now.isoformat(),
            "imports": len(imports),
            "import_records": imports,
            "import_issues": sum(len(record["issues"]) for record in imports),
            "observations": totals[0],
            "distinct_items": len(latest),
            "first_observation": totals[1],
            "last_observation": totals[2],
            "groups": groups,
            "items": latest,
            "note": "Latest known observation per eBay ID; asking prices and current bids, not sales. Availability is unverified. Missing shipping is unknown. Currency defaults to USD when absent. File dates may be modification times.",
        }

    def history(self, item_id: str) -> list[dict]:
        rows = self.connection.execute(
            """
            SELECT o.*, i.source FROM observations o JOIN imports i ON i.digest=o.import_digest
            WHERE item_id=? ORDER BY observed_at, i.imported_at, import_digest
        """,
            (item_id,),
        )
        seen = set()
        history = []
        for row in rows:
            key = tuple(
                row[name]
                for name in (
                    "observed_at",
                    "price",
                    "shipping",
                    "currency",
                    "condition",
                    "price_kind",
                )
            )
            if key not in seen:
                entry = dict(row)
                entry["model"], entry["category"] = classify(entry["title"])
                history.append(entry)
                seen.add(key)
        return history
