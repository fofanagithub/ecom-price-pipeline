"""Site statique paginé -> Scrapy pur (rapide, pas de navigateur)."""
from ecom_scraper.spiders.base import ConfigDrivenSpider


class BooksToScrapeSpider(ConfigDrivenSpider):
    name = "books_toscrape"
    allowed_domains = ["books.toscrape.com"]
    max_pages = 50
