"""DAG quotidien : scraping (en parallèle par site) -> tests de fraîcheur -> dbt build -> export gold.

    scrape.books_toscrape ─┐
                           ├─> dbt_source_freshness -> dbt_build -> export_gold_to_adls
    scrape.webscraper_laptops ┘

- Chaque spider est isolé : un site cassé n'empêche pas l'autre d'être collecté
  (trigger_rule=all_done sur la suite + contrôle de fraîcheur dbt).
- Retries avec backoff exponentiel sur le scraping (blocages temporaires).
- Alerte webhook sur échec de tâche et sur SLA dépassé.
"""
from __future__ import annotations

import json
import os
import urllib.request
from datetime import datetime, timedelta

from airflow.utils.task_group import TaskGroup

from airflow import DAG

try:  # Airflow 3
    from airflow.providers.standard.operators.bash import BashOperator
except ImportError:  # Airflow 2.x
    from airflow.operators.bash import BashOperator

PROJECT = os.getenv("PROJECT_DIR", "/opt/project")
SCRAPER_PY = os.getenv("SCRAPER_PYTHON", "/opt/venvs/scraper/bin/python")
DBT_BIN = os.getenv("DBT_BIN", "/opt/venvs/dbt/bin/dbt")

SPIDERS = {
    # spider: options CLI (on peut limiter les pages en dev)
    "books_toscrape": os.getenv("BOOKS_ARGS", ""),
    "webscraper_laptops": os.getenv("LAPTOPS_ARGS", ""),
}


def notify_failure(context) -> None:
    url = os.getenv("ALERT_WEBHOOK_URL")
    ti = context["task_instance"]
    text = (
        f"❌ Airflow : {ti.dag_id}.{ti.task_id} a échoué "
        f"(essai {ti.try_number}, run {context.get('run_id')})\nLogs : {getattr(ti, 'log_url', '')}"
    )
    print(text)
    if url:
        data = json.dumps({"text": text, "content": text}).encode()
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
        try:
            urllib.request.urlopen(req, timeout=10)
        except Exception as exc:  # ne jamais masquer l'erreur d'origine
            print(f"Webhook KO : {exc}")


default_args = {
    "owner": "data-eng",
    "retries": 2,
    "retry_delay": timedelta(minutes=5),
    "retry_exponential_backoff": True,
    "max_retry_delay": timedelta(minutes=30),
    "on_failure_callback": notify_failure,
    "execution_timeout": timedelta(minutes=45),
}

common_env = {
    "PATH": "/usr/local/bin:/usr/bin:/bin",
    "LOCAL_LAKE_ROOT": f"{PROJECT}/data",
    "AZURE_STORAGE_CONNECTION_STRING": os.getenv("AZURE_STORAGE_CONNECTION_STRING", ""),
    "ALERT_WEBHOOK_URL": os.getenv("ALERT_WEBHOOK_URL", ""),
    "PLAYWRIGHT_BROWSERS_PATH": os.getenv("PLAYWRIGHT_BROWSERS_PATH", "/opt/ms-playwright"),
}

dbt_env = common_env | {
    "DBT_TARGET": os.getenv("DBT_TARGET", "local"),
    "DUCKDB_PATH": f"{PROJECT}/data/warehouse.duckdb",
    "BRONZE_GLOB": os.getenv("BRONZE_GLOB", f"{PROJECT}/data/bronze/products/*/*/*.jsonl"),
    "MONITORING_GLOB": os.getenv("MONITORING_GLOB", f"{PROJECT}/data/monitoring/runs/*/*/*.json"),
}
DBT = f"cd {PROJECT}/dbt && {DBT_BIN} --no-use-colors"

with DAG(
    dag_id="ecom_prices_pipeline",
    description="Scraping e-commerce -> ADLS (bronze) -> dbt (silver/gold)",
    start_date=datetime(2026, 1, 1),
    schedule="0 5 * * *",  # 05:00 UTC tous les jours
    catchup=False,
    max_active_runs=1,
    default_args=default_args,
    tags=["scraping", "dbt", "azure"],
) as dag:
    with TaskGroup("scrape") as scrape:
        for spider, extra in SPIDERS.items():
            BashOperator(
                task_id=spider,
                bash_command=(
                    f"cd {PROJECT}/scraper && {SCRAPER_PY} -m ecom_scraper.run "
                    f"--spider {spider} --run-id {{{{ ts_nodash }}}} {extra}"
                ),
                env=common_env,
                append_env=True,
                pool="scraping",  # créé au démarrage (cf. docker-compose) : limite la charge sur les sites
            )

    freshness = BashOperator(
        task_id="dbt_source_freshness",
        bash_command=f"{DBT} source freshness --profiles-dir .",
        env=dbt_env,
        append_env=True,
        trigger_rule="all_done",  # on transforme ce qui est arrivé, même si un site a échoué
        retries=0,
    )

    dbt_build = BashOperator(
        task_id="dbt_build",
        bash_command=f"{DBT} build --profiles-dir .",
        env=dbt_env,
        append_env=True,
        retries=1,
    )

    export_gold = BashOperator(
        task_id="export_gold_to_adls",
        bash_command=f"cd {PROJECT} && /opt/venvs/dbt/bin/python scripts/export_gold.py",
        env=dbt_env,
        append_env=True,
    )

    scrape >> freshness >> dbt_build >> export_gold
