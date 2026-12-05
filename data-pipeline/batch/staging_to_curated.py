"""
Staging to Curated Pipeline

Reads clean Delta tables from Staging, applies business transformations,
and writes business-oriented Delta tables to the Curated zone.

Curated tables:
- orders: One current record per order
- order_items: One record per order-item (historical price preserved)
- customers: Customer data with pseudonymized identifier
- products: Product catalog data

Business rules:
- Orders use the latest status
- Historical prices from order_items are preserved (not overwritten by catalog)
- Customer emails remain pseudonymized
- Consistency checks are applied
"""

import json
import os
import logging
from datetime import datetime, timezone

from pyspark.sql import SparkSession, Window, functions as F
from delta import configure_spark_with_delta_pip, DeltaTable

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("staging-to-curated")

BUCKET = os.getenv("MINIO_BUCKET", "kmarket-lake")
ENDPOINT = os.getenv("MINIO_ENDPOINT", "http://minio:9000")
ACCESS_KEY = os.environ["MINIO_ACCESS_KEY"]
SECRET_KEY = os.environ["MINIO_SECRET_KEY"]

ROOT = f"s3a://{BUCKET}"


def create_spark():
    """Create Spark session with Delta Lake and S3A support."""
    builder = (
        SparkSession.builder
        .appName("KMarket-Staging-To-Curated")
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
    )
    
    return configure_spark_with_delta_pip(builder).getOrCreate()


def read_staging_delta(spark, source, dataset):
    """Read a Delta table from staging."""
    path = f"{ROOT}/staging/{source}/{dataset}"
    try:
        return spark.read.format("delta").load(path)
    except Exception as e:
        log.warning("Could not read staging/%s/%s: %s", source, dataset, e)
        return None


def process_orders(spark, orders_df):
    """
    Create curated orders table.
    
    - One record per order_id
    - Current status
    - Timestamps for tracking
    """
    if orders_df is None:
        log.warning("No orders data to process")
        return None

    curated = orders_df.select(
        F.col("id").alias("order_id"),
        "customer_id",
        "status",
        "total_cents",
        F.col("created_at").cast("timestamp").alias("created_at"),
        F.col("updated_at").cast("timestamp").alias("updated_at"),
        # Payment timestamp: infer from status change to 'paid'
        F.when(F.col("status") == "paid", F.col("updated_at"))
         .otherwise(F.lit(None))
         .cast("timestamp")
         .alias("paid_at")
    ).withColumn(
        "_curated_at", F.current_timestamp()
    )

    # Deduplicate by order_id (keep latest by updated_at)
    window = F.row_number().over(
        Window.partitionBy("order_id").orderBy(F.col("updated_at").desc())
    )
    curated = curated.withColumn("_rn", window).filter(F.col("_rn") == 1).drop("_rn")

    output_path = f"{ROOT}/curated/orders"
    curated.write.format("delta").mode("overwrite").option("overwriteSchema", "true").save(output_path)
    
    count = curated.count()
    log.info("Curated orders: %d records", count)
    return count


def process_order_items(spark, items_df, orders_df):
    """
    Create curated order_items table.
    
    - One record per order_item_id
    - Preserves historical unit_price_cents (not current catalog price)
    - Includes product_name frozen at order time
    """
    if items_df is None:
        log.warning("No order_items data to process")
        return None

    curated = items_df.select(
        F.col("id").alias("order_item_id"),
        "order_id",
        "product_id",
        "product_name",
        "quantity",
        "unit_price_cents",
        # Calculate line total
        (F.col("quantity") * F.col("unit_price_cents")).alias("line_total_cents"),
        F.col("order_created_at").cast("timestamp").alias("order_created_at")
    ).withColumn(
        "_curated_at", F.current_timestamp()
    )

    # Deduplicate by order_item_id
    window = F.row_number().over(
        Window.partitionBy("order_item_id").orderBy(F.col("order_created_at").desc())
    )
    curated = curated.withColumn("_rn", window).filter(F.col("_rn") == 1).drop("_rn")

    output_path = f"{ROOT}/curated/order_items"
    curated.write.format("delta").mode("overwrite").option("overwriteSchema", "true").save(output_path)
    
    count = curated.count()
    log.info("Curated order_items: %d records", count)
    return count


def process_customers(spark, customers_df):
    """
    Create curated customers table.
    
    - Pseudonymized email
    - Relevant non-sensitive attributes
    """
    if customers_df is None:
        log.warning("No customers data to process")
        return None

    curated = customers_df.select(
        F.col("id").alias("customer_id"),
        "name",
        "email_pseudonym",
        F.col("created_at").cast("timestamp").alias("created_at")
    ).withColumn(
        "_curated_at", F.current_timestamp()
    )

    # Deduplicate by customer_id
    window = F.row_number().over(
        Window.partitionBy("customer_id").orderBy(F.col("created_at").desc())
    )
    curated = curated.withColumn("_rn", window).filter(F.col("_rn") == 1).drop("_rn")

    output_path = f"{ROOT}/curated/customers"
    curated.write.format("delta").mode("overwrite").option("overwriteSchema", "true").save(output_path)
    
    count = curated.count()
    log.info("Curated customers: %d records", count)
    return count


def process_products(spark, products_df):
    """
    Create curated products table.
    
    - Current product catalog
    - Used for enrichment but NOT to overwrite historical order prices
    """
    if products_df is None:
        log.warning("No products data to process")
        return None

    curated = products_df.select(
        "product_id",
        "name",
        "category",
        "price_cents",
        "status",
        F.col("tags").alias("tags"),
        "description",
        F.col("indexed_at").cast("timestamp").alias("indexed_at")
    ).withColumn(
        "_curated_at", F.current_timestamp()
    )

    # Deduplicate by product_id (keep latest by indexed_at)
    window = F.row_number().over(
        Window.partitionBy("product_id").orderBy(F.col("indexed_at").desc())
    )
    curated = curated.withColumn("_rn", window).filter(F.col("_rn") == 1).drop("_rn")

    output_path = f"{ROOT}/curated/products"
    curated.write.format("delta").mode("overwrite").option("overwriteSchema", "true").save(output_path)
    
    count = curated.count()
    log.info("Curated products: %d records", count)
    return count


def validate_consistency(spark):
    """
    Run consistency checks on curated data.
    
    Reports issues but does not block the pipeline.
    """
    issues = []
    
    try:
        orders = spark.read.format("delta").load(f"{ROOT}/curated/orders")
        items = spark.read.format("delta").load(f"{ROOT}/curated/order_items")
        customers = spark.read.format("delta").load(f"{ROOT}/curated/customers")
        
        # Check: order_items reference valid orders
        orphan_items = items.join(
            orders, items.order_id == orders.order_id, "left_anti"
        ).count()
        if orphan_items > 0:
            issues.append(f"order_items with invalid order_id: {orphan_items}")
        
        # Check: orders reference valid customers
        orphan_orders = orders.join(
            customers, orders.customer_id == customers.customer_id, "left_anti"
        ).count()
        if orphan_orders > 0:
            issues.append(f"orders with invalid customer_id: {orphan_orders}")
        
    except Exception as e:
        log.warning("Consistency check failed: %s", e)
        issues.append(f"Consistency check error: {e}")
    
    if issues:
        for issue in issues:
            log.warning("CONSISTENCY ISSUE: %s", issue)
    else:
        log.info("Consistency checks passed")
    
    return issues


def write_curation_report(spark, run_id, counts, issues):
    """Write curation report."""
    report_path = f"{ROOT}/curated/_reports/run_id={run_id}"
    
    report = {
        "run_id": run_id,
        "curated_at": datetime.now(timezone.utc).isoformat(),
        "counts": counts,
        "consistency_issues": issues,
        "status": "success" if not issues else "warning"
    }
    
    # Lu depuis une chaîne JSON : createDataFrame ne sait pas typer une liste vide ou des valeurs toutes à None
    # (CANNOT_DETERMINE_TYPE), alors que le lecteur JSON les accepte.
    report_df = spark.read.json(spark.sparkContext.parallelize([json.dumps(report, default=str)]))
    report_df.coalesce(1).write.mode("overwrite").json(report_path)
    log.info("Curation report written to %s", report_path)


def main():
    spark = create_spark()
    spark.sparkContext.setLogLevel("WARN")

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")[:-3] + "Z"
    log.info("Starting Staging to Curated: run_id=%s", run_id)

    try:
        # Read staging data
        orders_df = read_staging_delta(spark, "orders", "orders")
        items_df = read_staging_delta(spark, "orders", "order_items")
        customers_df = read_staging_delta(spark, "orders", "customers")
        products_df = read_staging_delta(spark, "catalog", "products")

        counts = {}

        # Process each dataset
        counts["orders"] = process_orders(spark, orders_df)
        counts["order_items"] = process_order_items(spark, items_df, orders_df)
        counts["customers"] = process_customers(spark, customers_df)
        counts["products"] = process_products(spark, products_df)

        # Validate consistency
        issues = validate_consistency(spark)

        # Write report
        write_curation_report(spark, run_id, counts, issues)

        log.info("Staging to Curated completed successfully")

    finally:
        spark.stop()


if __name__ == "__main__":
    main()
