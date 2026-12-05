"""Test du pipeline logistique sans MinIO ni Delta : contrôles, doublons, remplissage, historique, expéditions.

Lancement : make test-spark (dans spark-master), ou python3 data-pipeline/tests/test_logistics_pipeline.py avec pyspark.
"""
import json, os, sys
os.environ.setdefault("MINIO_ACCESS_KEY", "test")
os.environ.setdefault("MINIO_SECRET_KEY", "test")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "batch"))

from datetime import datetime, timezone
from pyspark.sql import SparkSession
import logistics_pipeline as lp

spark = (SparkSession.builder.master("local[1]").config("spark.sql.session.timeZone", "UTC")
         .config("spark.ui.enabled", "false").getOrCreate())
spark.sparkContext.setLogLevel("ERROR")

off = iter(range(1000))
def stock(eid, wh, pid, qty, at, etype="stock_changed", reason="reserve"):
    return (lp.STOCK_TOPIC, 0, next(off), json.dumps({"event_id": eid, "event_type": etype, "occurred_at": at,
            "warehouse_id": wh, "product_id": pid, "delta": 0, "quantity": qty, "reason": reason, "order_id": None}))
def ship(eid, wh, sid, status, at):
    return (lp.SHIPMENT_TOPIC, 0, next(off), json.dumps({"event_id": eid, "event_type": "shipment_status_changed",
            "occurred_at": at, "warehouse_id": wh, "shipment_id": sid, "order_id": 100 + sid, "status": status,
            "previous_status": None}))

rows = [
    stock("e1", 1, 1, 40, "2026-12-01T09:10:00.123456+00:00", reason="initial"),   # 10 h à Paris
    stock("e2", 1, 2, 30, "2026-12-01T09:20:00+00:00", reason="initial"),
    stock("e3", 1, 1, 39, "2026-12-01T11:05:00+00:00"),                             # 12 h à Paris
    stock("e3", 1, 1, 39, "2026-12-01T11:05:00+00:00"),                             # doublon (au moins une fois)
    stock("e4", 2, 1, 46, "2026-12-01T09:00:00+00:00", reason="initial"),
    (lp.STOCK_TOPIC, 0, next(off), json.dumps({"event_id": "w1", "event_type": "warehouse_snapshot",
        "occurred_at": "2026-12-01T09:00:00+00:00", "warehouse_id": 1})),           # pour le temps réel : ignoré
    stock("bad1", 1, 3, -1, "2026-12-01T09:30:00+00:00"),                           # quantité négative
    stock("bad2", 9, 3, 5, "2026-12-01T09:30:00+00:00"),                            # entrepôt inconnu
    ship("s1", 1, 5, "preparing", "2026-12-01T09:00:00+00:00"),
    ship("s2", 1, 5, "shipped", "2026-12-01T10:00:00+00:00"),
    ship("s3", 1, 6, "preparing", "2026-12-01T10:30:00+00:00"),
    ship("s4", 2, 7, "delivered", "2026-12-01T10:30:00+00:00"),
    ship("s5", 2, 8, "lost", "2026-12-01T10:30:00+00:00"),                          # statut inconnu
]
raw = spark.createDataFrame(rows, "topic string, partition int, offset long, payload string")
warehouses = spark.createDataFrame([(1, "Lyon", 100), (2, "Lille", 50)], "warehouse_id int, name string, capacity_units int")

# staging
stock_ev = lp.with_known_warehouse(lp.parse_events(raw, lp.STOCK_TOPIC, lp.STOCK_SCHEMA, "stock_changed"), warehouses)
valid, rejected = lp.check(stock_ev, lp.stock_rules())
reasons = sorted(r._reject_reason for r in rejected.collect())
assert reasons == ["entrepôt inconnu", "quantité manquante ou négative"], reasons
stock_clean = lp.deduplicate(valid).drop("_known_warehouse")
assert stock_clean.count() == 4, stock_clean.count()                     # e1, e2, e3 (une fois), e4
assert stock_clean.filter("occurred_at IS NULL").count() == 0            # microsecondes et décalage lus
ship_ev = lp.with_known_warehouse(lp.parse_events(raw, lp.SHIPMENT_TOPIC, lp.SHIPMENT_SCHEMA, "shipment_status_changed"), warehouses)
ship_valid, ship_rejected = lp.check(ship_ev, lp.shipment_rules())
assert [r._reject_reason for r in ship_rejected.collect()] == ["statut inconnu"]
ship_clean = lp.deduplicate(ship_valid).drop("_known_warehouse")

# curated
moves = lp.stock_movements(stock_clean)
assert {(r.event_id, r.units_change) for r in moves.collect()} == {("e1", 40), ("e2", 30), ("e3", -1), ("e4", 46)}
shipments = lp.current_shipments(ship_clean)

# consumption
fill = {r.warehouse_id: r for r in lp.warehouse_fill(moves, warehouses).collect()}
assert (fill[1].used_units, fill[1].fill_rate, fill[1].status, fill[1].warehouse_name) == (69, 0.69, "normal", "Lyon"), fill[1]
assert (fill[2].used_units, fill[2].fill_rate, fill[2].status) == (46, 0.92, "near_full"), fill[2]

now = datetime(2026, 12, 1, 13, 30, tzinfo=timezone.utc)                  # 14 h 30 à Paris
hourly = {(r.warehouse_id, r.hour): r.used_units for r in lp.warehouse_fill_hourly(moves, warehouses, now).collect()}
assert [hourly[(1, h)] for h in range(10, 15)] == [70, 70, 69, 69, 69], hourly
assert [hourly[(2, h)] for h in range(10, 15)] == [46] * 5, hourly
assert (1, 9) not in hourly                                               # rien avant le premier mouvement

by_status = {(r.warehouse_id, r.status): r.shipments for r in lp.shipments_by_status(shipments).collect()}
assert by_status == {(1, "shipped"): 1, (1, "preparing"): 1, (2, "delivered"): 1}, by_status

latest = lp.latest_warehouses(spark.createDataFrame(
    [(1, "Lyon", 100, "2026-12-01", "A"), (1, "Lyon", 120, "2026-12-02", "B"), (2, "Lille", 50, "2026-12-02", "B")],
    "warehouse_id long, name string, capacity_units long, _snapshot_date string, _run_id string"))
assert sorted((r.warehouse_id, r.capacity_units) for r in latest.collect()) == [(1, 120), (2, 50)]
print("OK : pipeline logistique (contrôles, doublons, remplissage, historique, expéditions)")
spark.stop()
