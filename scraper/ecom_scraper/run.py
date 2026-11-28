"""Point d'entrée utilisé par Airflow.

    python -m ecom_scraper.run --spider books_toscrape [--max-pages 3] [--run-id ...]

Code de sortie :
    0 = run sain ; 1 = run dégradé (alerte envoyée) -> la tâche Airflow échoue et peut être retentée.
"""
from __future__ import annotations

import argparse
import json
import sys

from scrapy.crawler import CrawlerProcess
from scrapy.utils.project import get_project_settings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--spider", required=True)
    parser.add_argument("--max-pages", type=int, default=None)
    parser.add_argument("--run-id", default=None, help="Ex. le run_id Airflow, pour la traçabilité")
    parser.add_argument("--min-items", type=int, default=None, help="Surcharge le seuil de santé")
    parser.add_argument("--start-url", default=None, help="Remplace l'URL de départ (tests, miroir local)")
    args = parser.parse_args(argv)

    process = CrawlerProcess(get_project_settings())
    kwargs = {}
    if args.max_pages is not None:
        kwargs["max_pages"] = args.max_pages
    if args.start_url:
        kwargs["start_url"] = args.start_url
    crawler = process.create_crawler(args.spider)
    process.crawl(crawler, **kwargs)
    # Attributs posés avant l'ouverture du spider
    spider_cls = crawler.spidercls
    if args.run_id:
        spider_cls.run_id = args.run_id.replace(":", "").replace("+", "")
    if args.min_items is not None:
        spider_cls.min_items = args.min_items
    process.start()

    report = getattr(crawler.spider, "health_report", None)
    if report is None:
        print("Aucun rapport de santé produit", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, default=str, ensure_ascii=False))
    return 0 if report["healthy"] else 1


if __name__ == "__main__":
    sys.exit(main())
