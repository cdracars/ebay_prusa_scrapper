"""Fetch and validate the requested eBay result pages before allowing publication."""
import logging
import math
import re
import time
from typing import Any, Dict, Iterator, List

import requests
from bs4 import BeautifulSoup

from config.settings import EbayScraperConfig
from utils.rate_limiter import RequestRateLimiter
from .parser import parse_listing, get_total_pages


class ScrapeFailure(Exception):
    """A query was not complete enough to replace the published data."""

    def __init__(self, status: str, detail: str, *, cause: str = ""):
        super().__init__(detail)
        self.status = status
        self.cause = cause or status


def make_request(
    url: str, params: Dict[str, Any], rate_limiter: RequestRateLimiter
) -> requests.Response:
    """Return a successful response or fail closed; don't retry a denial."""
    detail = "no attempts configured"
    for attempt in range(EbayScraperConfig.MAX_RETRIES):
        try:
            with rate_limiter.limit_rate():
                response = requests.get(url, params=params, timeout=EbayScraperConfig.TIMEOUT)
                response.raise_for_status()
            return response
        except requests.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else None
            if status in (401, 403):
                raise ScrapeFailure("blocked", f"HTTP {status}") from exc
            if status is None:
                detail = "HTTP error without status"
            else:
                detail = f"HTTP {status}"
                if status < 500:
                    raise ScrapeFailure("unavailable", detail) from exc
        except requests.RequestException as exc:
            detail = type(exc).__name__
        if attempt + 1 < EbayScraperConfig.MAX_RETRIES:
            time.sleep(2 ** attempt)
    raise ScrapeFailure("unavailable", detail)


def parse_result_page(soup: BeautifulSoup, page_num: int) -> List[Dict[str, Any]]:
    """Accept recognizable listings, or an explicit first-page result count of zero."""
    rows = []
    cards = soup.select(".s-item")
    listing_cards = 0
    for card in cards:
        title_tag = card.select_one(".s-item__title")
        title = title_tag.get_text(" ", strip=True).casefold() if title_tag else ""
        if title == "shop on ebay":
            continue
        listing_cards += 1
        listing = parse_listing(card)
        if (not listing or not listing["title"] or not listing["link"]
                or not math.isfinite(listing["price"]) or listing["price"] <= 0):
            raise ScrapeFailure("invalid", f"page {page_num}: invalid listing card")
        rows.append(listing)

    heading = soup.select_one(".srp-controls__count-heading")
    heading_text = heading.get_text(" ", strip=True).casefold() if heading else ""
    explicit_zero = re.fullmatch(r"0\s+results?(?:\s+for(?:\s+.+)?)?", heading_text)
    if not listing_cards:
        if page_num == 1 and explicit_zero:
            return []
        raise ScrapeFailure("invalid", f"page {page_num}: no recognized listings or verified zero")
    if explicit_zero:
        raise ScrapeFailure("invalid", f"page {page_num}: zero count conflicts with listing cards")
    return rows


def scrape_ebay_listings(
    keyword: str,
    zip_code: str = "73120",
    max_pages: int = 1,
) -> Iterator[List[Dict[str, Any]]]:
    """Yield batches for a capped query; callers must consume before publishing."""
    if max_pages < 1:
        raise ValueError("max_pages must be positive")
    base_url = "https://www.ebay.com/sch/i.html"
    rate_limiter = RequestRateLimiter(EbayScraperConfig.REQUEST_DELAY)
    params = {"_nkw": keyword, "_stpos": zip_code, "_ipg": 50, "LH_PrefLoc": 2}
    seen = set()
    current_batch = []
    page_num = total_pages = 1
    completed_pages = 0

    while page_num <= total_pages:
        try:
            response = make_request(base_url, {**params, "_pgn": page_num}, rate_limiter)
            soup = BeautifulSoup(response.text, "html.parser")
            rows = parse_result_page(soup, page_num)
            if page_num == 1:
                total_pages = min(get_total_pages(soup), max_pages) if rows else 1
        except ScrapeFailure as exc:
            if completed_pages:
                raise ScrapeFailure(
                    "partial",
                    f"page {page_num} after {completed_pages} completed page(s): {exc}",
                    cause=exc.cause,
                ) from exc
            raise
        completed_pages += 1
        logging.info(
            "Collection page %s/%s for %s: %s parsed listing(s)",
            page_num, total_pages, keyword, len(rows),
        )
        for listing in rows:
            dedupe_key = (listing["title"], listing["link"])
            if dedupe_key not in seen:
                seen.add(dedupe_key)
                current_batch.append(listing)
            if len(current_batch) >= EbayScraperConfig.BATCH_SIZE:
                yield current_batch
                current_batch = []
        page_num += 1

    if current_batch:
        yield current_batch
