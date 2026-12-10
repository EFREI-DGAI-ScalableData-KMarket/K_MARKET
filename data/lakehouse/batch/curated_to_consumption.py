import json
import os
import logging
from datetime import datetime, timezone

from pyspark.sql import SparkSession, functions as F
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
    path = f"{ROOT}/curated/{table}"
    try:
        return spark.read.format("delta").load(path)
    except Exception as e:
        log.warning("Impossible de lire curated/%s : %s", table, e)
        return None


# Mêmes règles que le temps réel : R1 heure de Paris, R2 heure de création, R3 statuts payés ci-dessous
# (payée puis annulée = cancelled, ne compte plus), R4 montant = total_cents.
PAID_STATUSES = ["paid", "preparing", "shipped", "delivered"]


# Pas de panier moyen par heure : dashboard-service le calcule à partir des sommes.
def hourly_kpis(orders_df):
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
    if orders_df is None:
        log.warning("Données manquantes pour sales_daily")
        return None
    daily = daily_kpis(orders_df)
    output_path = f"{ROOT}/consumption/sales_daily"
    daily.write.format("delta").mode("overwrite").option("overwriteSchema", "true").save(output_path)
    count = daily.count()
    log.info("sales_daily : %d jours", count)
    return count


# Overwrite : un rejeu ne crée pas de doublon, et chaque passage crée une version Delta.
def calculate_sales_hourly(spark, orders_df, items_df):
    if orders_df is None:
        log.warning("Données manquantes pour sales_hourly")
        return None
    hourly = hourly_kpis(orders_df)
    output_path = f"{ROOT}/consumption/sales_hourly"
    hourly.write.format("delta").mode("overwrite").option("overwriteSchema", "true").save(output_path)
    count = hourly.count()
    log.info("sales_hourly : %d heures", count)
    return count


def calculate_top_products(spark, items_df, products_df):
    if items_df is None:
        log.warning("Données manquantes pour top_products")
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
    log.info("top_products : %d produits", count)
    return count


def calculate_sales_by_category(spark, items_df, products_df):
    if items_df is None or products_df is None:
        log.warning("Données manquantes pour sales_by_category")
        return None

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
    log.info("sales_by_category : %d lignes", count)
    return count


def write_consumption_report(spark, run_id, counts):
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
    log.info("Rapport consumption écrit dans %s", report_path)


def main():
    spark = create_spark()
    spark.sparkContext.setLogLevel("WARN")

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")[:-3] + "Z"
    log.info("Début de curated → consumption : run_id=%s", run_id)

    try:
        orders_df = read_curated(spark, "orders")
        items_df = read_curated(spark, "order_items")
        products_df = read_curated(spark, "products")

        counts = {}

        counts["sales_daily"] = calculate_sales_daily(spark, orders_df, items_df)
        counts["sales_hourly"] = calculate_sales_hourly(spark, orders_df, items_df)
        counts["top_products"] = calculate_top_products(spark, items_df, products_df)
        counts["sales_by_category"] = calculate_sales_by_category(spark, items_df, products_df)

        write_consumption_report(spark, run_id, counts)

        log.info("Curated → consumption terminé")

    finally:
        spark.stop()


if __name__ == "__main__":
    main()
