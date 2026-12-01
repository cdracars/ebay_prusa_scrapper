"""Collection limits, withholding, mapping and whole-printer classification."""

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from bs4 import BeautifulSoup

from ebay_prusa_scrapper.local_market import ImportFailure, Market, classify
from ebay_prusa_scrapper.market_report import render_report
from ebay_prusa_scrapper.wield import (
    collect,
    connection_error,
    normalize_output,
    unpack,
)

if sys.version_info < (3, 11):
    from exceptiongroup import ExceptionGroup
else:
    from builtins import ExceptionGroup

ROW = {
    "id": "123000000001",
    "title": "Original Prusa MK4S 3D printer kit",
    "price_usd": 500,
    "price_text": "$500.00",
    "auction": False,
    "price_max_usd": None,
    "shipping_usd": None,
    "condition": "Brand New",
    "url": "https://www.ebay.com/itm/123000000001",
}


def page(rows):
    return {"ok": True, "output": {"total": len(rows), "listings": rows}}


class ClassificationTests(unittest.TestCase):
    def test_every_family_and_decimal_generations(self):
        for model in (
            "MK1",
            "MK2",
            "MK2.5S",
            "MK3S+",
            "MK3.5S",
            "MK3.9S",
            "MK4S",
            "MINI+",
            "CORE ONE",
            "CORE ONE+",
            "CORE ONE L",
            "CORE ONE L+",
            "XL",
            "XL+",
            "SL1",
            "SL1S",
            "HT90",
            "SLX",
            "AFS",
        ):
            with self.subTest(model=model):
                self.assertEqual(
                    classify(f"Original Prusa {model} 3D printer"), (model, "printer")
                )
                self.assertEqual(
                    classify(f"Original Prusa {model} unassembled kit")[1],
                    "printer_kit",
                )
        self.assertEqual(
            classify("Prusa Signature Oak printer"), ("Signature Oak", "printer")
        )
        self.assertEqual(
            classify("Prusa future-model 3D printer kit"), ("Unknown", "printer_kit")
        )

    def test_parts_upgrades_and_bundles_stay_separate(self):
        for title in (
            "Prusa MK4S build plate",
            "Prusa MK4S LoveBoard",
            "Prusa MK3 to MK4 upgrade kit",
            "Prusa printed parts kit",
            "Prusa MK4 fan shroud",
            "MMU3 kit for Prusa MK4",
            "Prusa CW1S wash and cure",
            "Prusa MINI heatbed",
            "Nozzle for Prusa XL",
            "Enclosure for Prusa CORE ONE",
            "Original Prusa rubber pads for MK4S",
            "Original Prusa thumb screw M4x8 - CORE One, MK4",
            "Heater block Prusa CORE One MK4S",
            "Original Prusa timing pulley",
        ):
            self.assertEqual(classify(title)[1], "parts_or_upgrade", title)
        for title in (
            "Prusa MK4S printer with MMU3 and enclosure",
            "Prusa XL printer bundle",
        ):
            self.assertEqual(classify(title)[1], "printer_bundle", title)
        self.assertEqual(classify("Prusa MK4S 3D Printer Kit")[1], "printer_kit")
        self.assertEqual(classify("Prusa i3 clone 3D printer")[1], "unclassified")


class CollectionTests(unittest.TestCase):
    def test_report_excludes_parts_from_primary_price_table(self):
        path = self.root / "listings.json"
        path.write_text(
            json.dumps(
                [
                    {
                        "title": "Prusa MK4S printer kit",
                        "price": 500,
                        "item_id": "123000000001",
                    },
                    {
                        "title": "Prusa MK4S thumb screw",
                        "price": 2,
                        "item_id": "123000000002",
                    },
                ]
            )
        )
        self.market.import_file(path)
        soup = BeautifulSoup(render_report(self.market.analyze()), "html.parser")
        first_table = soup.find("table").get_text()
        self.assertIn("printer_kit", first_table)
        self.assertNotIn("parts_or_upgrade", first_table)
        self.assertIn("parts_or_upgrade", soup.find("details").get_text())

    def test_mcp_tool_errors_and_nested_transport_errors_are_readable(self):
        failure = ImportFailure("Wield browser is offline")
        self.assertEqual(
            connection_error(
                ExceptionGroup("session", [ExceptionGroup("transport", [failure])])
            ),
            str(failure),
        )
        result = SimpleNamespace(
            structuredContent=None,
            isError=False,
            content=[SimpleNamespace(type="text", text='{"ok": true, "output": {}}')],
        )
        self.assertTrue(unpack(result)["ok"])
        result.structuredContent = {
            "ok": False,
            "error": {"code": "limit_exceeded"},
            "hint": "Wait before another run",
        }
        with self.assertRaisesRegex(ImportFailure, "limit_exceeded"):
            unpack(result)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.market = Market(self.root / "market.sqlite3")
        self.addCleanup(self.market.close)

    def test_bounded_overlap_dedup_and_reclassification_of_existing_rows(self):
        calls = []

        async def read(params):
            calls.append(params)
            return page([ROW])

        receipt = asyncio.run(
            collect(self.market, self.root / "captures", 2, read_page=read)
        )
        self.assertEqual(len(calls), 6)
        self.assertEqual(
            {p["query"] for p in calls}, {"Prusa", "Prusa printer", "Prusa kit"}
        )
        self.assertEqual(receipt["import"]["count"], 1)
        self.assertTrue(Path(receipt["receipt_file"]).is_file())
        self.market.connection.execute(
            "UPDATE observations SET category='printer', model='Unknown'"
        )
        self.assertEqual(self.market.analyze()["items"][0]["category"], "printer_kit")
        self.assertEqual(self.market.history(ROW["id"])[0]["model"], "MK4S")

    def test_a_later_failed_page_withholds_whole_run_and_stops(self):
        calls = []

        async def read(params):
            calls.append(params)
            if len(calls) == 2:
                raise ImportFailure("site_challenge")
            return page([ROW])

        with self.assertRaisesRegex(ImportFailure, "site_challenge"):
            asyncio.run(collect(self.market, self.root / "captures", read_page=read))
        self.assertEqual(len(calls), 2)
        self.assertEqual(self.market.analyze()["imports"], 0)
        receipt = next((self.root / "captures").glob("*/receipt.json"))
        self.assertEqual(json.loads(receipt.read_text())["status"], "withheld")

    def test_mapping_preserves_bid_shipping_and_rejects_ranges(self):
        rows, issues = normalize_output(
            page(
                [
                    ROW | {"auction": True, "shipping_usd": 0},
                    ROW | {"price_max_usd": 700},
                ]
            ),
            "2026-12-01T12:00:00+00:00",
        )
        self.assertEqual(rows[0]["price_kind"], "current_bid")
        self.assertEqual(rows[0]["shipping"], "0.00")
        self.assertEqual(len(issues), 1)
        self.assertEqual(len(rows), 1)
        self.assertIsNone(
            normalize_output(page([ROW]), "2026-12-01T12:00:00+00:00")[0][0]["shipping"]
        )

    def test_empty_or_malformed_output_cannot_masquerade_as_zero(self):
        for value in (
            {"ok": False},
            {"ok": True, "output": {}},
            {"ok": True, "output": {"listings": [], "total": 20}},
        ):
            with self.assertRaises(ImportFailure):
                normalize_output(value, "2026-12-01T12:00:00+00:00")
        self.assertEqual(
            normalize_output(page([]), "2026-12-01T12:00:00+00:00"), ([], [])
        )

    def test_cross_query_conflict_is_quarantined(self):
        calls = []

        async def read(params):
            calls.append(params)
            return page(
                [
                    ROW | {"price_text": f"${500 + len(calls)}"},
                    ROW
                    | {
                        "id": "123000000002",
                        "url": "https://www.ebay.com/itm/123000000002",
                    },
                ]
            )

        receipt = asyncio.run(
            collect(self.market, self.root / "captures", read_page=read)
        )
        self.assertEqual(receipt["import"]["count"], 1)
        self.assertIn("conflicting duplicate", receipt["issues"][0])

    def test_call_limit_validates_before_network_or_capture(self):
        async def read(params):
            self.fail("must not read")

        for pages in (0, 4):
            with self.assertRaises(ImportFailure):
                asyncio.run(
                    collect(self.market, self.root / "captures", pages, read_page=read)
                )
