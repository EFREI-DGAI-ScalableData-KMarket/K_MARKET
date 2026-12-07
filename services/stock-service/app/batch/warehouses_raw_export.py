"""Export des entrepôts (inventory.warehouses) vers la zone raw du data lake.

Le pipeline logistique (data-pipeline/batch/logistics_pipeline.py) a besoin du nom et de la capacité de
chaque entrepôt pour calculer le taux de remplissage. Les événements Kafka ne portent pas le nom : on
exporte donc la table, comme le service Catalogue exporte ses produits.

Chemins (même forme que les autres exports) :
  raw/inventory/warehouses/snapshot_date=AAAA-MM-JJ/run_<run_id>.jsonl
  raw/inventory/_manifests/snapshot_date=AAAA-MM-JJ/run_<run_id>.json

Lancement, si BATCH_EXPORT_ENABLED=true : au démarrage du service (le lake a tout de suite les capacités),
puis chaque nuit à WAREHOUSES_EXPORT_HOUR_UTC h (2 par défaut), comme les exports des commandes et du catalogue :
un entrepôt change rarement de nom ou de capacité. À la main : make lake-export-warehouses.
"""
import io
import json
import logging
import os
import threading
from datetime import datetime, timedelta, timezone

import psycopg
from minio import Minio
from prometheus_client import Gauge
from psycopg.rows import dict_row

from app.core.config import settings

log = logging.getLogger("warehouses-raw-export")

BUCKET = os.getenv("MINIO_BUCKET", "kmarket-lake")
# Même métrique que les autres services (page « Données », alerte TaskLate) : heure de la dernière réussite.
TASK_LAST_SUCCESS = Gauge("kmarket_task_last_success_timestamp_seconds",
                          "Heure (epoch, s) de la dernière réussite d'une tâche planifiée", ["task"])
EXPORT_HOUR_UTC = int(os.getenv("WAREHOUSES_EXPORT_HOUR_UTC", "2"))
RETRY_SECONDS = 600                     # export raté (MinIO pas lancé) : nouvel essai 10 min plus tard


def seconds_until_next_run(now: datetime, hour: int = EXPORT_HOUR_UTC) -> float:
    """Secondes jusqu'au prochain hour:00 UTC (demain si l'heure est passée ou atteinte)."""
    nxt = now.replace(hour=hour, minute=0, second=0, microsecond=0)
    if nxt <= now:
        nxt += timedelta(days=1)
    return (nxt - now).total_seconds()


def _minio() -> Minio:
    endpoint = os.getenv("MINIO_ENDPOINT", "http://minio:9000")
    return Minio(endpoint.split("://", 1)[-1], access_key=os.environ["MINIO_ACCESS_KEY"],
                 secret_key=os.environ["MINIO_SECRET_KEY"], secure=endpoint.startswith("https://"))


def _put(client: Minio, name: str, data: bytes, content_type: str) -> None:
    client.put_object(BUCKET, name, io.BytesIO(data), len(data), content_type=content_type)


def export_warehouses() -> int:
    """Écrit un instantané de inventory.warehouses dans raw ; renvoie le nombre d'entrepôts."""
    started = datetime.now(timezone.utc)
    snapshot_date = started.strftime("%Y-%m-%d")
    run_id = started.strftime("%Y%m%dT%H%M%S%f")[:-3] + "Z"
    dsn = (f"host={settings.postgres_host} port={settings.postgres_port} dbname={settings.postgres_db} "
           f"user={settings.postgres_user} password={settings.postgres_password}")
    with psycopg.connect(dsn, row_factory=dict_row) as conn:
        rows = conn.execute("SELECT id AS warehouse_id, name, capacity_units "
                            "FROM inventory.warehouses ORDER BY id").fetchall()
    body = "".join(json.dumps({**r, "exported_at": started.isoformat()}) + "\n" for r in rows).encode()

    client = _minio()
    _put(client, f"raw/inventory/warehouses/snapshot_date={snapshot_date}/run_{run_id}.jsonl", body,
         "application/x-ndjson")
    manifest = {"run_id": run_id, "snapshot_date": snapshot_date, "source": "stock-service",
                "completed_at": datetime.now(timezone.utc).isoformat(), "datasets": {"warehouses": len(rows)},
                "status": "complete"}
    _put(client, f"raw/inventory/_manifests/snapshot_date={snapshot_date}/run_{run_id}.json",
         json.dumps(manifest).encode(), "application/json")
    TASK_LAST_SUCCESS.labels("warehouses_export").set_to_current_time()
    log.info("export des entrepôts : %d lignes, run_id=%s", len(rows), run_id)
    return len(rows)


def _loop(stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            export_warehouses()
            wait = seconds_until_next_run(datetime.now(timezone.utc))
        except Exception as e:          # MinIO pas lancé (make up sans le lake) : on réessaiera
            log.warning("export des entrepôts impossible : %s", e)
            wait = RETRY_SECONDS
        stop.wait(wait)


def start() -> threading.Event | None:
    """Démarre l'export périodique en tâche de fond si BATCH_EXPORT_ENABLED=true ; renvoie de quoi l'arrêter."""
    if os.getenv("BATCH_EXPORT_ENABLED", "false").lower() != "true":
        return None
    stop = threading.Event()
    threading.Thread(target=_loop, args=(stop,), name="warehouses-raw-export", daemon=True).start()
    log.info("export des entrepôts vers raw : au démarrage puis chaque nuit à %d h UTC", EXPORT_HOUR_UTC)
    return stop


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    export_warehouses()
