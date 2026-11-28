
import os
import logging

from pyspark.sql import SparkSession, functions as F

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("raw-to-staging")

BUCKET = os.getenv("MINIO_BUCKET", "kmarket-lake")
ENDPOINT = os.getenv("MINIO_ENDPOINT", "http://minio:9000")
ACCESS_KEY = os.environ["MINIO_ACCESS_KEY"]
SECRET_KEY = os.environ["MINIO_SECRET_KEY"]

ROOT = f"s3a://{BUCKET}"


def create_spark():
    return (
        SparkSession.builder
        .appName("KMarket-Raw-To-Staging")
        .config("spark.hadoop.fs.s3a.endpoint", ENDPOINT)
        .config("spark.hadoop.fs.s3a.access.key", ACCESS_KEY)
        .config("spark.hadoop.fs.s3a.secret.key", SECRET_KEY)
        .config("spark.hadoop.fs.s3a.path.style.access", "true")
        .config("spark.hadoop.fs.s3a.connection.ssl.enabled", "false")
        .config(
            "spark.hadoop.fs.s3a.aws.credentials.provider",
            "org.apache.hadoop.fs.s3a.SimpleAWSCredentialsProvider"
        )
        .getOrCreate()
    )


def read_raw(spark, dataset):
    path = f"{ROOT}/raw/orders/{dataset}"

    df = (
        spark.read
        .option("basePath", path)
        .json(f"{path}/snapshot_date=*/run_*.jsonl")
    )

    # Extract the batch run ID from each source filename.
    return df.withColumn(
        "_run_id",
        F.regexp_extract(
            F.input_file_name(),
            r"/run_([^/]+)\.jsonl$",
            1
        )
    )


def validate_orders(df):
    required = [
        "id", "customer_id", "status", "total_cents"
    ]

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
    required = ["order_id", "product_id", "quantity"]

    check_columns(df, required, "order_items")

    valid = (
        F.col("order_id").isNotNull()
        & F.col("product_id").isNotNull()
        & F.col("quantity").isNotNull()
        & (F.col("quantity") > 0)
    )

    # Validate historical unit price when available.
    if "unit_price_cents" in df.columns:
        valid = (
            valid
            & F.col("unit_price_cents").isNotNull()
            & (F.col("unit_price_cents") >= 0)
        )

    # Prefer the actual row primary key.
    if "id" in df.columns:
        valid = valid & F.col("id").isNotNull()
        keys = ["id"]
    else:
        # Adapt if multiple lines can share product_id.
        keys = ["order_id", "product_id"]

    return valid, keys


def check_columns(df, required, dataset):
    missing = set(required) - set(df.columns)

    if missing:
        raise ValueError(
            f"{dataset}: missing columns {sorted(missing)}"
        )


def process_dataset(df, dataset, run_id):
    if dataset == "orders":
        condition, keys = validate_orders(df)
    else:
        condition, keys = validate_order_items(df)

    # Keep invalid records for investigation.
    rejected = df.filter(~condition).withColumn(
        "_reject_reason",
        F.lit("invalid_required_field_or_value")
    )

    # Clean records and remove duplicate primary keys.
    valid = df.filter(condition)

    # For a single snapshot, identical business keys
    # should not normally appear more than once.
    clean = valid.dropDuplicates(keys)

    # Remove ingestion helper columns.
    clean = clean.drop("_run_id", "snapshot_date")
    rejected = rejected.drop("_run_id")

    staging_path = f"{ROOT}/staging/orders/{dataset}"
    quarantine_path = (
        f"{ROOT}/staging/quarantine/{dataset}"
        f"/run_id={run_id}"
    )

    clean.write.mode("overwrite").parquet(staging_path)

    rejected.write.mode("overwrite").parquet(
        quarantine_path
    )

    log.info(
        "%s: valid=%s rejected=%s",
        dataset,
        clean.count(),
        rejected.count()
    )


def main():
    spark = create_spark()

    try:
        orders = read_raw(spark, "orders")
        items = read_raw(spark, "order_items")

        # Only process a run containing both datasets.
        order_runs = {
            row["_run_id"]
            for row in orders.select("_run_id").distinct().collect()
            if row["_run_id"]
        }
        item_runs = {
            row["_run_id"]
            for row in items.select("_run_id").distinct().collect()
            if row["_run_id"]
        }

        common_runs = order_runs & item_runs

        if not common_runs:
            raise RuntimeError(
                "No matching Orders and Order Items batch found"
            )

        # Run IDs use sortable UTC timestamps.
        run_id = max(common_runs)

        log.info("Processing batch run_id=%s", run_id)

        process_dataset(
            orders.filter(F.col("_run_id") == run_id),
            "orders",
            run_id
        )

        process_dataset(
            items.filter(F.col("_run_id") == run_id),
            "order_items",
            run_id
        )

        log.info("Raw to Staging completed successfully")

    finally:
        spark.stop()


if __name__ == "__main__":
    main()
