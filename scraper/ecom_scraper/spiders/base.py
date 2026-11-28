"""Spider générique piloté par selectors.yaml."""
from __future__ import annotations

from datetime import UTC, datetime

import scrapy

from ecom_scraper.extractors import extract_fields, parse_price, parse_rating, select_items, site_config


class ConfigDrivenSpider(scrapy.Spider):
    """Les spiders concrets ne définissent que `name` / `site` (et le rendu JS si besoin)."""

    site: str = ""
    max_pages: int = 100

    def __init__(self, *args, max_pages: int | None = None, start_url: str | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self.cfg = site_config(self.site or self.name)
        if max_pages is not None:
            self.max_pages = int(max_pages)
        self.start_urls_override = [start_url] if start_url else None
        if start_url:  # tests sur fixture locale / miroir
            self.allowed_domains = None
        self.pages_seen = 0

    async def start(self):
        for url in self.start_urls_override or self.cfg["start_urls"]:
            yield self.make_request(url)

    # Surchargé par les spiders Playwright
    def make_request(self, url: str, **kwargs) -> scrapy.Request:
        return scrapy.Request(url, callback=self.parse, errback=self.on_error, **kwargs)

    def on_error(self, failure):
        self.crawler.stats.inc_value("errors/request_failed")
        self.logger.error("Requête échouée: %s (%s)", failure.request.url, failure.value)

    def parse(self, response):
        self.pages_seen += 1
        stats = self.crawler.stats

        nodes, list_idx = select_items(response, self.cfg["list"]["item"])
        if not nodes:
            # Page vide = structure cassée OU blocage non détecté : on le signale fort.
            stats.inc_value("selectors/list_not_found")
            self.logger.warning("Aucun produit trouvé sur %s", response.url)
            return
        if list_idx:
            stats.inc_value("selectors/fallback/list_item")

        scraped_at = datetime.now(UTC).isoformat()
        for node in nodes:
            res = extract_fields(node, self.cfg["fields"])
            for f in res.fallbacks:
                stats.inc_value(f"selectors/fallback/{f}")
            if res.fallbacks or list_idx:
                stats.inc_value("selectors/items_with_fallback")
            for f in res.missing:
                stats.inc_value(f"selectors/missing/{f}")

            data = res.data
            price, currency = parse_price(data.get("price"), self.cfg.get("currency_default"))
            yield {
                "source": self.name,
                "title": data.get("title"),
                "price": float(price) if price is not None else None,
                "price_raw": data.get("price"),
                "currency": currency,
                "availability": data.get("availability"),
                "rating": parse_rating(data.get("rating")),
                "url": response.urljoin(data["url"]) if data.get("url") else None,
                "image_url": response.urljoin(data["image_url"]) if data.get("image_url") else None,
                "description": data.get("description"),
                "page_url": response.url,
                "scraped_at": scraped_at,
                "_selector_fallbacks": res.fallbacks,
                "_missing_fields": res.missing,
            }

        yield from self.follow_next(response)

    def follow_next(self, response):
        if self.pages_seen >= self.max_pages:
            return
        for css in self.cfg["list"].get("next_page", []):
            href = response.css(css).get()
            if href:
                yield self.make_request(response.urljoin(href))
                return
