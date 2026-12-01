"""Publish portable snapshots using the webview's existing listing envelope."""

import json
import os
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from .local_market import ImportFailure, parse_file


def export_capture(receipt: dict, directory: Path) -> Path:
    """Export only this successful collection, never unrelated archived observations."""
    if receipt.get("status") != "imported":
        raise ImportFailure("Only a completed collection can update the web feed")
    if not isinstance(receipt.get("import"), dict) or not isinstance(
        receipt["import"].get("source"), str
    ):
        raise ImportFailure("Collection receipt has no normalized capture")
    if not all(
        isinstance(receipt.get(key), list) for key in ("queries", "pages", "issues")
    ) or not isinstance(receipt.get("pages_per_query"), int):
        raise ImportFailure("Collection receipt has invalid coverage metadata")
    capture = Path(receipt["import"]["source"])
    rows, issues = parse_file(capture, capture.read_bytes())
    if issues:
        raise ImportFailure("Normalized capture has import issues; web feed withheld")
    completion = receipt.get("completed_at") or max(
        (row.observed_at for row in rows), default=None
    )
    try:
        finished = datetime.fromisoformat(str(completion).replace("Z", "+00:00"))
        if finished.tzinfo is None:
            raise ValueError("missing timezone")
    except ValueError as exc:
        raise ImportFailure("Collection receipt has no valid completion time") from exc
    captured = max(
        (row.observed_at for row in rows),
        default=finished.astimezone(timezone.utc).isoformat(),
    )
    listings = []
    for row in rows:
        price = Decimal(row.price)
        shipping = Decimal(row.shipping) if row.shipping is not None else None
        listings.append(
            {
                "platform": "eBay",
                "item_id": row.item_id,
                "title": row.title,
                "price": float(price),
                "shipping_cost": float(shipping) if shipping is not None else None,
                "total_cost": float(price + shipping) if shipping is not None else None,
                "price_vs_official": None,
                "seller_info": "Not captured",
                "feedback_count": None,
                "rating_percent": None,
                "link": row.link,
                "category": "printer"
                if row.category in ("printer", "printer_kit", "printer_bundle")
                else "upgrade",
                "listing_kind": row.category,
                "model": row.model,
                "condition": row.condition,
                "currency": row.currency,
                "price_kind": row.price_kind,
                "auction_type": {
                    "asking": "Buy It Now",
                    "current_bid": "Auction",
                    "mixed": "Hybrid",
                }[row.price_kind],
                "observed_at": row.observed_at,
                "time_basis": row.time_basis,
                "end_time": None,
                "time_remaining": None,
                "seconds_remaining": None,
            }
        )
    payload = {
        "schema_version": 2,
        "timestamp": captured,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "total_listings": len(listings),
        "listings": listings,
        "coverage": {
            "route": "local Wield"
            if receipt.get("route") == "local"
            else "Saved capture replay",
            "queries": receipt["queries"],
            "pages_per_query": receipt["pages_per_query"],
            "pages": [
                {
                    key: page.get(key)
                    for key in ("query", "page", "retained", "reported_total")
                }
                for page in receipt["pages"]
                if isinstance(page, dict)
            ],
            "issues": receipt["issues"],
            "exhaustive": False,
        },
    }
    content = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    directory = directory.resolve()
    historical = (
        "historical/"
        + captured[:4]
        + "/"
        + captured[5:7]
        + "/listings_"
        + captured[:10].replace("-", "")
        + "_"
        + uuid4().hex[:8]
        + ".json"
    )

    # Write history and metadata before atomically replacing the webview's current file.
    def write(path: Path, value: str):
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + "." + uuid4().hex + ".tmp")
        try:
            temporary.write_text(value, encoding="utf-8")
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)

    metadata_path = directory / "metadata.json"
    if metadata_path.exists():
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        except (ValueError, UnicodeError) as exc:
            raise ImportFailure(
                "Existing web metadata is unreadable; feed unchanged"
            ) from exc
        if not isinstance(metadata, dict) or not isinstance(
            metadata.get("historical_files"), dict
        ):
            raise ImportFailure("Existing web metadata is invalid; feed unchanged")
    else:
        metadata = {"historical_files": {}}
    year = metadata["historical_files"].setdefault(captured[:4], {})
    if not isinstance(year, dict):
        raise ImportFailure("Existing web metadata year is invalid; feed unchanged")
    history = year.setdefault(captured[5:7], [])
    if not isinstance(history, list):
        raise ImportFailure("Existing web metadata month is invalid; feed unchanged")
    history.append(historical)
    metadata["last_updated"] = captured
    write(directory / historical, content)
    write(metadata_path, json.dumps(metadata, indent=2) + "\n")
    current = directory / "current/listings.json"
    write(current, content)
    return current
