"""
Curated to Consumption Pipeline

Reads curated Delta tables and calculates historical KPIs for the Consumption zone.

Consumption tables:
- sales_daily: Daily sales KPIs
- sales_hourly: Hourly sales KPIs (for comparison with real-time)
- top_products: Top selling products
- sales_by_category: Revenue by product category

Business rules:
- Only 'paid' orders count toward revenue
- Revenue uses historical unit_price_cents from order_items
- Timestamps use Europe/Paris business time
- No double-counting across runs (idempotent)
"""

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


def calculate_sales_daily(spark, orders_df, items_df):
    """
    Calculate daily sales KPIs.
    
    Only paid orders count toward revenue.
    Business date is based on paid_at or updated_at in Europe/Paris timezone.
    """
    if orders_df is None or items_df is None:
        log.warning("Missing data for sales_daily")
        return None

    # Filter paid orders only
    paid_orders = orders_df.filter(F.col("status") == "paid")
    
    # Calculate revenue from order_items
    order_revenue = (
        items_df
        .groupBy("order_id")
        .agg(
            F.sum(F.col("quantity") * F.col("unit_price_cents")).alias("order_revenue_cents")
        )
    )

    # Join orders with revenue
    orders_with_revenue = paid_orders.join(
        order_revenue,
        paid_orders.order_id == order_revenue.order_id,
        "left"
    ).select(
        paid_orders.order_id,
        paid_orders.customer_id,
        paid_orders.total_cents,
        F.coalesce(order_revenue.order_revenue_cents, paid_orders.total_cents).alias("revenue_cents"),
        # Use paid_at if available, otherwise updated_at
        F.coalesce(paid_orders.paid_at, paid_orders.updated_at).alias("payment_time")
    )

    # Calculate business date in Europe/Paris
    daily_kpis = (
        orders_with_revenue
        .withColumn(
            "business_date",
            F.to_date(F.from_utc_timestamp(F.col("payment_time"), BUSINESS_TZ))
        )
        .groupBy("business_date")
        .agg(
            F.count("order_id").alias("paid_orders"),
            F.sum("revenue_cents").alias("revenue_cents"),
            F.countDistinct("customer_id").alias("unique_customers")
        )
        .withColumn(
            "average_order_value_cents",
            F.round(F.col("revenue_cents") / F.col("paid_orders")).cast("long")
        )
        .withColumn("updated_at", F.current_timestamp())
    )

    output_path = f"{ROOT}/consumption/sales_daily"
    daily_kpis.write.format("delta").mode("overwrite").option("overwriteSchema", "true").save(output_path)
    
    count = daily_kpis.count()
    log.info("sales_daily: %d days", count)
    return count


def calculate_sales_hourly(spark, orders_df, items_df):
    """
    Calculate hourly sales KPIs.
    
    Used for comparison with real-time Kafka analytics.
    Hour is based on Europe/Paris business time.
    """
    if orders_df is None or items_df is None:
        log.warning("Missing data for sales_hourly")
        return None

    paid_orders = orders_df.filter(F.col("status") == "paid")
    
    order_revenue = (
        items_df
        .groupBy("order_id")
        .agg(
            F.sum(F.col("quantity") * F.col("unit_price_cents")).alias("order_revenue_cents")
        )
    )

    orders_with_revenue = paid_orders.join(
        order_revenue,
        paid_orders.order_id == order_revenue.order_id,
        "left"
    ).select(
        paid_orders.order_id,
        paid_orders.total_cents,
        F.coalesce(order_revenue.order_revenue_cents, paid_orders.total_cents).alias("revenue_cents"),
        F.coalesce(paid_orders.paid_at, paid_orders.updated_at).alias("payment_time")
    )

    hourly_kpis = (
        orders_with_revenue
        .withColumn(
            "business_datetime",
            F.from_utc_timestamp(F.col("payment_time"), BUSINESS_TZ)
        )
        .withColumn(
            "business_date",
            F.to_date(F.col("business_datetime"))
        )
        .withColumn(
            "hour",
            F.hour(F.col("business_datetime"))
        )
        .groupBy("business_date", "hour")
        .agg(
            F.count("order_id").alias("paid_orders"),
            F.sum("revenue_cents").alias("revenue_cents")
        )
        .withColumn(
            "average_order_value_cents",
            F.round(F.col("revenue_cents") / F.col("paid_orders")).cast("long")
        )
        .withColumn("updated_at", F.current_timestamp())
    )

    output_path = f"{ROOT}/consumption/sales_hourly"
    hourly_kpis.write.format("delta").mode("overwrite").option("overwriteSchema", "true").save(output_path)
    
    count = hourly_kpis.count()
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
    
    report_df = spark.createDataFrame([report])
    report_df.write.mode("overwrite").json(report_path)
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
