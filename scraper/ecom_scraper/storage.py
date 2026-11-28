"""Écriture dans le data lake.

Layout (style Hive, lisible par dbt/DuckDB/Spark/Synapse) :
    bronze/products/source=<site>/ingestion_date=YYYY-MM-DD/<run_id>.jsonl
    monitoring/runs/source=<site>/ingestion_date=YYYY-MM-DD/<run_id>.json

En local (pas de variable Azure) : écrit sous ./data/.
Avec AZURE_STORAGE_CONNECTION_STRING : écrit en local PUIS upload dans ADLS Gen2.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)

LOCAL_LAKE_ROOT = Path(os.getenv("LOCAL_LAKE_ROOT", Path(__file__).resolve().parents[2] / "data"))


def lake_path(layer: str, dataset: str, source: str, ingestion_date: str, filename: str) -> str:
    return f"{dataset}/source={source}/ingestion_date={ingestion_date}/{filename}"


def local_file(layer: str, relative: str) -> Path:
    path = LOCAL_LAKE_ROOT / layer / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def upload_to_adls(local: Path, container: str, relative: str) -> bool:
    """Upload un fichier vers ADLS Gen2. Retourne False si Azure n'est pas configuré."""
    conn = os.getenv("AZURE_STORAGE_CONNECTION_STRING")
    if not conn:
        logger.info("AZURE_STORAGE_CONNECTION_STRING absent : fichier conservé en local (%s)", local)
        return False

    from azure.storage.filedatalake import DataLakeServiceClient  # import tardif

    service = DataLakeServiceClient.from_connection_string(conn)
    fs = service.get_file_system_client(container)
    file_client = fs.get_file_client(relative)
    with open(local, "rb") as fh:
        file_client.upload_data(fh, overwrite=True)
    logger.info("Uploadé : abfss://%s/%s", container, relative)
    return True
