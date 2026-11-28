"""Monitoring & alertes de fin de run.

À la fermeture du spider :
  1. calcule un rapport de santé (volume, taux d'erreur, fallbacks de sélecteurs, blocages) ;
  2. l'écrit dans le lake (container `monitoring`) -> historisé, requêtable par dbt ;
  3. envoie une alerte (webhook Slack/Teams/Discord) si le run est dégradé ;
  4. expose `health["healthy"]` -> run.py renvoie un code de sortie != 0 et Airflow échoue.
"""
from __future__ import annotations

import json
import logging
import os
import urllib.request
from datetime import UTC, datetime

from scrapy import signals

from ecom_scraper.extractors import site_config
from ecom_scraper.storage import lake_path, local_file, upload_to_adls

logger = logging.getLogger(__name__)

THRESHOLDS = {
    "max_error_rate": 0.05,     # > 5 % de requêtes en erreur
    "max_drop_rate": 0.10,      # > 10 % d'items rejetés par la validation
    "max_fallback_rate": 0.20,  # > 20 % d'items extraits via un fallback -> HTML a changé
    "max_blocks": 5,
}


def send_alert(title: str, lines: list[str]) -> None:
    url = os.getenv("ALERT_WEBHOOK_URL")
    text = f"🚨 {title}\n" + "\n".join(f"• {line}" for line in lines)
    logger.error(text)
    if not url:
        return
    # Compatible Slack ("text"), Discord ("content") et Teams workflows ("text").
    payload = json.dumps({"text": text, "content": text}).encode()
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=10)
    except Exception as exc:
        logger.error("Envoi de l'alerte impossible: %s", exc)


def build_health_report(spider_name: str, stats: dict, min_items: int) -> dict:
    items = stats.get("item_scraped_count", 0)
    dropped = stats.get("item_dropped_count", 0)
    requests = stats.get("downloader/request_count", 0) or 1
    errors = (
        stats.get("downloader/exception_count", 0)
        + stats.get("errors/request_failed", 0)
        + sum(v for k, v in stats.items() if k.startswith("downloader/response_status_count/5"))
    )
    fallbacks = stats.get("selectors/items_with_fallback", 0)
    fallback_fields = {k.split("/")[-1]: v for k, v in stats.items() if k.startswith("selectors/fallback/")}
    missing = {k.split("/")[-1]: v for k, v in stats.items() if k.startswith("selectors/missing/")}
    blocks = stats.get("blocking/detected", 0)

    total_seen = items + dropped or 1
    metrics = {
        "items_scraped": items,
        "items_dropped": dropped,
        "requests": requests,
        "error_rate": round(errors / requests, 4),
        "drop_rate": round(dropped / total_seen, 4),
        "fallback_rate": round(fallbacks / total_seen, 4),
        "blocks": blocks,
        "missing_fields": missing,
        "fallback_fields": fallback_fields,
        "list_not_found_pages": stats.get("selectors/list_not_found", 0),
    }

    problems = []
    if items < min_items:
        problems.append(f"Volume trop faible : {items} items (min attendu {min_items})")
    if metrics["error_rate"] > THRESHOLDS["max_error_rate"]:
        problems.append(f"Taux d'erreur {metrics['error_rate']:.1%}")
    if metrics["drop_rate"] > THRESHOLDS["max_drop_rate"]:
        problems.append(f"Taux de rejet validation {metrics['drop_rate']:.1%}")
    if metrics["fallback_rate"] > THRESHOLDS["max_fallback_rate"]:
        problems.append(
            f"Sélecteurs de secours utilisés sur {metrics['fallback_rate']:.1%} des items : le HTML a probablement changé"
        )
    if metrics["list_not_found_pages"]:
        problems.append(f"{metrics['list_not_found_pages']} page(s) sans liste produit (structure cassée ?)")
    if blocks > THRESHOLDS["max_blocks"]:
        problems.append(f"{blocks} blocages anti-bot détectés")
    if stats.get("blocking/circuit_open"):
        problems.append("Coupe-circuit anti-blocage déclenché : run interrompu")
    if stats.get("errors/upload_failed"):
        problems.append(f"Upload ADLS échoué : {stats.get('lake/upload_error')}")

    return {
        "spider": spider_name,
        "run_id": stats.get("lake/run_id"),
        "finished_at": datetime.now(UTC).isoformat(),
        "finish_reason": stats.get("finish_reason"),
        "healthy": not problems,
        "problems": problems,
        "metrics": metrics,
        "thresholds": THRESHOLDS | {"min_items": min_items},
    }


class HealthCheckExtension:
    def __init__(self, crawler):
        self.crawler = crawler
        self.report: dict | None = None

    @classmethod
    def from_crawler(cls, crawler):
        ext = cls(crawler)
        crawler.signals.connect(ext.spider_closed, signal=signals.spider_closed)
        return ext

    def spider_closed(self, spider, reason):
        stats = self.crawler.stats.get_stats()
        stats["finish_reason"] = reason
        try:
            min_items = int(getattr(spider, "min_items", None) or site_config(spider.name).get("min_items", 1))
        except KeyError:
            min_items = 1
        report = build_health_report(spider.name, stats, min_items)
        self.report = report
        spider.health_report = report

        date = datetime.now(UTC).strftime("%Y-%m-%d")
        relative = lake_path("monitoring", "runs", spider.name, date, f"{report['run_id']}.json")
        path = local_file("monitoring", relative)
        path.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
        try:
            upload_to_adls(path, "monitoring", relative)
        except Exception as exc:
            report["problems"].append(f"Upload du rapport de monitoring échoué : {exc}")
            report["healthy"] = False

        if report["healthy"]:
            spider.logger.info("✅ Run sain : %s", report["metrics"])
        else:
            send_alert(f"Scraper {spider.name} dégradé (run {report['run_id']})", report["problems"])
