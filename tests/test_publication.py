"""Offline end-to-end collection/publication regression tests."""
import json
import runpy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from requests import Response

from ebay_prusa_scrapper import main
from ebay_prusa_scrapper.scraper import ebay_scraper
from ebay_prusa_scrapper.utils.file_saving import save_listings


EMPTY = '<h1 class="srp-controls__count-heading">0 results for Prusa</h1>'
UNKNOWN = '<h1>Unexpected response</h1>'
LAYOUT_DRIFT = '<h1 class="srp-controls__count-heading">1 result</h1><div>New layout</div>'
CARD = (
    '<li class="s-item"><div class="s-item__title">Prusa MK4 3D Printer</div>'
    '<div class="s-item__price">$550.00</div>'
    '<a class="s-item__link" href="https://www.ebay.com/itm/123006789123">View</a>'
    '</li>'
)
TWO_PAGES = '<ul class="pagination__items"><li><a>2</a></li></ul>'
BAD_CARD = CARD.replace("$550.00", "price unavailable")


def response(status, html=""):
    value = Response()
    value.status_code = status
    value.url = "https://www.ebay.com/sch/i.html"
    value._content = html.encode("utf-8")
    return value


class ScraperPublicationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.output = Path(temp.name)
        save_listings([{"title": "Last known good"}], str(self.output))
        self.saved_before = self.read_tree()
        self.cur = self.output / "current" / "listings.json"

    def read_tree(self):
        return {p.relative_to(self.output): p.read_bytes() for p in self.output.rglob("*.json")}

    def invoke(self, replies):
        publish = lambda rows: save_listings(rows, str(self.output))
        with patch.object(main, "save_listings", side_effect=publish) as writer, \
             patch.object(ebay_scraper.requests, "get", side_effect=replies) as get, \
             patch.object(ebay_scraper.time, "sleep"), \
             self.assertLogs(level="INFO") as logs:
            rc = main.main()
        return rc, writer, get, "\n".join(logs.output)

    def assert_withheld(self, replies, expected):
        rc, writer, get, stderr = self.invoke(replies)
        self.assertEqual(self.saved_before, self.read_tree(), "untrusted run changed snapshot bytes")
        self.assertEqual(rc, 1)
        writer.assert_not_called()
        self.assertIn("status=" + expected, stderr)
        return get, stderr

    def test_forbidden_is_not_an_empty_market_and_stops_immediately(self):
        get, stderr = self.assert_withheld([response(403) for _ in range(12)], "blocked")
        self.assertIn("HTTP 403", stderr)
        self.assertEqual(get.call_count, 1)

    def test_command_exits_nonzero_before_publication_on_denial(self):
        with patch.object(ebay_scraper.requests, "get", return_value=response(403)) as get, \
             patch("ebay_prusa_scrapper.utils.file_saving.save_listings") as writer, \
             self.assertLogs(level="ERROR"), \
             self.assertRaises(SystemExit) as stopped:
            runpy.run_path(main.__file__, run_name="__main__")
        self.assertEqual(stopped.exception.code, 1)
        self.assertEqual(get.call_count, 1)
        writer.assert_not_called()
        self.assertEqual(self.saved_before, self.read_tree())

    def test_later_page_failure_does_not_publish_partial_snapshot(self):
        get, stderr = self.assert_withheld(
            lambda url, *, params, timeout: (
                response(403) if params.get("_pgn") == 2
                else response(200, CARD + TWO_PAGES)
            ),
            "partial",
        )
        self.assertIn("cause=blocked", stderr)
        self.assertEqual(get.call_count, 2)

    def test_later_query_failure_does_not_publish_partial_snapshot(self):
        _, stderr = self.assert_withheld(
            lambda url, *, params, timeout: (
                response(200, EMPTY) if params["_nkw"] == "Prusa MK3S"
                else response(403)
            ),
            "partial",
        )
        self.assertIn("cause=blocked", stderr)

    def test_unknown_success_response_is_invalid_not_zero(self):
        self.assert_withheld([response(200, UNKNOWN) for _ in range(8)], "invalid")

    def test_nonempty_results_without_cards_is_invalid_not_zero(self):
        self.assert_withheld([response(200, LAYOUT_DRIFT) for _ in range(8)], "invalid")

    def test_invalid_required_price_does_not_publish(self):
        self.assert_withheld([response(200, BAD_CARD) for _ in range(8)], "invalid")

    def test_verified_empty_all_queries_can_publish(self):
        rc, writer, get, _ = self.invoke([response(200, EMPTY) for _ in range(8)])
        self.assertEqual(rc, 0)
        self.assertEqual(get.call_count, 4)
        writer.assert_called_once_with([])
        self.assertEqual(json.loads(self.cur.read_text())["total_listings"], 0)

    def test_valid_capped_search_collects_once_per_query(self):
        rc, writer, get, _ = self.invoke([response(200, CARD) for _ in range(8)])
        self.assertEqual(rc, 0)
        self.assertEqual(get.call_count, 4)
        writer.assert_called_once()
        self.assertEqual(json.loads(self.cur.read_text())["total_listings"], 4)
