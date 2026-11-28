"""Site rendu en JavaScript avec scroll infini -> scrapy-playwright."""
import scrapy

from ecom_scraper.spiders.base import ConfigDrivenSpider

try:
    from scrapy_playwright.page import PageMethod
except ImportError:  # permet d'importer le module (tests) sans playwright installé
    PageMethod = None

SCROLL_JS = """
async () => {
  let previous = 0;
  for (let i = 0; i < 20; i++) {
    window.scrollTo(0, document.body.scrollHeight);
    await new Promise(r => setTimeout(r, 800));
    const count = document.querySelectorAll('div.thumbnail, div.product-wrapper').length;
    if (count === previous) break;
    previous = count;
  }
  return previous;
}
"""


class WebscraperLaptopsSpider(ConfigDrivenSpider):
    name = "webscraper_laptops"
    allowed_domains = ["webscraper.io"]
    max_pages = 1  # tout est sur une page à scroll infini

    custom_settings = {
        "DOWNLOAD_HANDLERS": {
            "http": "scrapy_playwright.handler.ScrapyPlaywrightDownloadHandler",
            "https": "scrapy_playwright.handler.ScrapyPlaywrightDownloadHandler",
        },
        "PLAYWRIGHT_BROWSER_TYPE": "chromium",
        "PLAYWRIGHT_LAUNCH_OPTIONS": {"headless": True},
        "PLAYWRIGHT_DEFAULT_NAVIGATION_TIMEOUT": 45_000,
        # Bloque images/polices : 3-5x plus rapide, moins de bande passante
        "PLAYWRIGHT_ABORT_REQUEST": "ecom_scraper.spiders.webscraper_laptops.should_abort_request",
        "CONCURRENT_REQUESTS": 2,
    }

    def make_request(self, url: str, **kwargs) -> scrapy.Request:
        meta = {
            "playwright": True,
            "playwright_page_methods": [
                PageMethod("wait_for_selector", "div.thumbnail, div.product-wrapper", timeout=20_000),
                PageMethod("evaluate", SCROLL_JS),
            ],
        }
        return scrapy.Request(url, callback=self.parse, errback=self.on_error, meta=meta, **kwargs)


def should_abort_request(request) -> bool:
    return request.resource_type in {"image", "font", "media"}
