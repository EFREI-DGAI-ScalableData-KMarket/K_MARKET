import json
import logging
import os
import sys
import tempfile
from datetime import datetime, timezone

from minio import Minio
from pymongo import MongoClient

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s"
)
log = logging.getLogger("catalog-raw-export")

MONGO_URI = os.environ.get("MONGO_URI", "mongodb://root:change-me@localhost:27017/?authSource=admin")
MONGO_DB = os.environ.get("MONGO_DB", "kmarket")
MINIO_ENDPOINT = os.environ.get("MINIO_ENDPOINT", "localhost:9000")
MINIO_ACCESS_KEY = os.environ.get("MINIO_ACCESS_KEY", "")
MINIO_SECRET_KEY = os.environ.get("MINIO_SECRET_KEY", "")
MINIO_BUCKET = os.environ.get("MINIO_BUCKET", "kmarket-lake")
MINIO_SECURE = os.environ.get("MINIO_SECURE", "false").lower() == "true"


def get_mongo_client():
    return MongoClient(MONGO_URI)


def get_minio_client():
    return Minio(
        MINIO_ENDPOINT.replace("http://", "").replace("https://", ""),
        access_key=MINIO_ACCESS_KEY,
        secret_key=MINIO_SECRET_KEY,
        secure=MINIO_SECURE
    )


def export_products():
    started_at = datetime.now(timezone.utc)
    snapshot_date = started_at.strftime("%Y-%m-%d")
    run_id = started_at.strftime("%Y%m%dT%H%M%S%f")[:-3] + "Z"

    log.info("Début de l'export raw du catalogue : run_id=%s", run_id)

    mongo_client = get_mongo_client()
    db = mongo_client[MONGO_DB]
    catalog = db["catalog"]

    minio_client = get_minio_client()

    if not minio_client.bucket_exists(MINIO_BUCKET):
        log.error("Le bucket %s n'existe pas", MINIO_BUCKET)
        return 0

    with tempfile.NamedTemporaryFile(
        mode="w",
        suffix=".jsonl",
        delete=False,
        encoding="utf-8"
    ) as tmp_file:
        tmp_path = tmp_file.name
        count = 0

        for doc in catalog.find({}).sort("product_id", 1):
            record = {
                "product_id": doc.get("product_id"),
                "name": doc.get("name"),
                "category": doc.get("category"),
                "price_cents": doc.get("price_cents"),
                "status": doc.get("status"),
                "tags": doc.get("tags", []),
                "description": doc.get("description"),
                "attributes": doc.get("attributes", {}),
                "indexed_at": doc.get("indexed_at").isoformat() if doc.get("indexed_at") else None,
            }

            tmp_file.write(json.dumps(record, default=str) + "\n")
            count += 1

    log.info("%d produits extraits dans le fichier temporaire", count)

    object_name = f"raw/catalog/products/snapshot_date={snapshot_date}/run_{run_id}.jsonl"
    
    try:
        minio_client.fput_object(
            MINIO_BUCKET,
            object_name,
            tmp_path,
            content_type="application/x-ndjson"
        )
        log.info("Envoyé dans %s/%s", MINIO_BUCKET, object_name)

        manifest = {
            "run_id": run_id,
            "snapshot_date": snapshot_date,
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "datasets": {
                "products": count
            },
            "status": "complete"
        }
        manifest_json = json.dumps(manifest)
        manifest_path = f"raw/catalog/_manifests/snapshot_date={snapshot_date}/run_{run_id}.json"
        
        from io import BytesIO
        manifest_bytes = manifest_json.encode("utf-8")
        minio_client.put_object(
            MINIO_BUCKET,
            manifest_path,
            BytesIO(manifest_bytes),
            len(manifest_bytes),
            content_type="application/json"
        )
        log.info("Manifeste écrit : %s/%s", MINIO_BUCKET, manifest_path)

    finally:
        os.unlink(tmp_path)

    mongo_client.close()
    
    log.info(
        "Export raw du catalogue terminé : run_id=%s, produits=%d",
        run_id,
        count
    )
    
    return count


if __name__ == "__main__":
    try:
        count = export_products()
        log.info("Export réussi : %d produits", count)
        sys.exit(0)
    except Exception as e:
        log.exception("Échec de l'export : %s", e)
        sys.exit(1)
