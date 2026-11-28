BOT_NAME = "ecom_scraper"
SPIDER_MODULES = ["ecom_scraper.spiders"]
NEWSPIDER_MODULE = "ecom_scraper.spiders"

# --- Politesse / éthique : on respecte robots.txt et on ne martèle pas les sites ---
ROBOTSTXT_OBEY = True
CONCURRENT_REQUESTS = 8
CONCURRENT_REQUESTS_PER_DOMAIN = 4
DOWNLOAD_DELAY = 0.5
RANDOMIZE_DOWNLOAD_DELAY = True
AUTOTHROTTLE_ENABLED = True
AUTOTHROTTLE_START_DELAY = 1
AUTOTHROTTLE_MAX_DELAY = 30
AUTOTHROTTLE_TARGET_CONCURRENCY = 2.0
DOWNLOAD_TIMEOUT = 30

# --- Erreurs réseau : retry natif Scrapy (timeouts, 5xx) ---
RETRY_ENABLED = True
RETRY_TIMES = 3
RETRY_HTTP_CODES = [500, 502, 504, 522, 524, 408]  # 403/429/503 gérés par BlockDetectionMiddleware

# --- Anti-blocage ---
BLOCK_MAX_RETRIES = 4
BLOCK_CIRCUIT_BREAKER = 20
DOWNLOADER_MIDDLEWARES = {
    "scrapy.downloadermiddlewares.useragent.UserAgentMiddleware": None,
    "ecom_scraper.middlewares.RotateUserAgentMiddleware": 400,
    "ecom_scraper.middlewares.BlockDetectionMiddleware": 560,
}
HTTPERROR_ALLOWED_CODES = [403, 429, 503]  # pour que le middleware les voie

ITEM_PIPELINES = {
    "ecom_scraper.pipelines.ValidationPipeline": 100,
    "ecom_scraper.pipelines.DedupPipeline": 200,
    "ecom_scraper.pipelines.LakeWriterPipeline": 900,
}

EXTENSIONS = {
    "ecom_scraper.monitoring.HealthCheckExtension": 500,
}

# Asyncio requis par scrapy-playwright
TWISTED_REACTOR = "twisted.internet.asyncioreactor.AsyncioSelectorReactor"

LOG_LEVEL = "INFO"
FEED_EXPORT_ENCODING = "utf-8"
