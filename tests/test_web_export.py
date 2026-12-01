"""The collection feed remains readable by the legacy and redesigned webviews."""

import asyncio
import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from ebay_prusa_scrapper.local_market import ImportFailure, Market
from ebay_prusa_scrapper.web_export import export_capture
from ebay_prusa_scrapper.wield import collect


class WebExportTests(unittest.TestCase):
    def test_successful_capture_keeps_legacy_shape_and_precise_categories(self):
        with (
            tempfile.TemporaryDirectory() as temp,
            closing(Market(Path(temp) / "market.sqlite3")) as market,
        ):
            root = Path(temp)

            async def read(params):
                return {
                    "ok": True,
                    "output": {
                        "total": 1,
                        "listings": [
                            {
                                "id": "123000000001",
                                "title": "Prusa XL unassembled printer kit",
                                "price_usd": 500,
                                "auction": False,
                                "shipping_usd": None,
                                "url": "https://www.ebay.com/itm/123000000001",
                            }
                        ],
                    },
                }

            receipt = asyncio.run(collect(market, root / "captures", read_page=read))
            path = export_capture(receipt, root / "web/data")
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(payload["total_listings"], 1)
            item = payload["listings"][0]
            self.assertIsInstance(item["price"], float)
            self.assertEqual(item["category"], "printer")
            self.assertEqual(item["listing_kind"], "printer_kit")
            self.assertEqual(item["auction_type"], "Buy It Now")
            self.assertIsNone(item["shipping_cost"])
            self.assertIsNone(item["total_cost"])
            self.assertIsNone(item["price_vs_official"])
            self.assertNotIn(str(root), path.read_text(encoding="utf-8"))
            metadata = json.loads((root / "web/data/metadata.json").read_text())
            historical = next((root / "web/data/historical").rglob("*.json"))
            self.assertEqual(json.loads(historical.read_text()), payload)
            self.assertTrue(metadata["historical_files"])
            before = path.read_bytes()
            with self.assertRaises(ImportFailure):
                export_capture(receipt | {"status": "withheld"}, root / "web/data")
            self.assertEqual(path.read_bytes(), before)
            (root / "web/data/metadata.json").write_text("{broken", encoding="utf-8")
            with self.assertRaises(ImportFailure):
                export_capture(receipt, root / "web/data")
            self.assertEqual(path.read_bytes(), before)

    def test_verified_empty_collection_has_a_dated_empty_feed(self):
        with (
            tempfile.TemporaryDirectory() as temp,
            closing(Market(Path(temp) / "market.sqlite3")) as market,
        ):

            async def read(params):
                return {"ok": True, "output": {"total": 0, "listings": []}}

            receipt = asyncio.run(
                collect(market, Path(temp) / "captures", read_page=read)
            )
            path = export_capture(receipt, Path(temp) / "web")
            payload = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(payload["total_listings"], 0)
            self.assertTrue(payload["timestamp"].endswith("+00:00"))
            self.assertEqual(len(payload["coverage"]["pages"]), 3)
