"""Tests unitaires + test bout-en-bout du scraper sur fixtures HTML servies en local."""
from __future__ import annotations

import functools
import json
import os
import subprocess
import sys
import threading
from decimal import Decimal
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from ecom_scraper.extractors import extract_fields, parse_price, parse_rating, site_config
from ecom_scraper.middlewares import BlockDetectionMiddleware
from ecom_scraper.monitoring import build_health_report
from scrapy.http import HtmlResponse, Request

FIXTURES = Path(__file__).parent / "fixtures"
SCRAPER_DIR = Path(__file__).resolve().parents[1]


def html_response(path: Path, url="https://books.toscrape.com/catalogue/page-1.html", status=200):
    return HtmlResponse(url=url, body=path.read_bytes(), encoding="utf-8", status=status, request=Request(url))


# ---------- parsing des prix ----------
@pytest.mark.parametrize(
    "raw, expected, currency",
    [
        ("£51.77", Decimal("51.77"), "GBP"),
        ("$1,099.99", Decimal("1099.99"), "USD"),
        ("1 299,00 €", Decimal("1299.00"), "EUR"),
        ("1.299,00 €", Decimal("1299.00"), "EUR"),
        ("249 DH", Decimal("249"), "MAD"),
        ("47,82 £", Decimal("47.82"), "GBP"),
        ("", None, None),
        ("Prix indisponible", None, None),
    ],
)
def test_parse_price(raw, expected, currency):
    value, cur = parse_price(raw)
    assert value == expected
    if expected is not None:
        assert cur == currency


def test_parse_rating():
    assert parse_rating("star-rating Three") == 3
    assert parse_rating("4") == 4
    assert parse_rating(None) is None


# ---------- résilience aux changements de HTML ----------
LAPTOP_CARD_2026 = """
<div class="card thumbnail"><div class="product-wrapper card-body"><div class="caption">
  <h4 class="price float-end pull-right" itemprop="offers">$295.99</h4>
  <h4><a href="/test-sites/e-commerce/scroll/product/60" class="title" title="Asus VivoBook X441NA-GA190">Asus</a></h4>
  <p class="card-text description">Asus VivoBook X441NA-GA190 Chocolate Black</p></div>
  <div class="ratings"><p class="review-count float-end pull-right"><span itemprop="reviewCount">1</span> reviews</p>
  <p><span class="ws-icon ws-icon-star"></span><span class="ws-icon ws-icon-star"></span><span class="ws-icon ws-icon-star"></span></p>
  </div></div></div>
"""


def test_laptops_current_html_uses_nominal_selectors():
    cfg = site_config("webscraper_laptops")
    url = "https://webscraper.io/test-sites/e-commerce/scroll/computers/laptops"
    resp = HtmlResponse(url=url, body=LAPTOP_CARD_2026.encode(), encoding="utf-8", request=Request(url))
    res = extract_fields(resp.css("div.thumbnail")[0], cfg["fields"])
    assert res.fallbacks == [] and res.missing == []
    assert parse_price(res.data["price"]) == (Decimal("295.99"), "USD")
    assert parse_rating(res.data["rating"]) == 3
    assert res.data["reviews_count"] == "1"

def test_nominal_selectors_no_fallback():
    cfg = site_config("books_toscrape")
    resp = html_response(FIXTURES / "books/catalogue/page-1.html")
    node = resp.css("article.product_pod")[0]
    res = extract_fields(node, cfg["fields"])
    assert res.data["title"] == "A Light in the Attic"
    assert res.data["price"] == "£51.77"
    assert res.fallbacks == []


def test_redesigned_page_uses_fallbacks():
    cfg = site_config("books_toscrape")
    resp = html_response(FIXTURES / "books/catalogue/page-2.html")
    assert not resp.css("article.product_pod"), "la fixture simule un redesign"
    node = resp.css("ol.row li article")[0]
    res = extract_fields(node, cfg["fields"])
    assert res.data["title"] == "Sharp Objects"
    assert parse_price(res.data["price"])[0] == Decimal("47.82")
    assert {"title", "price"} <= set(res.fallbacks)


# ---------- détection de blocage ----------
def test_block_detection():
    blocked = html_response(FIXTURES / "blocked.html")
    ok = html_response(FIXTURES / "books/catalogue/page-1.html")
    assert BlockDetectionMiddleware.is_blocked(blocked).startswith("marker_")
    assert BlockDetectionMiddleware.is_blocked(ok) is None
    assert BlockDetectionMiddleware.is_blocked(html_response(FIXTURES / "books/catalogue/page-1.html", status=429)) == "status_429"


# ---------- règles de santé ----------
def test_health_report_healthy_and_unhealthy():
    base = {"item_scraped_count": 600, "downloader/request_count": 50, "lake/run_id": "r1"}
    assert build_health_report("books_toscrape", base, min_items=500)["healthy"]

    degraded = base | {"item_scraped_count": 10, "selectors/items_with_fallback": 8, "blocking/detected": 9}
    report = build_health_report("books_toscrape", degraded, min_items=500)
    assert not report["healthy"]
    joined = " ".join(report["problems"])
    assert "Volume trop faible" in joined and "HTML a probablement changé" in joined and "blocages" in joined


# ---------- bout-en-bout : vrai crawl Scrapy sur un serveur HTTP local ----------
@pytest.fixture
def local_site():
    handler = functools.partial(SimpleHTTPRequestHandler, directory=str(FIXTURES / "books"))
    handler.log_message = lambda *a, **k: None
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def test_end_to_end_crawl_writes_bronze_and_flags_redesign(local_site, tmp_path):
    env = os.environ | {"LOCAL_LAKE_ROOT": str(tmp_path), "PYTHONPATH": str(SCRAPER_DIR)}
    env.pop("AZURE_STORAGE_CONNECTION_STRING", None)
    env.pop("ALERT_WEBHOOK_URL", None)
    proc = subprocess.run(
        [sys.executable, "-m", "ecom_scraper.run", "--spider", "books_toscrape",
         "--start-url", f"{local_site}/catalogue/page-1.html", "--min-items", "1", "--run-id", "test-run"],
        cwd=SCRAPER_DIR, env=env, capture_output=True, text=True, timeout=120,
    )

    bronze = list((tmp_path / "bronze").rglob("*.jsonl"))
    assert len(bronze) == 1, proc.stderr[-3000:]
    assert "source=books_toscrape/ingestion_date=" in bronze[0].as_posix()
    rows = [json.loads(line) for line in bronze[0].read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 5  # 3 + 2 valides, l'item sans prix est rejeté
    assert {r["title"] for r in rows} >= {"A Light in the Attic", "Sapiens: A Brief History of Humankind"} or \
           {r["title"] for r in rows} >= {"A Light in the Attic", "Sapiens"}
    assert all(r["price"] > 0 and r["run_id"] == "test-run" for r in rows)

    report = json.loads(next((tmp_path / "monitoring").rglob("*.json")).read_text(encoding="utf-8"))
    assert report["metrics"]["items_dropped"] == 1
    # La page 2 « redesignée » fait dépasser le seuil de fallbacks -> run dégradé -> exit 1 pour Airflow
    assert not report["healthy"]
    assert any("HTML a probablement changé" in p for p in report["problems"])
    assert proc.returncode == 1
