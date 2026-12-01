"""Local saved-file import, report and per-item price history commands."""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import sqlite3
import sys
import webbrowser
from pathlib import Path

from .local_market import ImportFailure, Market
from .market_report import render_report


def default_directory() -> Path:
    return (
        Path(os.environ.get("LOCALAPPDATA", str(Path.home() / ".local" / "share")))
        / "PrusaMarket"
    )


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    try:
        return run(argv)
    except (ImportFailure, OSError, sqlite3.Error, TimeoutError) as exc:
        print(f"Prusa Market: {exc}", file=sys.stderr)
        return 1


def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database", type=Path, default=default_directory() / "market.sqlite3"
    )
    commands = parser.add_subparsers(dest="command")
    collecting = commands.add_parser(
        "collect", help="Read all-Prusa searches through the local Wield browser"
    )
    collecting.add_argument("--pages", type=int, choices=range(1, 4), default=1)
    collecting.add_argument("--open", action="store_true")
    collecting.add_argument(
        "--web-data",
        type=Path,
        default=default_directory() / "web/data",
        help="Web feed directory (contains current/, historical/ and metadata.json)",
    )
    exporting = commands.add_parser(
        "export-web",
        help="Re-export a completed collection receipt without new network reads",
    )
    exporting.add_argument("receipt", type=Path)
    exporting.add_argument(
        "--web-data", type=Path, default=default_directory() / "web/data"
    )
    commands.add_parser(
        "wield-status", help="Check the local browser connection without collecting"
    )
    importing = commands.add_parser(
        "import", help="Import files or a folder recursively"
    )
    importing.add_argument("paths", nargs="+", type=Path)
    reporting = commands.add_parser("report", help="Write a standalone HTML report")
    reporting.add_argument(
        "--output", type=Path, default=default_directory() / "report.html"
    )
    reporting.add_argument("--open", action="store_true")
    commands.add_parser("summary", help="Print JSON analysis")
    history = commands.add_parser(
        "history", help="Print observations for one eBay item ID"
    )
    history.add_argument("item_id")
    args = parser.parse_args(argv)
    if not args.command:
        return desktop(args.database)
    if args.command == "export-web":
        from .web_export import export_capture

        try:
            receipt = json.loads(args.receipt.read_text(encoding="utf-8"))
        except (ValueError, UnicodeError) as exc:
            raise ImportFailure("Choose a completed collection receipt.json") from exc
        if not isinstance(receipt, dict) or not isinstance(receipt.get("import"), dict):
            raise ImportFailure("Choose a completed collection receipt.json")
        receipt["import"]["source"] = str(args.receipt.parent / "listings.json")
        print(export_capture(receipt, args.web_data))
        return 0
    if args.command == "wield-status":
        from .wield import local_status

        print(json.dumps(asyncio.run(local_status()), indent=2))
        return 0
    market = Market(args.database)
    try:
        if args.command == "collect":
            from .web_export import export_capture
            from .wield import collect

            receipt = asyncio.run(
                collect(market, args.database.parent / "captures", args.pages)
            )
            receipt["web_snapshot"] = str(export_capture(receipt, args.web_data))
            output = args.database.parent / "report.html"
            write_report(market, output)
            print(json.dumps(receipt, ensure_ascii=False, indent=2))
            print(output.resolve())
            if args.open:
                webbrowser.open(output.resolve().as_uri())
            return int(bool(receipt["issues"] or receipt["import"]["issues"]))
        if args.command == "import":
            results = import_paths(market, args.paths)
            print(json.dumps(results, indent=2, ensure_ascii=False))
            return int(
                any(
                    result["status"] == "failed" or result.get("issues")
                    for result in results
                )
            )
        if args.command == "history":
            print(
                json.dumps(market.history(args.item_id), indent=2, ensure_ascii=False)
            )
        elif args.command == "summary":
            print(json.dumps(market.analyze(), indent=2, ensure_ascii=False))
        elif args.command == "report":
            write_report(market, args.output)
            print(args.output.resolve())
            if args.open:
                webbrowser.open(args.output.resolve().as_uri())
        return 0
    finally:
        market.close()


def import_paths(market: Market, paths: list[Path]) -> list[dict]:
    files = []
    for path in paths:
        if path.is_dir():
            files.extend(
                p
                for p in sorted(path.rglob("*"))
                if p.is_file()
                and p.suffix.casefold() in (".json", ".csv", ".html", ".htm")
            )
        else:
            files.append(path)
    results = []
    for path in dict.fromkeys(files):
        try:
            results.append(market.import_file(path))
        except (ImportFailure, OSError, csv.Error) as exc:
            results.append({"source": str(path), "status": "failed", "error": str(exc)})
    if not results:
        results.append(
            {"source": "", "status": "failed", "error": "no supported files found"}
        )
    return results


def write_report(market: Market, output: Path) -> None:
    if (
        output.resolve()
        == Path(
            market.connection.execute("PRAGMA database_list").fetchone()[2]
        ).resolve()
    ):
        raise ImportFailure("report output cannot overwrite the database")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(render_report(market.analyze()), encoding="utf-8")


def desktop(database: Path) -> int:
    """Use native file dialogs, then open the report and an import receipt."""
    import tkinter as tk
    from tkinter import filedialog, messagebox

    root = tk.Tk()
    root.withdraw()
    paths = filedialog.askopenfilenames(
        title="Import saved eBay results",
        filetypes=[
            ("Saved results", "*.html *.htm *.json *.csv"),
            ("All files", "*.*"),
        ],
    )
    if not paths:
        root.destroy()
        return 0
    market = Market(database)
    try:
        results = import_paths(market, [Path(path) for path in paths])
        report = database.parent / "report.html"
        receipt = database.parent / "last-import.json"
        receipt.write_text(
            json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        write_report(market, report)
        accepted = sum(result["status"] == "imported" for result in results)
        failed = sum(result["status"] == "failed" for result in results)
        issues = sum(len(result.get("issues", [])) for result in results)
        messagebox.showinfo(
            "Prusa Market",
            f"Imported {accepted} file(s); {failed} failed; {issues} row issue(s).\n\nImport details: {receipt}\n\nThe report uses all stored observations, including previous imports.",
        )
        webbrowser.open(report.resolve().as_uri())
        return int(failed > 0 or issues > 0)
    finally:
        market.close()
        root.destroy()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ImportFailure, OSError) as exc:
        print(f"Prusa Market: {exc}", file=sys.stderr)
        raise SystemExit(1)
