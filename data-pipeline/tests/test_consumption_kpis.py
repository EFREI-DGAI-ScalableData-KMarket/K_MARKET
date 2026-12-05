"""Test des KPI de consumption (sales_hourly, sales_daily) sans MinIO ni Delta : règles R1 à R4.

Lancement : make test-spark (dans spark-master), ou python3 data-pipeline/tests/test_consumption_kpis.py avec pyspark.
"""
import os, sys
os.environ.setdefault("MINIO_ACCESS_KEY", "test")
os.environ.setdefault("MINIO_SECRET_KEY", "test")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "batch"))

from datetime import datetime, timezone
from pyspark.sql import SparkSession
from pyspark.sql.types import StructType, StructField, LongType, StringType, TimestampType
import curated_to_consumption as c

spark = (SparkSession.builder.master("local[1]").config("spark.sql.session.timeZone", "UTC")  # comme create_spark
         .config("spark.ui.enabled", "false").getOrCreate())
spark.sparkContext.setLogLevel("ERROR")
schema = StructType([StructField("order_id", LongType()), StructField("customer_id", LongType()),
                     StructField("status", StringType()), StructField("total_cents", LongType()),
                     StructField("created_at", TimestampType())])
U = lambda s: datetime.fromisoformat(s).replace(tzinfo=timezone.utc)  # instants en UTC
orders = spark.createDataFrame([
    (1, 10, "paid",           1000, U("2026-12-01 12:10:00")),  # 13 h à Paris
    (2, 11, "delivered",      2000, U("2026-12-01 12:40:00")),  # 13 h, payée (R3)
    (3, 10, "cancelled",      5000, U("2026-12-01 12:50:00")),  # 13 h, payée puis annulée : comptée en commandes seulement
    (4, 12, "payment_failed",  700, U("2026-12-01 12:55:00")),  # 13 h, échec de paiement
    (5, 13, "pending",         300, U("2026-12-01 23:30:00")),  # 00 h 30 le 02/12 à Paris (R1)
    (6, 13, "shipped",         400, U("2026-12-01 23:45:00")),  # 00 h le 02/12, payée
], schema)

h = {(str(r.day), r.hour): r for r in c.hourly_kpis(orders).collect()}
assert set(h) == {("2026-12-01", 13), ("2026-12-02", 0)}, h.keys()
r = h[("2026-12-01", 13)]
assert (r.orders, r.orders_paid, r.revenue_cents, r.payments_failed) == (4, 2, 3000, 1), r
r = h[("2026-12-02", 0)]
assert (r.orders, r.orders_paid, r.revenue_cents, r.payments_failed) == (2, 1, 400, 0), r
assert [f.name for f in c.hourly_kpis(orders).schema] == ["day", "hour", "orders", "orders_paid", "revenue_cents", "payments_failed", "computed_at"]

d = {str(r.day): r for r in c.daily_kpis(orders).collect()}
assert (d["2026-12-01"].orders_paid, d["2026-12-01"].revenue_cents, d["2026-12-01"].unique_customers,
        d["2026-12-01"].average_order_value_cents) == (2, 3000, 2, 1500), d["2026-12-01"]
assert d["2026-12-02"].average_order_value_cents == 400
print("OK : sales_hourly et sales_daily suivent R1 à R4")
spark.stop()
