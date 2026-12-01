"""Bounded, user-triggered reads through Wield's local browser MCP server."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from .local_market import ImportFailure, Market, normalize

RECIPE = "ebay.com/search-listings"
QUERIES = ("Prusa printer", "Prusa kit", "Prusa")


def unpack(result) -> dict:
    value = result.structuredContent
    if value is None:
        try:
            value = json.loads(
                "".join(c.text for c in result.content if c.type == "text")
            )
        except (ValueError, TypeError) as exc:
            raise ImportFailure("Wield returned an unreadable result") from exc
    if not isinstance(value, dict):
        raise ImportFailure("Wield returned a non-object result")
    if result.isError or value.get("ok") is False:
        error = value.get("error", {})
        code = error.get("code", "unknown") if isinstance(error, dict) else "unknown"
        raise ImportFailure(f"Wield stopped: {code}. {value.get('hint', '')}")
    return value


def server_parameters():
    from mcp import StdioServerParameters

    home = Path(os.environ.get("WIELD_HOME", str(Path.home() / ".wield")))
    script = home / "app" / "mcp.js"
    node = shutil.which("node")
    if not script.is_file() or not node:
        raise ImportFailure(
            "Install the pinned local Wield helper with scripts/setup-wield.py first"
        )
    # Do not forward API keys, development recipe overrides or unrelated credentials.
    names = (
        "PATH",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "SYSTEMROOT",
        "SYSTEMDRIVE",
        "TEMP",
        "TMP",
        "HOME",
    )
    env = {name: os.environ[name] for name in names if name in os.environ}
    env.update(WIELD_HOME=str(home), WIELD_TELEMETRY="0", WIELD_COUNTRY="US")
    return StdioServerParameters(command=node, args=[str(script)], env=env)


def connection_error(error: Exception) -> str:
    if isinstance(error, ImportFailure):
        return str(error)
    for child in getattr(error, "exceptions", ()):
        message = connection_error(child)
        if message:
            return message
    return ""


@asynccontextmanager
async def local_session():
    from mcp import ClientSession
    from mcp.client.stdio import stdio_client

    try:
        async with (
            stdio_client(server_parameters()) as (reader, writer),
            ClientSession(
                reader, writer, read_timeout_seconds=timedelta(seconds=90)
            ) as session,
        ):
            await session.initialize()
            yield session
    except Exception as exc:  # noqa: BLE001 -- SDK task groups wrap transport and domain errors.
        message = connection_error(exc)
        raise ImportFailure(
            message
            or "Local Wield connection failed; check wield-status and the capture receipt."
        ) from None


async def local_status() -> dict:
    async with local_session() as session:
        status = unpack(await session.call_tool("status", {}))
        # No account identifiers or unrelated browser site state in CLI output.
        return {
            key: status.get(key)
            for key in (
                "executor",
                "extension_version",
                "browser",
                "registry",
                "signatures",
                "telemetry",
                "hint",
            )
        }


def normalize_output(value: dict, captured: str) -> tuple[list[dict], list[str]]:
    """Map the documented US recipe output, preserving price uncertainty."""
    output = value.get("output")
    if value.get("ok") is not True or not isinstance(output, dict):
        raise ImportFailure("Wield did not confirm a successful results page")
    rows = output.get("listings")
    total = output.get("total")
    if (
        not isinstance(rows, list)
        or isinstance(total, bool)
        or not isinstance(total, int)
        or total < len(rows)
    ):
        raise ImportFailure("Wield results have an unsupported shape or count")
    if not rows and total != 0:
        raise ImportFailure(
            "Empty page with a nonzero result count; collection withheld"
        )
    normalized, issues = [], []
    for index, row in enumerate(rows, 1):
        try:
            if not isinstance(row, dict) or not isinstance(row.get("auction"), bool):
                raise ImportFailure("invalid listing or missing auction flag")
            # A range is not a single asking price, even when a minimum exists.
            if row.get("price_max_usd") is not None and row.get(
                "price_max_usd"
            ) != row.get("price_usd"):
                raise ImportFailure("price range excluded")
            mapped = {
                "item_id": row.get("id"),
                "title": row.get("title"),
                "price": row.get("price_text") or row.get("price_usd"),
                "shipping": row.get("shipping_usd"),
                "currency": "USD",
                "condition": row.get("condition"),
                "link": row.get("url"),
                "price_kind": "current_bid" if row["auction"] else "asking",
                "observed_at": captured,
            }
            observation = normalize(mapped, datetime.fromisoformat(captured))
            # Broad queries can include unrelated recommendations. Retain only Prusa titles.
            if "prusa" not in str(mapped["title"]).casefold():
                raise ImportFailure("title does not identify Prusa")
            normalized.append(asdict(observation))
        except ImportFailure as exc:
            issues.append(f"row {index}: {exc}")
    if rows and not normalized:
        raise ImportFailure("No usable Prusa observations on a returned page")
    return normalized, issues


async def collect(
    market: Market, captures: Path, pages: int = 1, *, read_page=None
) -> dict:
    """Read every requested page before importing one snapshot; never retry/fall back."""
    if not 1 <= pages <= 3:
        raise ImportFailure("pages must be between 1 and 3 (at most nine recipe calls)")
    if read_page is None:
        async with local_session() as session:
            status = unpack(await session.call_tool("status", {}))
            if status.get("executor") != "online":
                raise ImportFailure(
                    "Wield browser is offline. Load the prepared extension, then run collect again."
                )
            if not str(status.get("signatures", "")).startswith("verified"):
                raise ImportFailure(
                    "Wield recipe signatures are not verified; collection stopped"
                )

            async def read(params):
                return unpack(
                    await session.call_tool(
                        "run", {"recipe_id": RECIPE, "params": params}
                    )
                )

            return await collect(market, captures, pages, read_page=read)

    captures.mkdir(parents=True, exist_ok=True)
    run_id = (
        datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
    )
    folder = captures / run_id
    folder.mkdir()
    receipt = {
        "route": "local",
        "recipe": RECIPE,
        "queries": list(QUERIES),
        "pages_per_query": pages,
        "call_limit": pages * len(QUERIES),
        "pages": [],
        "issues": [],
        "status": "collecting",
    }
    collected = []
    try:
        for query in QUERIES:
            for page in range(1, pages + 1):
                params = {"query": query, "page": page, "include_sponsored": False}
                value = await asyncio.wait_for(read_page(params), timeout=90)
                captured = datetime.now(timezone.utc).isoformat()
                raw = folder / f"page-{len(receipt['pages']) + 1}.json"
                raw.write_text(
                    json.dumps(
                        {"captured_at": captured, "params": params, "response": value},
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )
                rows, issues = normalize_output(value, captured)
                # Compare without capture time when merging overlapping query pages.
                collected.extend(rows)
                receipt["pages"].append(
                    {
                        "query": query,
                        "page": page,
                        "raw_file": str(raw),
                        "retained": len(rows),
                        "reported_total": value["output"]["total"],
                    }
                )
                receipt["issues"].extend(
                    f"{query}, page {page}, {issue}" for issue in issues
                )
        # Quarantine conflicting prices/content across overlapping queries.
        unique, disputed = {}, set()
        for row in collected:
            comparable = {k: v for k, v in row.items() if k != "observed_at"}
            item = row["item_id"]
            if item in unique and unique[item][0] != comparable:
                disputed.add(item)
            unique[item] = (comparable, row)
        receipt["issues"].extend(
            f"conflicting duplicate item excluded: {item}" for item in sorted(disputed)
        )
        rows = [row for item, (_, row) in unique.items() if item not in disputed]
        if collected and not rows:
            raise ImportFailure("All observations conflicted; collection withheld")
        snapshot = folder / "listings.json"
        snapshot.write_text(
            json.dumps({"listings": rows}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        receipt["import"] = market.import_file(snapshot)
        receipt["completed_at"] = datetime.now(timezone.utc).isoformat()
        receipt["status"] = "imported"
        return receipt
    except BaseException as exc:
        receipt["status"] = "withheld"
        receipt["error"] = str(exc) or type(exc).__name__
        raise
    finally:
        receipt["receipt_file"] = str(folder / "receipt.json")
        (folder / "receipt.json").write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8"
        )
