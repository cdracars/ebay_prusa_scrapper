"""Entry point for the eBay Prusa scraper."""
import logging

from ebay_prusa_scrapper.scraper.ebay_scraper import ScrapeFailure, scrape_ebay_listings
from ebay_prusa_scrapper.utils.file_saving import save_listings


logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")


def main() -> int:
    """Publish only when every configured, capped search completed."""
    keywords = ["Prusa MK3S", "Prusa MK4", "Prusa MINI", "Prusa Core One"]
    all_listings = []
    completed_queries = 0
    for keyword in keywords:
        query_listings = []
        try:
            for batch in scrape_ebay_listings(keyword, "73120", 2):
                query_listings.extend(batch)
        except ScrapeFailure as exc:
            status = "partial" if completed_queries else exc.status
            logging.error(
                "Collection withheld: status=%s cause=%s query=%r completed_queries=%s/%s detail=%s",
                status, exc.cause, keyword, completed_queries, len(keywords), exc,
            )
            return 1
        completed_queries += 1
        all_listings.extend(query_listings)
        logging.info("Collection query complete: query=%r listings=%s", keyword, len(query_listings))

    save_listings(all_listings)
    status = "complete" if all_listings else "verified_empty"
    logging.info("Collection published: status=%s listings=%s", status, len(all_listings))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
