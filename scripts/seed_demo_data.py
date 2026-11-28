"""Génère N jours de faux historique bronze + monitoring, pour développer dbt
sans attendre des semaines de scraping réel.

    python scripts/seed_demo_data.py --days 14
"""
from __future__ import annotations

import argparse
import json
import random
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "data"

# Générateurs locaux à graine fixe : relancer le script (même un autre jour) réécrit exactement
# les mêmes prix pour une date donnée, sinon les tables incrémentales dbt voient de faux sauts de prix.
_catalog_rng = random.Random(42)
CATALOG = {
    "books_toscrape": ("GBP", [(f"Book #{i}", round(_catalog_rng.uniform(10, 60), 2)) for i in range(40)]),
    "webscraper_laptops": ("USD", [(f"Laptop model {i}", round(_catalog_rng.uniform(300, 1800), 2)) for i in range(15)]),
}


def main(days: int) -> None:
    today = datetime.now(UTC).replace(hour=6, minute=0, second=0, microsecond=0)
    for d in range(days, 0, -1):
        ts = today - timedelta(days=d - 1)
        date = ts.strftime("%Y-%m-%d")
        run_id = ts.strftime("%Y%m%dT%H%M%SZ")
        for source, (currency, products) in CATALOG.items():
            rng = random.Random(f"{source}|{date}")  # dépend de la date, pas de l'ordre d'exécution
            out = ROOT / "bronze/products" / f"source={source}" / f"ingestion_date={date}" / f"demo_{run_id}.jsonl"
            out.parent.mkdir(parents=True, exist_ok=True)
            with out.open("w", encoding="utf-8") as fh:
                for i, (title, base) in enumerate(products):
                    # ~15 % de chance de promo / hausse ce jour-là
                    factor = rng.choice([1] * 17 + [0.8, 0.9, 1.1])
                    price = round(base * factor, 2)
                    fh.write(json.dumps({
                        "source": source, "title": title, "price": price,
                        "price_raw": f"{price}", "currency": currency,
                        "availability": rng.choice(["In stock"] * 9 + ["Out of stock"]),
                        "rating": rng.randint(1, 5),
                        "url": f"https://example.test/{source}/{i}",
                        "image_url": None, "description": None, "page_url": None,
                        "scraped_at": ts.isoformat(), "ingested_at": ts.isoformat(),
                        "run_id": f"demo_{run_id}",
                        "_selector_fallbacks": [], "_missing_fields": [],
                    }) + "\n")

            report = ROOT / "monitoring/runs" / f"source={source}" / f"ingestion_date={date}" / f"demo_{run_id}.json"
            report.parent.mkdir(parents=True, exist_ok=True)
            healthy = rng.random() > 0.1
            report.write_text(json.dumps({
                "spider": source, "run_id": f"demo_{run_id}", "finished_at": ts.isoformat(),
                "finish_reason": "finished", "healthy": healthy,
                "problems": [] if healthy else ["Taux d'erreur 7.2%"],
                "metrics": {"items_scraped": len(products), "items_dropped": 0, "requests": 50,
                            "error_rate": 0.0 if healthy else 0.072, "drop_rate": 0.0,
                            "fallback_rate": 0.0, "blocks": 0},
            }, indent=2), encoding="utf-8")
    print(f"Données de démo écrites sous {ROOT} ({days} jours)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=14)
    main(parser.parse_args().days)
