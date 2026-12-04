"""
Raw to Staging Pipeline

Reads Raw JSONL data from MinIO, validates, deduplicates, pseudonymizes PII,
and writes clean Delta Lake tables to the Staging zone.

Processes:
- orders (from orders service)
- order_items (from orders service)
- customers (from orders service) - email is pseudonymized
- products (from catalog service)

Requirements:
- PSEUDONYMIZATION_SECRET environment variable for HMAC-based email hashing
- Delta Lake compatible Spark configuration
"""

import hashlib
import hmac
import os
import logging
from datetime import datetime, timezone

from pyspark.sql import SparkSession, Window, functions as F
from pyspark.sql.types import StringType
from delta import configure_spark_with_delta_pip

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("raw-to-staging")

# Configuration
BUCKET = os.getenv("MINIO_BUCKET", "kmarket-lake")
ENDPOINT = os.getenv("MINIO_ENDPOINT", "http://minio:9000")
ACCESS_KEY = os.environ["MINIO_ACCESS_KEY"]
SECRET_KEY = os.environ["MINIO_SECRET_KEY"]
# Pas de valeur par défaut : un secret écrit dans le dépôt rendrait les emails pseudonymisés recalculables
# par n'importe qui (HMAC d'un email connu). Absent du .env : le job s'arrête ici.
PSEUDONYMIZATION_SECRET = os.environ["PSEUDONYMIZATION_SECRET"]

ROOT = f"s3a://{BUCKET}"


def create_spark():
    """Create Spark session with Delta Lake and S3A support."""
    builder = (
        SparkSession.builder
        .appName("KMarket-Raw-To-Staging")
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


def pseudonymize_email(email: str) -> str:
    """
    Deterministic pseudonymization using HMAC-SHA256.
    
    Returns a stable hash that:
    - Cannot be reversed to the original email
    - Is consistent across runs (same email -> same hash)
    - Uses a secret key stored outside the codebase
    """
    if not email:
        return None
    
    h = hmac.new(
        PSEUDONYMIZATION_SECRET.encode("utf-8"),
        email.lower().strip().encode("utf-8"),
        hashlib.sha256
    )
    return f"pseudo_{h.hexdigest()[:32]}"


pseudonymize_udf = None


def get_pseudonymize_udf(spark):
    """Get or create the pseudonymization UDF."""
    global pseudonymize_udf
    if pseudonymize_udf is None:
        pseudonymize_udf = F.udf(pseudonymize_email, StringType())
    return pseudonymize_udf


def read_raw_orders_data(spark, dataset):
    """Read raw data from orders service exports."""
    path = f"{ROOT}/raw/orders/{dataset}"
    
    try:
        df = (
            spark.read
            .option("basePath", path)
            .json(f"{path}/snapshot_date=*/run_*.jsonl")
        )
    except Exception as e:
        log.warning("No data found for orders/%s: %s", dataset, e)
        return None

    return df.withColumn(
        "_run_id",
        F.regexp_extract(F.input_file_name(), r"/run_([^/]+)\.jsonl$", 1)
    ).withColumn(
        "_snapshot_date",
        F.regexp_extract(F.input_file_name(), r"/snapshot_date=(\d{4}-\d{2}-\d{2})/", 1)
    )


def read_raw_catalog_data(spark, dataset):
    """Read raw data from catalog service exports."""
    path = f"{ROOT}/raw/catalog/{dataset}"
    
    try:
        df = (
            spark.read
            .option("basePath", path)
            .json(f"{path}/snapshot_date=*/run_*.jsonl")
        )
    except Exception as e:
        log.warning("No data found for catalog/%s: %s", dataset, e)
        return None

    return df.withColumn(
        "_run_id",
        F.regexp_extract(F.input_file_name(), r"/run_([^/]+)\.jsonl$", 1)
    ).withColumn(
        "_snapshot_date",
        F.regexp_extract(F.input_file_name(), r"/snapshot_date=(\d{4}-\d{2}-\d{2})/", 1)
    )


def check_columns(df, required, dataset):
    """Verify required columns exist."""
    missing = set(required) - set(df.columns)
    if missing:
        raise ValueError(f"{dataset}: missing columns {sorted(missing)}")


def validate_orders(df):
    """Validate orders dataset."""
    required = ["id", "customer_id", "status", "total_cents"]
    check_columns(df, required, "orders")

    valid = (
        F.col("id").isNotNull()
        & F.col("customer_id").isNotNull()
        & F.col("status").isNotNull()
        & F.col("total_cents").isNotNull()
        & (F.col("total_cents") >= 0)
    )
    return valid, ["id"]


def validate_order_items(df):
    """Validate order_items dataset."""
    required = ["order_id", "product_id", "quantity"]
    check_columns(df, required, "order_items")

    valid = (
        F.col("order_id").isNotNull()
        & F.col("product_id").isNotNull()
        & F.col("quantity").isNotNull()
        & (F.col("quantity") > 0)
    )

    if "unit_price_cents" in df.columns:
        valid = valid & F.col("unit_price_cents").isNotNull() & (F.col("unit_price_cents") >= 0)

    if "id" in df.columns:
        valid = valid & F.col("id").isNotNull()
        keys = ["id"]
    else:
        keys = ["order_id", "product_id"]

    return valid, keys


def validate_customers(df):
    """Validate customers dataset."""
    required = ["id", "name", "email"]
    check_columns(df, required, "customers")

    valid = (
        F.col("id").isNotNull()
        & F.col("name").isNotNull()
        & F.col("email").isNotNull()
    )
    return valid, ["id"]


def validate_products(df):
    """Validate products dataset."""
    required = ["product_id", "name", "category", "price_cents", "status"]
    check_columns(df, required, "products")

    valid = (
        F.col("product_id").isNotNull()
        & F.col("name").isNotNull()
        & F.col("category").isNotNull()
        & F.col("price_cents").isNotNull()
        & (F.col("price_cents") >= 0)
        & F.col("status").isNotNull()
    )
    return valid, ["product_id"]


def transform_customers(spark, df):
    """Transform customers data: pseudonymize email addresses."""
    pseudo_udf = get_pseudonymize_udf(spark)
    return df.withColumn("email_pseudonym", pseudo_udf(F.col("email"))).drop("email")


def process_dataset(spark, df, dataset, source, run_id, validator, transform=None):
    """Process a dataset: validate, transform, deduplicate, and write."""
    condition, keys = validator(df)

    rejected = (
        df.filter(~condition)
        .withColumn("_reject_reason", F.lit("validation_failed"))
        .withColumn("_dataset", F.lit(dataset))
        .withColumn("_processing_time", F.current_timestamp())
    )

    valid = df.filter(condition)
    
    if transform:
        valid = transform(spark, valid)

    if "_run_id" in valid.columns:
        window = F.row_number().over(
            Window.partitionBy(*keys).orderBy(F.col("_run_id").desc())
        )
        clean = valid.withColumn("_row_num", window).filter(F.col("_row_num") == 1).drop("_row_num")
    else:
        clean = valid.dropDuplicates(keys)

    cols_to_drop = ["_run_id", "_snapshot_date"]
    clean = clean.drop(*[c for c in cols_to_drop if c in clean.columns])

    staging_path = f"{ROOT}/staging/{source}/{dataset}"
    quarantine_path = f"{ROOT}/staging/quarantine/{dataset}/run_id={run_id}"

    clean.write.format("delta").mode("overwrite").option("overwriteSchema", "true").save(staging_path)

    rejected_count = rejected.count()
    if rejected_count > 0:
        rejected.write.mode("overwrite").parquet(quarantine_path)

    valid_count = clean.count()
    log.info("%s/%s: valid=%d rejected=%d", source, dataset, valid_count, rejected_count)
    return valid_count, rejected_count


def write_quality_report(spark, run_id, results):
    """Write data quality report for the pipeline run."""
    report_path = f"{ROOT}/staging/_quality_reports/run_id={run_id}"
    
    rows = []
    for dataset, (valid, rejected, deduped) in results.items():
        rows.append({
            "dataset": dataset,
            "run_id": run_id,
            "rows_read": valid + rejected,
            "rows_valid": valid,
            "rows_rejected": rejected,
            "rows_deduplicated": deduped,
            "processing_time": datetime.now(timezone.utc).isoformat(),
            "status": "success" if rejected == 0 else "partial"
        })
    
    report_df = spark.createDataFrame(rows)
    report_df.write.mode("overwrite").json(report_path)
    log.info("Quality report written to %s", report_path)


def main():
    spark = create_spark()
    spark.sparkContext.setLogLevel("WARN")

    try:
        orders_df = read_raw_orders_data(spark, "orders")
        items_df = read_raw_orders_data(spark, "order_items")
        customers_df = read_raw_orders_data(spark, "customers")
        products_df = read_raw_catalog_data(spark, "products")

        datasets_runs = {}
        
        def get_runs(df, name):
            if df is not None:
                runs = {row["_run_id"] for row in df.select("_run_id").distinct().collect() if row["_run_id"]}
                if runs:
                    datasets_runs[name] = runs
                    return runs
            return set()

        orders_runs = get_runs(orders_df, "orders")
        items_runs = get_runs(items_df, "order_items")
        customers_runs = get_runs(customers_df, "customers")
        products_runs = get_runs(products_df, "products")

        orders_common = set()
        if orders_runs and items_runs:
            orders_common = orders_runs & items_runs
            if customers_runs:
                orders_common = orders_common & customers_runs

        if not orders_common and not products_runs:
            raise RuntimeError("No matching batch found for any dataset")

        orders_run_id = max(orders_common) if orders_common else None
        products_run_id = max(products_runs) if products_runs else None
        run_id = orders_run_id or products_run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")

        log.info("Processing batches: orders_run=%s, products_run=%s", orders_run_id, products_run_id)

        results = {}

        if orders_run_id:
            log.info("Processing orders batch: run_id=%s", orders_run_id)
            orders_filtered = orders_df.filter(F.col("_run_id") == orders_run_id)
            items_filtered = items_df.filter(F.col("_run_id") == orders_run_id)

            valid, rejected = process_dataset(spark, orders_filtered, "orders", "orders", run_id, validate_orders)
            results["orders"] = (valid, rejected, 0)

            valid, rejected = process_dataset(spark, items_filtered, "order_items", "orders", run_id, validate_order_items)
            results["order_items"] = (valid, rejected, 0)

            if customers_df is not None and customers_runs:
                customers_filtered = customers_df.filter(F.col("_run_id") == orders_run_id)
                valid, rejected = process_dataset(spark, customers_filtered, "customers", "orders", run_id, validate_customers, transform=transform_customers)
                results["customers"] = (valid, rejected, 0)

        if products_run_id and products_df is not None:
            log.info("Processing products batch: run_id=%s", products_run_id)
            products_filtered = products_df.filter(F.col("_run_id") == products_run_id)
            valid, rejected = process_dataset(spark, products_filtered, "products", "catalog", run_id, validate_products)
            results["products"] = (valid, rejected, 0)

        write_quality_report(spark, run_id, results)
        log.info("Raw to Staging completed successfully")

    finally:
        spark.stop()


if __name__ == "__main__":
    main()
