import os
import logging

from pyspark.sql import SparkSession
from delta import configure_spark_with_delta_pip, DeltaTable

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("delta-history")

BUCKET = os.getenv("MINIO_BUCKET", "kmarket-lake")
ENDPOINT = os.getenv("MINIO_ENDPOINT", "http://minio:9000")
ACCESS_KEY = os.environ["MINIO_ACCESS_KEY"]
SECRET_KEY = os.environ["MINIO_SECRET_KEY"]

ROOT = f"s3a://{BUCKET}"


def create_spark():
    builder = (
        SparkSession.builder
        .appName("KMarket-Delta-History")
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
    )
    
    return configure_spark_with_delta_pip(builder).getOrCreate()


def show_table_history(spark, table_path: str, table_name: str):
    print(f"\n{'='*60}")
    print(f"Historique Delta : {table_name}")
    print(f"Chemin : {table_path}")
    print(f"{'='*60}")
    
    try:
        dt = DeltaTable.forPath(spark, table_path)
        
        history = dt.history()
        print("\nHistorique des versions :")
        history.select(
            "version",
            "timestamp",
            "operation",
            "operationParameters",
            "operationMetrics"
        ).show(truncate=False)
        
        current_version = history.select("version").first()[0]
        print(f"\nVersion actuelle : {current_version}")
        
        print("\nÉchantillon des données actuelles :")
        spark.read.format("delta").load(table_path).show(5, truncate=False)
        
        if current_version > 0:
            print("\n--- Time travel ---")
            print("Lecture de la version 0 (la première) :")
            spark.read.format("delta").option("versionAsOf", 0).load(table_path).show(5, truncate=False)
            
            print(f"\nLecture de la version précédente ({current_version - 1}) :")
            spark.read.format("delta").option("versionAsOf", current_version - 1).load(table_path).show(5, truncate=False)
        
        return True
        
    except Exception as e:
        print(f"Erreur de lecture de la table : {e}")
        return False


def main():
    spark = create_spark()
    spark.sparkContext.setLogLevel("WARN")

    try:
        tables = [
            (f"{ROOT}/staging/orders/orders", "Staging Orders"),
            (f"{ROOT}/staging/orders/order_items", "Staging Order Items"),
            (f"{ROOT}/staging/orders/customers", "Staging Customers"),
            (f"{ROOT}/staging/catalog/products", "Staging Products"),
            (f"{ROOT}/curated/orders", "Curated Orders"),
            (f"{ROOT}/curated/order_items", "Curated Order Items"),
            (f"{ROOT}/curated/customers", "Curated Customers"),
            (f"{ROOT}/curated/products", "Curated Products"),
            (f"{ROOT}/consumption/sales_daily", "Consumption Sales Daily"),
            (f"{ROOT}/consumption/sales_hourly", "Consumption Sales Hourly"),
            (f"{ROOT}/consumption/top_products", "Consumption Top Products"),
            (f"{ROOT}/consumption/sales_by_category", "Consumption Sales by Category"),
        ]
        
        found_tables = 0
        for path, name in tables:
            if show_table_history(spark, path, name):
                found_tables += 1
        
        print(f"\n{'='*60}")
        print(f"Bilan : {found_tables}/{len(tables)} tables Delta trouvées")
        print(f"{'='*60}")
        
        if found_tables == 0:
            print("\nAucune table Delta. Lancez d'abord le pipeline du lake :")
            print("  make lake-run")

    finally:
        spark.stop()


if __name__ == "__main__":
    main()
