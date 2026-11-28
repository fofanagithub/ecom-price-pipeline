"""Pipelines d'items : validation -> déduplication -> écriture bronze (JSONL) -> ADLS."""
from __future__ import annotations

import json
from datetime import UTC, datetime

from scrapy.exceptions import DropItem

from ecom_scraper.extractors import site_config
from ecom_scraper.storage import lake_path, local_file, upload_to_adls


class ValidationPipeline:
    """Rejette les items invalides et compte les causes (visibles dans le monitoring)."""

    def __init__(self, stats):
        self.stats = stats

    @classmethod
    def from_crawler(cls, crawler):
        return cls(crawler.stats)

    def process_item(self, item, spider=None):
        source = item.get("source")
        required = site_config(source).get("required", ["title", "price", "url"])
        for field in required:
            if item.get(field) in (None, ""):
                self.stats.inc_value(f"validation/dropped/missing_{field}")
                raise DropItem(f"Champ obligatoire manquant: {field}")

        price = item["price"]
        if not isinstance(price, (int, float)) or price <= 0 or price > 1_000_000:
            self.stats.inc_value("validation/dropped/bad_price")
            raise DropItem(f"Prix aberrant: {price!r} ({item.get('price_raw')!r})")

        if item.get("title") and len(item["title"]) > 500:
            item["title"] = item["title"][:500]
        return item


class DedupPipeline:
    def __init__(self, stats):
        self.stats = stats
        self.seen: set[str] = set()

    @classmethod
    def from_crawler(cls, crawler):
        return cls(crawler.stats)

    def process_item(self, item, spider=None):
        key = item["url"]
        if key in self.seen:
            self.stats.inc_value("validation/dropped/duplicate")
            raise DropItem(f"Doublon: {key}")
        self.seen.add(key)
        return item


class LakeWriterPipeline:
    """Zone bronze : données brutes, immuables, une ligne JSON par produit."""

    def __init__(self, crawler):
        self.crawler = crawler
        self.stats = crawler.stats
        self.fh = None

    @classmethod
    def from_crawler(cls, crawler):
        return cls(crawler)

    def open_spider(self, spider=None):
        spider = spider or self.crawler.spider
        now = datetime.now(UTC)
        self.run_id = getattr(spider, "run_id", None) or now.strftime("%Y%m%dT%H%M%SZ")
        self.ingestion_date = now.strftime("%Y-%m-%d")
        self.relative = lake_path("bronze", "products", spider.name, self.ingestion_date, f"{self.run_id}.jsonl")
        self.local = local_file("bronze", self.relative)
        self.fh = open(self.local, "w", encoding="utf-8")
        self.stats.set_value("lake/run_id", self.run_id)
        self.stats.set_value("lake/bronze_path", self.relative)

    def process_item(self, item, spider=None):
        record = dict(item)
        record["run_id"] = self.run_id
        record["ingested_at"] = datetime.now(UTC).isoformat()
        self.fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        self.stats.inc_value("lake/rows_written")
        return item

    def close_spider(self, spider=None):
        if self.fh:
            self.fh.close()
        if self.stats.get_value("lake/rows_written", 0) == 0:
            # Pas de fichier vide dans le lake : il fausserait les modèles dbt.
            self.local.unlink(missing_ok=True)
            return
        try:
            uploaded = upload_to_adls(self.local, "bronze", self.relative)
            self.stats.set_value("lake/uploaded", uploaded)
        except Exception as exc:  # l'échec d'upload doit faire échouer la tâche Airflow
            self.stats.set_value("lake/upload_error", str(exc))
            self.stats.inc_value("errors/upload_failed")
            (spider or self.crawler.spider).logger.exception("Upload ADLS échoué")
