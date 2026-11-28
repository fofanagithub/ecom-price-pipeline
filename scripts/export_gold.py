"""Exporte les tables gold de DuckDB en Parquet vers le container `gold` d'ADLS.

    python scripts/export_gold.py [--duckdb data/warehouse.duckdb]

Le Parquet dans le lake est le "contrat" pour les consommateurs (Power BI, Synapse
serverless, Databricks, un autre dbt...), indépendamment de DuckDB.
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scraper"))
from ecom_scraper.storage import upload_to_adls  # noqa: E402

GOLD_TABLES = ["fct_daily_prices", "dim_products", "mart_price_changes", "mart_scrape_health"]


def main(db_path: str) -> None:
    snapshot = datetime.now(UTC).strftime("%Y-%m-%d")
    con = duckdb.connect(db_path, read_only=True)
    schemas = {r[0] for r in con.execute("select distinct table_schema from information_schema.tables").fetchall()}
    gold_schema = next((s for s in schemas if s.endswith("gold")), None)
    if not gold_schema:
        raise SystemExit(f"Schéma gold introuvable dans {db_path} (schémas: {schemas}). Lance `dbt build` d'abord.")

    for table in GOLD_TABLES:
        relative = f"{table}/snapshot_date={snapshot}/{table}.parquet"
        local = ROOT / "data/gold" / relative
        local.parent.mkdir(parents=True, exist_ok=True)
        con.execute(f"copy {gold_schema}.{table} to '{local}' (format parquet, compression zstd)")
        rows = con.execute(f"select count(*) from {gold_schema}.{table}").fetchone()[0]
        uploaded = upload_to_adls(local, "gold", relative)
        print(f"{table}: {rows} lignes -> {'ADLS' if uploaded else 'local'} {relative}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--duckdb", default=os.getenv("DUCKDB_PATH", str(ROOT / "data/warehouse.duckdb")))
    main(parser.parse_args().duckdb)
