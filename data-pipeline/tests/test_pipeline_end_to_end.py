"""Test de bout en bout du pipeline du lake, sans MinIO ni Delta : Delta est remplacé par Parquet et
MinIO par un dossier temporaire. Enchaîne raw_to_staging, staging_to_curated, curated_to_consumption et
logistics_pipeline sur un petit jeu de données, puis vérifie les tables de consumption.
Il attrape les erreurs d'exécution (colonne absente, fonction inexistante…) avant le cluster.

Lancement : make test-spark (dans spark-master), ou python3 data-pipeline/tests/test_pipeline_end_to_end.py.
"""
import json, os, shutil, sys, tempfile
from datetime import datetime, timedelta, timezone
os.environ.update(MINIO_ACCESS_KEY="x", MINIO_SECRET_KEY="x", PSEUDONYMIZATION_SECRET="secret-test")
B = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "batch")
sys.path.insert(0, B)
ROOT = tempfile.mkdtemp(prefix="lake-e2e-")
from pyspark.sql import SparkSession, DataFrameWriter, DataFrameReader
spark = (SparkSession.builder.master("local[2]").config("spark.sql.session.timeZone", "UTC")
         .config("spark.ui.enabled", "false").getOrCreate())
spark.sparkContext.setLogLevel("ERROR")
# L'UDF de pseudonymisation vient du module raw_to_staging : les workers doivent pouvoir l'importer
# (sur le cluster, le job est lancé comme __main__ et l'UDF part avec lui).
for job in ("raw_to_staging", "staging_to_curated", "curated_to_consumption", "logistics_pipeline", "data_catalog"):
    spark.sparkContext.addPyFile(os.path.join(B, f"{job}.py"))
_wf, _rf = DataFrameWriter.format, DataFrameReader.format
DataFrameWriter.format = lambda self, f: _wf(self, "parquet" if f == "delta" else f)
DataFrameReader.format = lambda self, f: _rf(self, "parquet" if f == "delta" else f)
spark.stop = lambda: None

def put(rel, rows):
    os.makedirs(os.path.dirname(f"{ROOT}/{rel}"), exist_ok=True)
    with open(f"{ROOT}/{rel}", "w") as f:
        for r in rows: f.write(json.dumps(r) + "\n")

now = datetime.now(timezone.utc).replace(microsecond=0)
iso = lambda d: d.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "+00:00"   # format Jackson (StdDateFormat)
yest = now - timedelta(days=1)
D, RUN = now.strftime("%Y-%m-%d"), now.strftime("%Y%m%dT%H%M%S000Z")
customers = [{"id": i, "name": f"Client {i}", "email": f"c{i}@market.test", "created_at": iso(yest)} for i in (1, 2, 3)]
statuses = ["paid", "delivered", "cancelled", "payment_failed", "pending", "shipped"]
orders = [{"id": i + 1, "customer_id": 1 + i % 3, "status": s, "total_cents": 1000 * (i + 1),
           "created_at": iso(yest.replace(hour=10, minute=5 * i)), "updated_at": iso(yest.replace(hour=11))}
          for i, s in enumerate(statuses)]
orders.append({"id": 99, "customer_id": None, "status": "paid", "total_cents": 5, "created_at": iso(yest), "updated_at": iso(yest)})  # refusée
items = [{"id": 10 + o["id"], "order_id": o["id"], "order_created_at": o["created_at"], "product_id": 1,
          "product_name": "Livre", "quantity": 1, "unit_price_cents": o["total_cents"]} for o in orders]
products = [{"product_id": 1, "name": "Livre", "category": "Livres", "price_cents": 1000, "status": "active",
             "tags": ["a"], "description": "d", "attributes": {"isbn": "123"}, "indexed_at": iso(yest)}]
for name, rows in [("orders", orders), ("order_items", items), ("customers", customers)]:
    put(f"raw/orders/{name}/snapshot_date={D}/run_{RUN}.jsonl", rows)
put(f"raw/catalog/products/snapshot_date={D}/run_{RUN}.jsonl", products)
put(f"raw/inventory/warehouses/snapshot_date={D}/run_{RUN}.jsonl",
    [{"warehouse_id": 1, "name": "Lyon", "capacity_units": 100, "exported_at": iso(now)}])
ev = lambda t, o, p: {"topic": t, "partition": 0, "offset": o, "event_key": "1", "payload": json.dumps(p),
                      "kafka_timestamp": iso(now), "ingested_at": iso(now)}
put(f"raw/kafka/topic=inventory.stock-changed/event_date={D}/part-0.json", [
    ev("inventory.stock-changed", 0, {"event_id": "e1", "event_type": "stock_changed", "occurred_at": now.isoformat(),
       "warehouse_id": 1, "product_id": 1, "delta": 40, "quantity": 40, "reason": "initial"})])
put(f"raw/kafka/topic=inventory.shipment-status-changed/event_date={D}/part-0.json", [
    ev("inventory.shipment-status-changed", 0, {"event_id": "s1", "event_type": "shipment_status_changed",
       "occurred_at": now.isoformat(), "warehouse_id": 1, "shipment_id": 5, "order_id": 2, "status": "shipped"})])

import raw_to_staging, staging_to_curated, curated_to_consumption, logistics_pipeline
for m in (raw_to_staging, staging_to_curated, curated_to_consumption, logistics_pipeline):
    m.ROOT = ROOT; m.create_spark = lambda: spark
for m in (raw_to_staging, staging_to_curated, curated_to_consumption, logistics_pipeline):
    print(f"===== {m.__name__}"); m.main()

rd = lambda p: spark.read.parquet(f"{ROOT}/{p}")
rd_json = lambda p: spark.read.json(f"{ROOT}/{p}").collect()
assert "email" not in rd("staging/orders/customers").columns                      # email remplacé dès staging
assert "email_pseudonym" in rd("staging/orders/customers").columns
assert rd("curated/orders").count() == 6                                         # la commande sans client est refusée
h = rd("consumption/sales_hourly").collect()
assert len(h) == 1 and (h[0].hour, h[0].orders, h[0].orders_paid, h[0].revenue_cents, h[0].payments_failed) == (11, 6, 3, 9000, 1), h
w = rd("consumption/warehouse_fill").collect()
assert [(r.warehouse_name, r.used_units, r.fill_rate) for r in w] == [("Lyon", 40, 0.4)], w
# Rapports sans anomalie ni comptes (liste vide, valeurs None) : ils plantaient createDataFrame.
staging_to_curated.write_curation_report(spark, "vide", {"orders": 1}, [])
curated_to_consumption.write_consumption_report(spark, "vide", {"sales_daily": None})
assert rd_json("curated/_reports/run_id=vide")[0]["status"] == "success"
assert rd_json("consumption/_reports/run_id=vide")[0]["status"] == "success"
# Catalogue : ici Delta est absent, donc toutes les métadonnées sont vides (le cas qui faisait échouer l'inférence).
import data_catalog
data_catalog.ROOT, data_catalog.CATALOG_PATH = ROOT, f"{ROOT}/metadata/data_catalog"
cat = data_catalog.build_catalog(spark).collect()
assert len(cat) == len(data_catalog.CATALOG_ENTRIES) and {r.zone for r in cat} == {"raw", "staging", "curated", "consumption"}
# Raw : dossiers JSON comptés par la liste des fichiers (les exports écrits plus haut sont là).
raw = {r.path: r for r in cat if r.zone == "raw"}
assert raw["raw/catalog/products"].file_count >= 1 and raw["raw/catalog/products"].last_updated_at is not None
assert raw["raw/catalog/products"].format == "json" and raw["raw/catalog/products"].delta_version is None
shutil.rmtree(ROOT, ignore_errors=True)
print("OK : raw -> staging -> curated -> consumption (ventes et logistique)")
