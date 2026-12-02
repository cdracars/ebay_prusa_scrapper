"""Synthetic saved files exercise ingestion, provenance and market summaries."""

import contextlib
import io
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from ebay_prusa_scrapper.local_cli import import_paths, main, write_report
from ebay_prusa_scrapper.local_market import ImportFailure, Market, classify, money
from ebay_prusa_scrapper.market_report import render_report

ITEM = "820394366257"
ROW = {
    "title": "Original Prusa MK4S 3D Printer",
    "price": 450,
    "link": "https://www.ebay.com/itm/" + ITEM,
    "shipping_cost": None,
}


class LocalMarketTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / "market.sqlite3"
        self.market = Market(self.db)
        self.addCleanup(self.market.close)

    def save(self, name, value):
        path = self.root / name
        path.write_text(
            json.dumps(value) if not isinstance(value, str) else value, encoding="utf-8"
        )
        return path

    def test_old_volume_and_unknown_dates_do_not_outvote_fresh_prices(self):
        old_rows = [
            ROW | {
                "price": 100,
                "link": f"https://www.ebay.com/itm/{820394366300 + i}",
                "shipping_cost": 10,
            }
            for i in range(20)
        ]
        self.market.import_file(self.save("old.json", {
            "timestamp": "2025-09-01T12:00:00Z", "listings": old_rows,
        }))
        self.market.import_file(self.save("fresh.json", {
            "timestamp": "2026-12-01T12:00:00Z",
            "listings": [ROW | {"price": 500, "shipping_cost": 20}],
        }))
        self.market.import_file(self.save("undated.json", [ROW | {
            "price": 900, "link": "https://www.ebay.com/itm/820394366299",
            "shipping_cost": 30,
        }]))
        now = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
        result = self.market.analyze(now=now)
        group = result["groups"][0]
        self.assertEqual(group["median"], "500.00")
        self.assertEqual(group["median_delivered"], "520.00")
        self.assertEqual(group["count"], 22)
        self.assertEqual(group["effective_count"], "1.021")
        self.assertEqual((group["minimum"], group["maximum"]), ("100.00", "900.00"))
        later = self.market.analyze(now=datetime(2026, 12, 8, 12, tzinfo=timezone.utc))
        fresh = next(row for row in later["items"] if row["item_id"] == ITEM)
        self.assertEqual(fresh["recency_weight"], "0.5")
        self.assertEqual(len(self.market.history(ITEM)), 1)

    def test_old_only_even_sample_is_labelled_and_keeps_midpoint(self):
        self.market.import_file(self.save("old.json", {
            "timestamp": "2025-09-01T12:00:00Z",
            "listings": [
                ROW | {"price": 100},
                ROW | {"price": 500, "link": "https://www.ebay.com/itm/820394366258"},
            ],
        }))
        result = self.market.analyze(now=datetime(2026, 12, 1, tzinfo=timezone.utc))
        self.assertEqual(result["groups"][0]["median"], "300.00")
        self.assertEqual(
            result["groups"][0]["evidence"], "Old or uncertain observations only"
        )
        report = render_report(result)
        self.assertIn("Weighted median", report)
        self.assertIn("Old or uncertain observations only", report)

    def test_snapshot_reimport_does_not_inflate_items_or_observations(self):
        path = self.save(
            "first.json", {"timestamp": "2025-09-01T12:00:00Z", "listings": [ROW, ROW]}
        )
        with patch(
            "socket.create_connection", side_effect=AssertionError("no networking")
        ):
            first = self.market.import_file(path)
            second = self.market.import_file(path)
        self.assertEqual(first["count"], 1)
        self.assertEqual(second["status"], "already_imported")
        analysis = self.market.analyze()
        self.assertEqual(
            (analysis["imports"], analysis["observations"], analysis["distinct_items"]),
            (1, 1, 1),
        )
        self.assertEqual(analysis["groups"][0]["known_shipping"], 0)
        self.assertIsNone(analysis["groups"][0]["median_delivered"])

    def test_latest_is_by_source_time_not_import_order_and_history_survives(self):
        newer = self.save(
            "newer.json",
            {"timestamp": "2025-09-02T12:00:00Z", "listings": [ROW | {"price": 400}]},
        )
        older = self.save(
            "older.json",
            {"timestamp": "2025-09-01T12:00:00Z", "listings": [ROW | {"price": 600}]},
        )
        self.market.import_file(newer)
        self.market.import_file(older)
        analysis = self.market.analyze()
        self.assertEqual(analysis["groups"][0]["median"], "400.00")
        self.assertEqual(analysis["distinct_items"], 1)
        self.assertEqual(
            [row["price"] for row in self.market.history(ITEM)], ["600.00", "400.00"]
        )

    def test_csv_keeps_currencies_and_bids_in_separate_groups(self):
        path = self.save(
            "prices.csv",
            "title,price,shipping,item_id,currency,price_kind,condition\n"
            "Prusa MK4S,500,Free shipping,820394366257,USD,asking,used\n"
            "Prusa MK4S,400,unknown,820394366258,EUR,asking,used\n"
            "Prusa MK4S,300,15,820394366259,USD,current_bid,used\n",
        )
        self.market.import_file(path)
        groups = self.market.analyze()["groups"]
        self.assertEqual(len(groups), 3)
        dollar_ask = next(
            row
            for row in groups
            if row["currency"] == "USD" and row["price_kind"] == "asking"
        )
        self.assertEqual(dollar_ask["median_delivered"], "500.00")
        self.assertIn(
            "capture time unknown", self.market.analyze()["items"][0]["time_basis"]
        )

    def test_html_supports_saved_card_layouts_and_ignores_page_scripts(self):
        for index, style in enumerate(("s-item", "s-card")):
            path = self.save(
                f"page{index}.html",
                f"<script>fetch('https://example.invalid')</script>"
                f"<li class='{style}'><a href='https://www.ebay.com/itm/{ITEM}'>"
                f"<div class='{style}__title'>Prusa MK4S 3D Printer</div></a>"
                f"<span class='{style}__price'>US $585.00</span></li>",
            )
            self.assertEqual(self.market.import_file(path)["count"], 1)
        self.assertEqual(self.market.analyze()["distinct_items"], 1)

    def test_error_page_and_bad_rows_do_not_replace_good_observations(self):
        self.market.import_file(self.save("good.json", [ROW]))
        error = self.save("error.html", "<h1>Something went wrong on our end</h1>")
        bad = self.save("invalid.json", [ROW | {"price": "300 to 600"}])
        for path in (error, bad):
            with self.assertRaises(ImportFailure):
                self.market.import_file(path)
        self.assertEqual(self.market.analyze()["observations"], 1)
        self.assertEqual(self.market.analyze()["imports"], 1)

    def test_rejected_rows_are_reported_and_conflicting_duplicates_excluded(self):
        valid = ROW | {"link": "https://www.ebay.com/itm/820394366258"}
        path = self.save(
            "conflict.json", [ROW, ROW | {"price": 600}, valid, {"title": "missing"}]
        )
        result = self.market.import_file(path)
        self.assertEqual(result["count"], 1)
        self.assertEqual(len(result["issues"]), 2)
        self.assertEqual(self.market.analyze()["items"][0]["item_id"], "820394366258")

    def test_bad_json_metadata_and_timestamps_are_rejected(self):
        for index, value in enumerate(
            (
                {"metadata": []},
                {"listings": [ROW], "total_listings": 0},
                [ROW | {"timestamp": "not a date"}],
            )
        ):
            with self.assertRaises(ImportFailure):
                self.market.import_file(self.save(f"bad{index}.json", value))
        self.assertEqual(self.market.analyze()["imports"], 0)

    def test_naive_timestamp_uncertainty_is_explicit(self):
        self.market.import_file(
            self.save(
                "old.json", {"timestamp": "2025-09-02T12:00:00", "listings": [ROW]}
            )
        )
        self.assertIn(
            "timezone unknown", self.market.analyze()["items"][0]["time_basis"]
        )

    def test_title_classification_does_not_use_price_thresholds(self):
        self.assertEqual(classify("Prusa MK4S 3D Printer"), ("MK4S", "printer"))
        self.assertEqual(classify("Prusa MK3S+ printer"), ("MK3S+", "printer"))
        self.assertEqual(classify("Prusa MINI+ sheet"), ("MINI+", "parts_or_upgrade"))
        self.assertEqual(classify("Prusa CORE ONE L"), ("CORE ONE L", "printer"))

    def test_report_escapes_titles_and_does_not_overwrite_database(self):
        self.market.import_file(
            self.save("unsafe.json", [ROW | {"title": "<script>alert(1)</script>"}])
        )
        report = render_report(self.market.analyze())
        self.assertNotIn("<script>", report)
        self.assertIn("&lt;script&gt;", report)
        self.assertIn("default-src 'none'", report)
        with self.assertRaises(ImportFailure):
            write_report(self.market, self.db)

    def test_import_folder_continues_after_bad_file_and_cli_report_is_local(self):
        inputs = self.root / "inputs"
        inputs.mkdir()
        (inputs / "good.json").write_text(json.dumps([ROW]))
        (inputs / "bad.json").write_text("{broken")
        self.assertEqual(
            {row["status"] for row in import_paths(self.market, [inputs])},
            {"imported", "failed"},
        )
        output = self.root / "report.html"
        with (
            contextlib.redirect_stdout(io.StringIO()),
            patch("webbrowser.open") as browser,
        ):
            self.assertEqual(
                main(["--database", str(self.db), "report", "--output", str(output)]), 0
            )
            browser.assert_not_called()
        self.assertTrue(output.is_file())

    def test_money_rejects_ranges_negative_nonfinite_and_unknowns(self):
        for value in ("$300 to $600", "-50", "nan", "inf", "TBD", True):
            self.assertIsNone(money(value))
        self.assertIsNone(money("shipping varies", shipping=True))
        self.assertEqual(money("US $1,234.50"), "1234.50")
        self.assertEqual(money("Free shipping", shipping=True), "0.00")


if __name__ == "__main__":
    unittest.main()
