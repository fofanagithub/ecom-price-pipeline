"""Gestion des blocages anti-bot.

- Rotation de User-Agent.
- Détection des pages de blocage (403/429/503, captcha, "access denied"...)
  même quand le serveur renvoie un 200 « soft block ».
- Retry avec backoff exponentiel + respect de l'en-tête Retry-After.
- Coupe-circuit : au-delà de N blocages, on arrête le spider proprement
  plutôt que de se faire bannir (et le monitoring alerte).
"""
from __future__ import annotations

import random

from scrapy import signals
from scrapy.downloadermiddlewares.retry import get_retry_request
from scrapy.exceptions import IgnoreRequest

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_6) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Safari/605.1.15",
    "Mozilla/5.0 (X11; Linux x86_64; rv:144.0) Gecko/20100101 Firefox/144.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:144.0) Gecko/20100101 Firefox/144.0",
]

BLOCK_STATUS = {403, 429, 503}
BLOCK_MARKERS = (
    b"captcha",
    b"access denied",
    b"are you a robot",
    b"unusual traffic",
    b"cf-chl",  # challenge Cloudflare
    b"request blocked",
)


class RotateUserAgentMiddleware:
    def process_request(self, request, spider=None):
        request.headers["User-Agent"] = random.choice(USER_AGENTS)
        request.headers.setdefault("Accept-Language", "fr-FR,fr;q=0.9,en;q=0.8")


class BlockDetectionMiddleware:
    def __init__(self, crawler):
        self.crawler = crawler
        self.stats = crawler.stats
        self.max_retries = crawler.settings.getint("BLOCK_MAX_RETRIES", 4)
        self.circuit_breaker = crawler.settings.getint("BLOCK_CIRCUIT_BREAKER", 20)
        self.blocks = 0

    @classmethod
    def from_crawler(cls, crawler):
        mw = cls(crawler)
        crawler.signals.connect(mw.spider_opened, signal=signals.spider_opened)
        return mw

    def spider_opened(self, spider):
        self.blocks = 0

    @staticmethod
    def is_blocked(response) -> str | None:
        if response.status in BLOCK_STATUS:
            return f"status_{response.status}"
        body = response.body[:20_000].lower()
        for marker in BLOCK_MARKERS:
            if marker in body:
                return f"marker_{marker.decode()}"
        return None

    def process_response(self, request, response, spider=None):
        spider = spider or self.crawler.spider
        reason = self.is_blocked(response)
        if not reason:
            return response

        self.blocks += 1
        self.stats.inc_value("blocking/detected")
        self.stats.inc_value(f"blocking/reason/{reason}")
        spider.logger.warning("Blocage détecté (%s) sur %s", reason, response.url)

        if self.blocks >= self.circuit_breaker:
            self.stats.set_value("blocking/circuit_open", True)
            self.crawler.engine.close_spider(spider, "blocked_circuit_breaker")
            raise IgnoreRequest("Coupe-circuit anti-blocage déclenché")

        retries = request.meta.get("block_retry_times", 0)
        if retries >= self.max_retries:
            self.stats.inc_value("blocking/gave_up")
            raise IgnoreRequest(f"Abandon après {retries} tentatives ({reason})")

        # Backoff exponentiel avec jitter, ou Retry-After si fourni.
        retry_after = response.headers.get(b"Retry-After")
        delay = float(retry_after) if retry_after and retry_after.isdigit() else min(60, 2 ** (retries + 1)) + random.random()

        new_request = get_retry_request(
            request,
            spider=spider,
            reason=f"blocked:{reason}",
            max_retry_times=self.max_retries,
        )
        if new_request is None:
            raise IgnoreRequest("Retries épuisés")
        new_request.meta["block_retry_times"] = retries + 1
        new_request.dont_filter = True
        self._slow_down(request, delay, spider)
        return new_request

    def _slow_down(self, request, delay: float, spider) -> None:
        """Augmente le délai du « slot » du domaine : toutes les requêtes suivantes ralentissent."""
        try:
            downloader = self.crawler.engine.downloader
            slot = downloader.slots.get(downloader.get_slot_key(request))
            if slot is not None and slot.delay < delay:
                slot.delay = delay
                spider.logger.info("Ralentissement du domaine à %.1fs entre requêtes", delay)
        except Exception:  # API interne de Scrapy : on ne casse jamais le crawl pour ça
            pass
