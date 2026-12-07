"""
Curated to Consumption Pipeline

Reads curated Delta tables and calculates historical KPIs for the Consumption zone.

Consumption tables:
- sales_daily: Daily sales KPIs
- sales_hourly: Hourly sales KPIs (for comparison with real-time)
- top_products: Top selling products
- sales_by_category: Revenue by product category

Business rules:
- sales_daily / sales_hourly: rules R1–R4 of docs/kpi-definitions.md, shared with the real-time job
  (Europe/Paris, hour of order creation, paid = paid|preparing|shipped|delivered, amount = total_cents)
- top_products / sales_by_category: historical unit_price_cents from order_items
- No double-counting across runs (idempotent: each table is fully recomputed, overwrite)
"""

import json
import os
import logging
from datetime import datetime, timezone

from pyspark.sql import SparkSession, functions as F
from pyspark.sql.types import StructType, StructField, StringType, LongType, IntegerType, TimestampType
from delta import configure_spark_with_delta_pip

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("curated-to-consumption")

BUCKET = os.getenv("MINIO_BUCKET", "kmarket-lake")
ENDPOINT = os.getenv("MINIO_ENDPOINT", "http://minio:9000")
ACCESS_KEY = os.environ["MINIO_ACCESS_KEY"]
SECRET_KEY = os.environ["MINIO_SECRET_KEY"]

ROOT = f"s3a://{BUCKET}"
BUSINESS_TZ = "Europe/Paris"


def create_spark():
    """Create Spark session with Delta Lake and S3A support."""
    builder = (
        SparkSession.builder
        .appName("KMarket-Curated-To-Consumption")
        .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
        .config(
            "spark.sql.catalog.spark_catalog",
            "org.apache.spark.sql.delta.catalog.DeltaCatalog"
        )
        .config("spark.hadoop.fs.s3a.endpoint", ENDPOINT)
        .config("spark.hadoop.fs.s3a.access.key", ACCESS_KEY)
        .config("spark.hadoop.fs.s3a.secret.key", SECRET_KEY)
        .config("spark.hadoop.fs.s3a.path.style.access", "true")
        .config("spark.hadoop.fs.s3a.connection.ssl.enabled", "false")
        .config(
            "spark.hadoop.fs.s3a.aws.credentials.provider",
            "org.apache.hadoop.fs.s3a.SimpleAWSCredentialsProvider"
        )
        .config("spark.hadoop.fs.s3a.impl", "org.apache.hadoop.fs.s3a.S3AFileSystem")
        .config("spark.databricks.delta.schema.autoMerge.enabled", "true")
        .config("spark.sql.session.timeZone", "UTC")
    )
    
    return configure_spark_with_delta_pip(builder).getOrCreate()


def read_curated(spark, table):
    """Read a curated Delta table."""
    path = f"{ROOT}/curated/{table}"
    try:
        return spark.read.format("delta").load(path)
    except Exception as e:
        log.warning("Could not read curated/%s: %s", table, e)
        return None


# Règles communes avec le temps réel (docs/kpi-definitions.md) : sans elles, l'écart avec la veille
# affiché par dashboard-service comparerait deux définitions différentes.
#   R1 fuseau Europe/Paris ; R2 heure de CRÉATION de la commande ; R3 statuts payés ci-dessous
#   (une commande payée puis annulée est « cancelled » : elle ne compte plus) ; R4 montant = total_cents.
PAID_STATUSES = ["paid", "preparing", "shipped", "delivered"]


def hourly_kpis(orders_df):
    """KPI par heure locale de Paris : une ligne par (day, hour) qui a au moins une commande.

    Colonnes du contrat consumption/sales_hourly (docs/kpi-definitions.md) : day, hour, orders,
    orders_paid, revenue_cents, payments_failed, computed_at. Pas de panier moyen par heure :
    dashboard-service le calcule à partir des sommes (une moyenne de moyennes serait fausse).
    La session Spark est en UTC (create_spark) : from_utc_timestamp donne donc l'heure de Paris.
    """
    paid = F.col("status").isin(PAID_STATUSES)
    return (
        orders_df
        .withColumn("_local", F.from_utc_timestamp(F.col("created_at"), BUSINESS_TZ))
        .groupBy(F.to_date("_local").alias("day"), F.hour("_local").alias("hour"))
        .agg(
            F.count(F.lit(1)).cast("long").alias("orders"),
            F.sum(F.when(paid, 1).otherwise(0)).cast("long").alias("orders_paid"),
            F.sum(F.when(paid, F.col("total_cents")).otherwise(0)).cast("long").alias("revenue_cents"),
            F.sum(F.when(F.col("status") == "payment_failed", 1).otherwise(0)).cast("long").alias("payments_failed"),
        )
        .withColumn("computed_at", F.current_timestamp())
    )


def daily_kpis(orders_df):
    """Mêmes règles, par jour de Paris, plus les clients distincts et le panier moyen du jour
    (calculé à partir des sommes du jour)."""
    paid = F.col("status").isin(PAID_STATUSES)
    return (
        orders_df
        .withColumn("_local", F.from_utc_timestamp(F.col("created_at"), BUSINESS_TZ))
        .groupBy(F.to_date("_local").alias("day"))
        .agg(
            F.count(F.lit(1)).cast("long").alias("orders"),
            F.sum(F.when(paid, 1).otherwise(0)).cast("long").alias("orders_paid"),
            F.sum(F.when(paid, F.col("total_cents")).otherwise(0)).cast("long").alias("revenue_cents"),
            F.sum(F.when(F.col("status") == "payment_failed", 1).otherwise(0)).cast("long").alias("payments_failed"),
            F.countDistinct(F.when(paid, F.col("customer_id"))).cast("long").alias("unique_customers"),
        )
        .withColumn(
            "average_order_value_cents",
            F.when(F.col("orders_paid") > 0, F.round(F.col("revenue_cents") / F.col("orders_paid")))
             .cast("long"),
        )
        .withColumn("computed_at", F.current_timestamp())
    )


def calculate_sales_daily(spark, orders_df, items_df):
    """consumption/sales_daily : KPI par jour (règles R1 à R4)."""
    if orders_df is None:
        log.warning("Missing data for sales_daily")
        return None
    daily = daily_kpis(orders_df)
    output_path = f"{ROOT}/consumption/sales_daily"
    daily.write.format("delta").mode("overwrite").option("overwriteSchema", "true").save(output_path)
    count = daily.count()
    log.info("sales_daily: %d days", count)
    return count


def calculate_sales_hourly(spark, orders_df, items_df):
    """consumption/sales_hourly : KPI par heure (règles R1 à R4), lu par dashboard-service pour la veille.

    Recalculé en entier à chaque passage (overwrite) : un rejeu ne crée pas de doublon, et chaque
    passage crée une version Delta (time travel).
    """
    if orders_df is None:
        log.warning("Missing data for sales_hourly")
        return None
    hourly = hourly_kpis(orders_df)
    output_path = f"{ROOT}/consumption/sales_hourly"
    hourly.write.format("delta").mode("overwrite").option("overwriteSchema", "true").save(output_path)
    count = hourly.count()
    log.info("sales_hourly: %d hour buckets", count)
    return count


def calculate_top_products(spark, items_df, products_df):
    """
    Calculate top selling products.
    
    Metrics: quantity sold, revenue, number of orders
    """
    if items_df is None:
        log.warning("Missing data for top_products")
        return None

    product_stats = (
        items_df
        .groupBy("product_id")
        .agg(
            F.sum("quantity").alias("total_quantity_sold"),
            F.sum(F.col("quantity") * F.col("unit_price_cents")).alias("total_revenue_cents"),
            F.countDistinct("order_id").alias("order_count"),
            F.first("product_name").alias("product_name")
        )
    )

    # Enrich with current product data if available
    if products_df is not None:
        product_stats = product_stats.join(
            products_df.select("product_id", "category", "status"),
            "product_id",
            "left"
        )
    else:
        product_stats = product_stats.withColumn("category", F.lit(None)).withColumn("status", F.lit(None))

    product_stats = product_stats.withColumn("updated_at", F.current_timestamp())

    output_path = f"{ROOT}/consumption/top_products"
    product_stats.write.format("delta").mode("overwrite").option("overwriteSchema", "true").save(output_path)
    
    count = product_stats.count()
    log.info("top_products: %d products", count)
    return count


def calculate_sales_by_category(spark, items_df, products_df):
    """
    Calculate sales by product category.
    
    Daily breakdown by category.
    """
    if items_df is None or products_df is None:
        log.warning("Missing data for sales_by_category")
        return None

    # Join items with product categories
    items_with_category = items_df.join(
        products_df.select("product_id", "category"),
        "product_id",
        "left"
    )

    category_stats = (
        items_with_category
        .withColumn(
            "business_date",
            F.to_date(F.from_utc_timestamp(F.col("order_created_at"), BUSINESS_TZ))
        )
        .groupBy("business_date", "category")
        .agg(
            F.sum("quantity").alias("quantity_sold"),
            F.sum(F.col("quantity") * F.col("unit_price_cents")).alias("revenue_cents"),
            F.countDistinct("order_id").alias("order_count")
        )
        .withColumn("updated_at", F.current_timestamp())
    )

    output_path = f"{ROOT}/consumption/sales_by_category"
    category_stats.write.format("delta").mode("overwrite").option("overwriteSchema", "true").save(output_path)
    
    count = category_stats.count()
    log.info("sales_by_category: %d records", count)
    return count


def write_consumption_report(spark, run_id, counts):
    """Write consumption processing report."""
    report_path = f"{ROOT}/consumption/_reports/run_id={run_id}"
    
    report = {
        "run_id": run_id,
        "processed_at": datetime.now(timezone.utc).isoformat(),
        "counts": counts,
        "status": "success"
    }
    
    # Lu depuis une chaîne JSON : createDataFrame ne sait pas typer une liste vide ou des valeurs toutes à None
    # (CANNOT_DETERMINE_TYPE), alors que le lecteur JSON les accepte.
    report_df = spark.read.json(spark.sparkContext.parallelize([json.dumps(report, default=str)]))
    report_df.coalesce(1).write.mode("overwrite").json(report_path)
    log.info("Consumption report written to %s", report_path)


def main():
    spark = create_spark()
    spark.sparkContext.setLogLevel("WARN")

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")[:-3] + "Z"
    log.info("Starting Curated to Consumption: run_id=%s", run_id)

    try:
        # Read curated data
        orders_df = read_curated(spark, "orders")
        items_df = read_curated(spark, "order_items")
        products_df = read_curated(spark, "products")

        counts = {}

        # Calculate KPIs
        counts["sales_daily"] = calculate_sales_daily(spark, orders_df, items_df)
        counts["sales_hourly"] = calculate_sales_hourly(spark, orders_df, items_df)
        counts["top_products"] = calculate_top_products(spark, items_df, products_df)
        counts["sales_by_category"] = calculate_sales_by_category(spark, items_df, products_df)

        # Write report
        write_consumption_report(spark, run_id, counts)

        log.info("Curated to Consumption completed successfully")

    finally:
        spark.stop()


if __name__ == "__main__":
    main()
