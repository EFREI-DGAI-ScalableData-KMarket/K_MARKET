"""
Logistics pipeline: Raw -> Staging -> Curated -> Consumption (Delta), for the Logistique tab.

Sources (raw zone):
- raw/kafka/                      inventory.stock-changed and inventory.shipment-status-changed,
                                  copied by spark/streaming/raw_ingest.py (one JSON line per Kafka message)
- raw/inventory/warehouses/       warehouse names and capacities, exported by stock-service

Zones written (Delta, recomputed in full on each run: a re-run never duplicates, each run is a new version):
- staging/inventory/stock_events, shipment_events, warehouses   parsed, checked, deduplicated by event_id
- staging/quarantine/<dataset>/run_id=<run>                     rejected rows, with the rule they broke
- staging/_quality_reports/run_id=<run>_logistics               rows read / kept / rejected / duplicates
- curated/inventory/warehouses, stock_movements, shipments      business tables
- consumption/warehouse_fill, warehouse_fill_hourly, shipments_by_status
                                                                read by dashboard-service (GET /v1/dashboard/logistics)

Column contract of the consumption tables: docs/lake-logistics-tables.md.
Times: hours and days are Europe/Paris (rule R1 of docs/kpi-definitions.md); the Spark session runs in UTC.
"""

import logging
import os
from datetime import datetime, timezone

from pyspark.sql import DataFrame, SparkSession, Window, functions as F
from pyspark.sql.types import IntegerType, LongType, StringType, StructField, StructType

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("logistics-pipeline")

BUCKET = os.getenv("MINIO_BUCKET", "kmarket-lake")
ROOT = f"s3a://{BUCKET}"
BUSINESS_TZ = "Europe/Paris"
NEAR_FULL = 0.90                     # Logistique: "saturation proche" above 90 %
HISTORY_DAYS = 31                    # warehouse_fill_hourly keeps the last 31 days

STOCK_TOPIC = "inventory.stock-changed"
SHIPMENT_TOPIC = "inventory.shipment-status-changed"
SHIPMENT_STATUSES = ["preparing", "shipped", "delivered"]

# Payloads as published by stock-service (contracts/kafka-events-inventory.md). occurred_at is read as a
# string and cast afterwards: the cast accepts ISO-8601 with microseconds and an offset ("…123456+00:00").
STOCK_SCHEMA = StructType([
    StructField("event_id", StringType()), StructField("event_type", StringType()),
    StructField("occurred_at", StringType()), StructField("warehouse_id", IntegerType()),
    StructField("product_id", IntegerType()), StructField("delta", IntegerType()),
    StructField("quantity", IntegerType()), StructField("reason", StringType()),
])
SHIPMENT_SCHEMA = StructType([
    StructField("event_id", StringType()), StructField("event_type", StringType()),
    StructField("occurred_at", StringType()), StructField("warehouse_id", IntegerType()),
    StructField("shipment_id", LongType()), StructField("order_id", LongType()),
    StructField("status", StringType()), StructField("previous_status", StringType()),
])


# --------------------------------------------------------------------------- staging (pure functions)

def parse_events(raw: DataFrame, topic: str, schema: StructType, event_type: str) -> DataFrame:
    """Events of one topic and one type, parsed from the raw payload. Other event types of the topic
    (warehouse_snapshot on the stock topic) belong to the real-time job and are left out, not rejected."""
    parsed = (raw.filter(F.col("topic") == topic)
              .select(F.from_json("payload", schema).alias("e"), "partition", "offset")
              .select("e.*", F.col("partition").alias("_partition"), F.col("offset").alias("_offset")))
    return (parsed.filter(F.col("event_type") == event_type)
            .withColumn("occurred_at", F.col("occurred_at").cast("timestamp")))


def check(df: DataFrame, rules: list) -> tuple:
    """Splits rows into (valid, rejected). rules: [(reason, condition that makes a row INVALID)].
    A rejected row carries the first rule it breaks in _reject_reason."""
    reason = F.lit(None).cast("string")
    for name, bad in reversed(rules):
        reason = F.when(bad, F.lit(name)).otherwise(reason)
    tagged = df.withColumn("_reject_reason", reason)
    return (tagged.filter(F.col("_reject_reason").isNull()).drop("_reject_reason"),
            tagged.filter(F.col("_reject_reason").isNotNull()))


def deduplicate(df: DataFrame) -> DataFrame:
    """One row per event_id (Kafka delivers at least once): keeps the first copy read from Kafka."""
    first = Window.partitionBy("event_id").orderBy("_partition", "_offset")
    return df.withColumn("_n", F.row_number().over(first)).filter("_n = 1").drop("_n")


def stock_rules() -> list:
    return [
        ("event_id manquant", F.col("event_id").isNull()),
        ("date manquante ou illisible", F.col("occurred_at").isNull()),
        ("entrepôt manquant", F.col("warehouse_id").isNull()),
        ("produit manquant", F.col("product_id").isNull()),
        ("quantité manquante ou négative", F.col("quantity").isNull() | (F.col("quantity") < 0)),
        ("entrepôt inconnu", F.col("_known_warehouse").isNull()),
    ]


def shipment_rules() -> list:
    return [
        ("event_id manquant", F.col("event_id").isNull()),
        ("date manquante ou illisible", F.col("occurred_at").isNull()),
        ("entrepôt manquant", F.col("warehouse_id").isNull()),
        ("expédition manquante", F.col("shipment_id").isNull()),
        ("statut inconnu", ~F.coalesce(F.col("status").isin(SHIPMENT_STATUSES), F.lit(False))),
        ("entrepôt inconnu", F.col("_known_warehouse").isNull()),
    ]


def with_known_warehouse(df: DataFrame, warehouses: DataFrame) -> DataFrame:
    known = warehouses.select("warehouse_id", F.lit(True).alias("_known_warehouse"))
    return df.join(known, "warehouse_id", "left")


def latest_warehouses(raw: DataFrame) -> DataFrame:
    """Rows of the latest export only (a warehouse removed from the table disappears)."""
    last = raw.agg(F.max(F.struct("_snapshot_date", "_run_id")).alias("m")).collect()[0]["m"]
    if last is None:
        return raw.limit(0).select(F.lit(None).cast("int").alias("warehouse_id"), F.lit(None).cast("string").alias("name"),
                                   F.lit(None).cast("int").alias("capacity_units"))
    return (raw.filter((F.col("_snapshot_date") == last["_snapshot_date"]) & (F.col("_run_id") == last["_run_id"]))
            .select(F.col("warehouse_id").cast("int"), "name", F.col("capacity_units").cast("int")))


def warehouse_rules() -> list:
    return [
        ("entrepôt manquant", F.col("warehouse_id").isNull()),
        ("nom manquant", F.col("name").isNull()),
        ("capacité manquante ou nulle", F.col("capacity_units").isNull() | (F.col("capacity_units") <= 0)),
    ]


# --------------------------------------------------------------------------- curated (pure functions)

def stock_movements(stock_events: DataFrame) -> DataFrame:
    """One row per stock change, with the units it adds to or removes from the warehouse.
    quantity is the product's quantity AFTER the change, so units_change = quantity - previous quantity
    of the same product in the same warehouse (the first known quantity counts in full)."""
    prev = Window.partitionBy("warehouse_id", "product_id").orderBy("occurred_at", "_partition", "_offset")
    return (stock_events
            .withColumn("units_change", F.col("quantity") - F.coalesce(F.lag("quantity").over(prev), F.lit(0)))
            .select("event_id", "occurred_at", "warehouse_id", "product_id", "quantity", "units_change",
                    "reason", "_partition", "_offset"))


def status_rank():
    """preparing < shipped < delivered (a Column, built once a Spark session exists)."""
    return F.when(F.col("status") == "preparing", 1).when(F.col("status") == "shipped", 2).otherwise(3)


def current_shipments(shipment_events: DataFrame) -> DataFrame:
    """One row per shipment: its latest status (latest occurred_at; on a tie, the furthest step)."""
    latest = Window.partitionBy("shipment_id").orderBy(F.col("occurred_at").desc(), status_rank().desc())
    return (shipment_events.withColumn("_n", F.row_number().over(latest)).filter("_n = 1")
            .select("shipment_id", "order_id", "warehouse_id", "status", F.col("occurred_at").alias("status_at")))


# --------------------------------------------------------------------------- consumption (pure functions)

def warehouse_fill(movements: DataFrame, warehouses: DataFrame) -> DataFrame:
    """Current fill of each warehouse: sum over products of their latest quantity, divided by capacity."""
    last = Window.partitionBy("warehouse_id", "product_id").orderBy(
        F.col("occurred_at").desc(), F.col("_partition").desc(), F.col("_offset").desc())
    used = (movements.withColumn("_n", F.row_number().over(last)).filter("_n = 1")
            .groupBy("warehouse_id")
            .agg(F.sum("quantity").cast("long").alias("used_units"), F.max("occurred_at").alias("measured_at")))
    return (warehouses.join(used, "warehouse_id", "left")
            .select("warehouse_id", F.col("name").alias("warehouse_name"),
                    F.coalesce("used_units", F.lit(0)).cast("long").alias("used_units"),
                    "capacity_units", "measured_at")
            .withColumn("fill_rate", F.round(F.col("used_units") / F.col("capacity_units"), 4))
            .withColumn("status", F.when(F.col("fill_rate") > NEAR_FULL, "near_full").otherwise("normal"))
            .withColumn("computed_at", F.current_timestamp())
            .select("warehouse_id", "warehouse_name", "used_units", "capacity_units", "fill_rate", "status",
                    "measured_at", "computed_at"))


def warehouse_fill_hourly(movements: DataFrame, warehouses: DataFrame, now: datetime) -> DataFrame:
    """Fill of each warehouse at the end of every Paris hour, from its first movement to now.
    An hour without movement keeps the previous hour's value (forward fill). Last HISTORY_DAYS days only."""
    order = Window.partitionBy("warehouse_id").orderBy("occurred_at", "_partition", "_offset") \
                  .rowsBetween(Window.unboundedPreceding, Window.currentRow)
    local_hour = F.date_trunc("hour", F.from_utc_timestamp(F.col("occurred_at"), BUSINESS_TZ))
    running = (movements.withColumn("_used", F.sum("units_change").over(order))
               .withColumn("local_hour", local_hour))
    # Value at the end of each hour that has movements = running total after its last movement.
    sparse = running.groupBy("warehouse_id", "local_hour").agg(
        F.max_by("_used", F.struct("occurred_at", "_partition", "_offset")).alias("_used"))

    now_hour = F.date_trunc("hour", F.from_utc_timestamp(F.lit(now).cast("timestamp"), BUSINESS_TZ))
    grid = (sparse.groupBy("warehouse_id").agg(F.min("local_hour").alias("_start"))
            .select("warehouse_id", F.explode(F.sequence("_start", now_hour, F.expr("interval 1 hour")))
                    .alias("local_hour")))
    filled = Window.partitionBy("warehouse_id").orderBy("local_hour") \
                   .rowsBetween(Window.unboundedPreceding, Window.currentRow)
    hourly = (grid.join(sparse, ["warehouse_id", "local_hour"], "left")
              .withColumn("used_units", F.last("_used", ignorenulls=True).over(filled).cast("long"))
              .filter(F.col("local_hour") >= now_hour - F.expr(f"interval {HISTORY_DAYS} days")))
    return (hourly.join(warehouses.select("warehouse_id", "capacity_units"), "warehouse_id")
            .select(F.to_date("local_hour").alias("day"), F.hour("local_hour").alias("hour"), "warehouse_id",
                    F.round(F.col("used_units") / F.col("capacity_units"), 4).alias("fill_rate"),
                    "used_units", "capacity_units", F.current_timestamp().alias("computed_at")))


def shipments_by_status(shipments: DataFrame) -> DataFrame:
    """Number of shipments per warehouse and current status (a status with no shipment has no row)."""
    return (shipments.groupBy("warehouse_id", "status").agg(F.count(F.lit(1)).cast("long").alias("shipments"))
            .withColumn("computed_at", F.current_timestamp()))


# --------------------------------------------------------------------------- I/O

def create_spark():
    """Same settings as the other lake jobs (Delta, s3a on MinIO, session in UTC)."""
    from delta import configure_spark_with_delta_pip
    builder = (
        SparkSession.builder.appName("KMarket-Logistics-Pipeline")
        .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
        .config("spark.sql.catalog.spark_catalog", "org.apache.spark.sql.delta.catalog.DeltaCatalog")
        .config("spark.hadoop.fs.s3a.endpoint", os.getenv("MINIO_ENDPOINT", "http://minio:9000"))
        .config("spark.hadoop.fs.s3a.access.key", os.environ["MINIO_ACCESS_KEY"])
        .config("spark.hadoop.fs.s3a.secret.key", os.environ["MINIO_SECRET_KEY"])
        .config("spark.hadoop.fs.s3a.path.style.access", "true")
        .config("spark.hadoop.fs.s3a.connection.ssl.enabled", "false")
        .config("spark.hadoop.fs.s3a.aws.credentials.provider",
                "org.apache.hadoop.fs.s3a.SimpleAWSCredentialsProvider")
        .config("spark.hadoop.fs.s3a.impl", "org.apache.hadoop.fs.s3a.S3AFileSystem")
        .config("spark.sql.session.timeZone", "UTC")
    )
    return configure_spark_with_delta_pip(builder).getOrCreate()


def write_delta(df: DataFrame, path: str) -> int:
    df.write.format("delta").mode("overwrite").option("overwriteSchema", "true").save(f"{ROOT}/{path}")
    return df.sparkSession.read.format("delta").load(f"{ROOT}/{path}").count()


def read_delta(spark, path: str) -> DataFrame:
    return spark.read.format("delta").load(f"{ROOT}/{path}")


def read_raw_kafka(spark):
    """The whole raw/kafka folder, so that _spark_metadata decides which files count (never a glob)."""
    try:
        return spark.read.json(f"{ROOT}/raw/kafka")
    except Exception as e:                                   # nothing ingested yet
        log.warning("raw/kafka unreadable or empty (is make raw-ingest running?): %s", e)
        return None


def read_raw_warehouses(spark):
    path = f"{ROOT}/raw/inventory/warehouses"
    try:
        df = spark.read.option("basePath", path).json(f"{path}/snapshot_date=*/run_*.jsonl")
    except Exception as e:
        log.warning("raw/inventory/warehouses unreadable or empty (stock-service export): %s", e)
        return None
    return (df.withColumn("_run_id", F.regexp_extract(F.input_file_name(), r"/run_([^/]+)\.jsonl$", 1))
              .withColumn("_snapshot_date",
                          F.regexp_extract(F.input_file_name(), r"/snapshot_date=(\d{4}-\d{2}-\d{2})/", 1)))


def stage(spark, df, rules, dataset, run_id, report, dedupe=True):
    """Checks, deduplicates, writes staging/inventory/<dataset> and its quarantine; fills the report."""
    rows_read = df.count()
    valid, rejected = check(df, rules)
    rows_valid = valid.count()
    clean = deduplicate(valid) if dedupe else valid
    clean = clean.drop("_known_warehouse")
    kept = write_delta(clean, f"staging/inventory/{dataset}")
    rows_rejected = rows_read - rows_valid
    if rows_rejected:
        (rejected.drop("_known_warehouse").withColumn("_dataset", F.lit(dataset))
         .withColumn("_processing_time", F.current_timestamp())
         .write.mode("overwrite").parquet(f"{ROOT}/staging/quarantine/{dataset}/run_id={run_id}"))
    by_reason = {r["_reject_reason"]: r["count"] for r in rejected.groupBy("_reject_reason").count().collect()}
    report.append({"dataset": dataset, "run_id": run_id, "rows_read": rows_read, "rows_valid": kept,
                   "rows_rejected": rows_rejected, "rows_deduplicated": rows_valid - kept,
                   "rejected_by_reason": str(by_reason),
                   "processing_time": datetime.now(timezone.utc).isoformat(),
                   "status": "success" if rows_rejected == 0 else "partial"})
    log.info("staging/inventory/%s: read=%d kept=%d rejected=%d duplicates=%d %s",
             dataset, rows_read, kept, rows_rejected, rows_valid - kept, by_reason or "")


def main():
    spark = create_spark()
    spark.sparkContext.setLogLevel("WARN")
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")[:-4] + "Z"
    log.info("Starting logistics pipeline: run_id=%s", run_id)
    try:
        raw_wh, raw_kafka = read_raw_warehouses(spark), read_raw_kafka(spark)
        if raw_wh is None or raw_kafka is None:
            log.warning("Logistics pipeline skipped: raw data missing")
            return
        report = []

        # RAW -> STAGING
        stage(spark, latest_warehouses(raw_wh), warehouse_rules(), "warehouses", run_id, report, dedupe=False)
        warehouses = read_delta(spark, "staging/inventory/warehouses")
        stock = with_known_warehouse(parse_events(raw_kafka, STOCK_TOPIC, STOCK_SCHEMA, "stock_changed"), warehouses)
        stage(spark, stock, stock_rules(), "stock_events", run_id, report)
        ships = with_known_warehouse(
            parse_events(raw_kafka, SHIPMENT_TOPIC, SHIPMENT_SCHEMA, "shipment_status_changed"), warehouses)
        stage(spark, ships, shipment_rules(), "shipment_events", run_id, report)
        (spark.createDataFrame(report).write.mode("overwrite")
         .json(f"{ROOT}/staging/_quality_reports/run_id={run_id}_logistics"))

        # STAGING -> CURATED
        write_delta(read_delta(spark, "staging/inventory/warehouses"), "curated/inventory/warehouses")
        write_delta(stock_movements(read_delta(spark, "staging/inventory/stock_events")),
                    "curated/inventory/stock_movements")
        write_delta(current_shipments(read_delta(spark, "staging/inventory/shipment_events")),
                    "curated/inventory/shipments")

        # CURATED -> CONSUMPTION
        wh = read_delta(spark, "curated/inventory/warehouses")
        moves = read_delta(spark, "curated/inventory/stock_movements")
        counts = {
            "warehouse_fill": write_delta(warehouse_fill(moves, wh), "consumption/warehouse_fill"),
            "warehouse_fill_hourly": write_delta(warehouse_fill_hourly(moves, wh, datetime.now(timezone.utc)),
                                                 "consumption/warehouse_fill_hourly"),
            "shipments_by_status": write_delta(shipments_by_status(read_delta(spark, "curated/inventory/shipments")),
                                               "consumption/shipments_by_status"),
        }
        log.info("Logistics pipeline completed: run_id=%s %s", run_id, counts)
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
