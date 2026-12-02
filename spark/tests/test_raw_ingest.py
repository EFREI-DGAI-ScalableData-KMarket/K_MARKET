"""Test de raw_ingest.py sans Kafka ni MinIO : une source fichiers imite les colonnes de la source Kafka.

Vérifie : rangement par topic et par jour de Paris, payload intact, relance sans doublon (checkpoint),
et qu'un fichier de lot interrompu est ignoré quand on lit le dossier (pas avec un motif).

Lancement : make test-spark (dans le conteneur spark-master), ou python3 spark/tests/test_raw_ingest.py avec pyspark.
"""
import json, os, shutil, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "streaming"))
from pyspark.sql import SparkSession
from pyspark.sql.functions import col
from pyspark.sql.types import StructType, StructField, StringType, IntegerType, LongType, TimestampType
import raw_ingest

B = tempfile.mkdtemp(prefix="raw-ingest-test-")
SRC, OUT, CK = f"{B}/src", f"{B}/raw/kafka", f"{B}/ck"
os.makedirs(SRC)
spark = (SparkSession.builder.master("local[2]").config("spark.sql.session.timeZone", "Europe/Paris")
         .config("spark.ui.enabled", "false").getOrCreate())
spark.sparkContext.setLogLevel("ERROR")
schema = StructType([StructField("key", StringType()), StructField("value", StringType()), StructField("topic", StringType()),
                     StructField("partition", IntegerType()), StructField("offset", LongType()), StructField("timestamp", TimestampType())])

def event(topic, off, ts, **payload):
    return {"key": str(payload["warehouse_id"]), "value": json.dumps(payload), "topic": topic, "partition": payload["warehouse_id"] % 4,
            "offset": off, "timestamp": ts}

def write_src(name, rows):
    with open(f"{SRC}/{name}.json", "w") as f:
        for r in rows: f.write(json.dumps(r) + "\n")

# 23:30 UTC on Dec 1 = 00:30 Paris on Dec 2 -> event_date 2026-12-02
write_src("a", [
    event("inventory.stock-changed", 0, "2026-12-01T10:00:00Z", event_id="e1", event_type="stock_changed", warehouse_id=1, product_id=7, quantity=40, reason="initial"),
    event("inventory.stock-changed", 1, "2026-12-01T23:30:00Z", event_id="e2", event_type="stock_changed", warehouse_id=1, product_id=7, quantity=39, reason="reserve"),
    event("inventory.shipment-status-changed", 0, "2026-12-01T12:00:00Z", event_id="s1", event_type="shipment_status_changed", warehouse_id=2, shipment_id=5, order_id=9, status="preparing"),
])

def run():
    src = spark.readStream.schema(schema).json(SRC).withColumn("key", col("key").cast("binary")).withColumn("value", col("value").cast("binary"))
    q = raw_ingest.start(raw_ingest.to_raw(src), OUT, CK, {"availableNow": True}); q.awaitTermination()

run()
df = spark.read.json(OUT)
rows = df.orderBy("topic", "offset").collect()
assert df.count() == 3, df.count()
assert set(df.columns) >= {"topic", "event_date", "payload", "event_key", "partition", "offset", "kafka_timestamp", "ingested_at"}, df.columns
dates = {(r.topic, r.offset): str(r.event_date) for r in rows}
assert dates[("inventory.stock-changed", 1)] == "2026-12-02", dates        # minuit à Paris
assert dates[("inventory.stock-changed", 0)] == "2026-12-01", dates
assert json.loads([r for r in rows if r.offset == 1 and r.topic.startswith("inventory.stock")][0].payload)["quantity"] == 39
dirs = sorted(d for d in os.listdir(OUT) if not d.startswith("_"))
print("dossiers :", dirs, "|", sorted(os.listdir(f"{OUT}/topic=inventory.stock-changed")))
assert os.path.isdir(f"{OUT}/_spark_metadata")

run()                                   # relance sans nouveau message : rien de plus
assert spark.read.json(OUT).count() == 3
write_src("b", [event("inventory.shipment-status-changed", 1, "2026-12-02T08:00:00Z", event_id="s2", event_type="shipment_status_changed", warehouse_id=2, shipment_id=5, order_id=9, status="shipped")])
run()                                   # un nouveau message : un de plus seulement
assert spark.read.json(OUT).count() == 4
# Un fichier abandonné (lot interrompu) n'est pas lu en passant par le dossier, mais l'est par un motif.
open(f"{OUT}/topic=inventory.stock-changed/event_date=2026-12-01/part-orphan.json", "w").write(
    json.dumps({"payload": "{}", "offset": 99, "partition": 0, "event_key": "1"}) + "\n")
assert spark.read.json(OUT).count() == 4
print("lecture du dossier : 4 lignes ; lecture par motif :", spark.read.json(f"{OUT}/topic=*/event_date=*/*.json").count())
print("OK")
shutil.rmtree(B, ignore_errors=True)
