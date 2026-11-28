# Image Airflow + 2 virtualenvs isolés (scraper / dbt) pour éviter les conflits de dépendances
# entre Airflow, Scrapy/Twisted et dbt.
ARG AIRFLOW_VERSION=3.0.6
FROM apache/airflow:${AIRFLOW_VERSION}-python3.12

USER root
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright
COPY requirements-scraper.txt requirements-dbt.txt /tmp/
RUN python -m venv /opt/venvs/scraper \
 && /opt/venvs/scraper/bin/pip install --no-cache-dir -r /tmp/requirements-scraper.txt \
 && /opt/venvs/scraper/bin/playwright install --with-deps chromium \
 && python -m venv /opt/venvs/dbt \
 && /opt/venvs/dbt/bin/pip install --no-cache-dir -r /tmp/requirements-dbt.txt \
 && chown -R airflow: /opt/venvs /opt/ms-playwright \
 && apt-get clean && rm -rf /var/lib/apt/lists/*

USER airflow
