"""
Data Catalog

Creates and maintains a lightweight metadata catalog for the Data Lake.
Tracks dataset information, schema, ownership, and versioning.
"""

import os
import logging
from datetime import datetime, timezone

from pyspark.sql import SparkSession, functions as F
from pyspark.sql.types import StructType, StructField, StringType, LongType, IntegerType, TimestampType
from delta import configure_spark_with_delta_pip, DeltaTable

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("data-catalog")

BUCKET = os.getenv("MINIO_BUCKET", "kmarket-lake")
ENDPOINT = os.getenv("MINIO_ENDPOINT", "http://minio:9000")
ACCESS_KEY = os.environ["MINIO_ACCESS_KEY"]
SECRET_KEY = os.environ["MINIO_SECRET_KEY"]

ROOT = f"s3a://{BUCKET}"
CATALOG_PATH = f"{ROOT}/metadata/data_catalog"


def create_spark():
    """Create Spark session with Delta Lake and S3A support."""
    builder = (
        SparkSession.builder
        .appName("KMarket-Data-Catalog")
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


CATALOG_ENTRIES = [
    # Raw zone : fichiers JSON tels qu'ils arrivent (pas de table Delta : ni version ni lignes, mais nombre de
    # fichiers et date du dernier dépôt). Données brutes : les champs personnels y sont encore en clair, d'où un
    # accès limité au pipeline (seul le compte du lake lit raw) ; ils sont pseudonymisés dès staging.
    *[
        {
            "dataset_name": name,
            "zone": "raw",
            "path": path,
            "source_service": source,
            "business_owner": owner,
            "technical_owner": "admin (admin@market.test)",
            "description": description,
            "pii_fields": pii,
            "format": "json",
        }
        for name, path, source, owner, description, pii in [
            ("orders", "raw/orders/orders", "orders-service (export de la nuit + rattrapage au démarrage)",
             "analyst (analyst@market.test)", "Instantané complet de orders.orders, un fichier JSONL par export",
             "customer_id (référence)"),
            ("order_items", "raw/orders/order_items", "orders-service (export)", "analyst (analyst@market.test)",
             "Instantané complet de orders.order_items", "none"),
            ("customers", "raw/orders/customers", "orders-service (export)", "analyst (analyst@market.test)",
             "Instantané complet de orders.customers", "name, email (en clair, pseudonymisé dès staging)"),
            ("products", "raw/catalog/products", "catalog-service (export de MongoDB)",
             "catalog_manager (catalog@market.test)", "Instantané complet du catalogue produits", "none"),
            ("warehouses", "raw/inventory/warehouses", "stock-service (export)", "logistics (logistics@market.test)",
             "Instantané des entrepôts (nom, capacité)", "none"),
            ("stock_changed", "raw/kafka/topic=inventory.stock-changed", "Kafka (ingestion continue, spark-raw-ingest)",
             "logistics (logistics@market.test)", "Événements de stock, une ligne JSON par événement", "none"),
            ("shipment_status_changed", "raw/kafka/topic=inventory.shipment-status-changed",
             "Kafka (ingestion continue, spark-raw-ingest)", "logistics (logistics@market.test)",
             "Changements de statut des expéditions, une ligne JSON par événement", "none"),
        ]
    ],
    # Staging zone
    {
        "dataset_name": "orders",
        "zone": "staging",
        "path": "staging/orders/orders",
        "source_service": "orders-service",
        "business_owner": "analyst (analyst@market.test)",
        "technical_owner": "admin (admin@market.test)",
        "description": "Validated and deduplicated orders from operational DB",
        "pii_fields": "customer_id (reference)",
    },
    {
        "dataset_name": "order_items",
        "zone": "staging",
        "path": "staging/orders/order_items",
        "source_service": "orders-service",
        "business_owner": "analyst (analyst@market.test)",
        "technical_owner": "admin (admin@market.test)",
        "description": "Order line items with historical prices",
        "pii_fields": "none",
    },
    {
        "dataset_name": "customers",
        "zone": "staging",
        "path": "staging/orders/customers",
        "source_service": "orders-service",
        "business_owner": "analyst (analyst@market.test)",
        "technical_owner": "admin (admin@market.test)",
        "description": "Customer data with pseudonymized email",
        "pii_fields": "email_pseudonym (pseudonymized)",
    },
    {
        "dataset_name": "products",
        "zone": "staging",
        "path": "staging/catalog/products",
        "source_service": "catalog-service",
        "business_owner": "catalog_manager (catalog@market.test)",
        "technical_owner": "admin (admin@market.test)",
        "description": "Product catalog from MongoDB",
        "pii_fields": "none",
    },
    # Curated zone
    {
        "dataset_name": "orders",
        "zone": "curated",
        "path": "curated/orders",
        "source_service": "staging",
        "business_owner": "analyst (analyst@market.test)",
        "technical_owner": "admin (admin@market.test)",
        "description": "Business-ready order records",
        "pii_fields": "customer_id (reference)",
    },
    {
        "dataset_name": "order_items",
        "zone": "curated",
        "path": "curated/order_items",
        "source_service": "staging",
        "business_owner": "analyst (analyst@market.test)",
        "technical_owner": "admin (admin@market.test)",
        "description": "Order items with line totals",
        "pii_fields": "none",
    },
    {
        "dataset_name": "customers",
        "zone": "curated",
        "path": "curated/customers",
        "source_service": "staging",
        "business_owner": "analyst (analyst@market.test)",
        "technical_owner": "admin (admin@market.test)",
        "description": "Customer dimension table",
        "pii_fields": "email_pseudonym (pseudonymized)",
    },
    {
        "dataset_name": "products",
        "zone": "curated",
        "path": "curated/products",
        "source_service": "staging",
        "business_owner": "catalog_manager (catalog@market.test)",
        "technical_owner": "admin (admin@market.test)",
        "description": "Product dimension table",
        "pii_fields": "none",
    },
    # Consumption zone
    {
        "dataset_name": "sales_daily",
        "zone": "consumption",
        "path": "consumption/sales_daily",
        "source_service": "curated",
        "business_owner": "analyst (analyst@market.test)",
        "technical_owner": "admin (admin@market.test)",
        "description": "Daily sales KPIs for dashboard",
        "pii_fields": "none",
    },
    {
        "dataset_name": "sales_hourly",
        "zone": "consumption",
        "path": "consumption/sales_hourly",
        "source_service": "curated",
        "business_owner": "analyst (analyst@market.test)",
        "technical_owner": "admin (admin@market.test)",
        "description": "Hourly sales KPIs for real-time comparison",
        "pii_fields": "none",
    },
    {
        "dataset_name": "top_products",
        "zone": "consumption",
        "path": "consumption/top_products",
        "source_service": "curated",
        "business_owner": "analyst (analyst@market.test)",
        "technical_owner": "admin (admin@market.test)",
        "description": "Product performance metrics",
        "pii_fields": "none",
    },
    {
        "dataset_name": "sales_by_category",
        "zone": "consumption",
        "path": "consumption/sales_by_category",
        "source_service": "curated",
        "business_owner": "analyst (analyst@market.test)",
        "technical_owner": "admin (admin@market.test)",
        "description": "Sales breakdown by product category",
        "pii_fields": "none",
    },
    # Logistics (logistics_pipeline.py)
    {
        "dataset_name": "warehouses",
        "zone": "staging",
        "path": "staging/inventory/warehouses",
        "source_service": "stock-service (export inventory.warehouses)",
        "business_owner": "logistics (logistics@market.test)",
        "technical_owner": "admin (admin@market.test)",
        "description": "Warehouses of the latest export, checked (name, capacity > 0)",
        "pii_fields": "none",
    },
    {
        "dataset_name": "stock_events",
        "zone": "staging",
        "path": "staging/inventory/stock_events",
        "source_service": "stock-service (Kafka inventory.stock-changed)",
        "business_owner": "logistics (logistics@market.test)",
        "technical_owner": "admin (admin@market.test)",
        "description": "Stock changes parsed from raw/kafka, checked, one row per event_id",
        "pii_fields": "none",
    },
    {
        "dataset_name": "shipment_events",
        "zone": "staging",
        "path": "staging/inventory/shipment_events",
        "source_service": "stock-service (Kafka inventory.shipment-status-changed)",
        "business_owner": "logistics (logistics@market.test)",
        "technical_owner": "admin (admin@market.test)",
        "description": "Shipment status changes parsed from raw/kafka, checked, one row per event_id",
        "pii_fields": "none",
    },
    {
        "dataset_name": "warehouses",
        "zone": "curated",
        "path": "curated/inventory/warehouses",
        "source_service": "stock-service",
        "business_owner": "logistics (logistics@market.test)",
        "technical_owner": "admin (admin@market.test)",
        "description": "Warehouse dimension (name, capacity)",
        "pii_fields": "none",
    },
    {
        "dataset_name": "stock_movements",
        "zone": "curated",
        "path": "curated/inventory/stock_movements",
        "source_service": "stock-service (Kafka)",
        "business_owner": "logistics (logistics@market.test)",
        "technical_owner": "admin (admin@market.test)",
        "description": "Each stock change with the units it adds or removes",
        "pii_fields": "none",
    },
    {
        "dataset_name": "shipments",
        "zone": "curated",
        "path": "curated/inventory/shipments",
        "source_service": "stock-service (Kafka)",
        "business_owner": "logistics (logistics@market.test)",
        "technical_owner": "admin (admin@market.test)",
        "description": "One row per shipment with its current status",
        "pii_fields": "none",
    },
    {
        "dataset_name": "warehouse_fill",
        "zone": "consumption",
        "path": "consumption/warehouse_fill",
        "source_service": "logistics_pipeline.py",
        "business_owner": "logistics (logistics@market.test)",
        "technical_owner": "admin (admin@market.test)",
        "description": "Current fill rate per warehouse, near_full above 90 % (Logistique tab)",
        "pii_fields": "none",
    },
    {
        "dataset_name": "warehouse_fill_hourly",
        "zone": "consumption",
        "path": "consumption/warehouse_fill_hourly",
        "source_service": "logistics_pipeline.py",
        "business_owner": "logistics (logistics@market.test)",
        "technical_owner": "admin (admin@market.test)",
        "description": "Fill rate at the end of each Paris hour, last 31 days",
        "pii_fields": "none",
    },
    {
        "dataset_name": "shipments_by_status",
        "zone": "consumption",
        "path": "consumption/shipments_by_status",
        "source_service": "logistics_pipeline.py",
        "business_owner": "logistics (logistics@market.test)",
        "technical_owner": "admin (admin@market.test)",
        "description": "Shipments per warehouse and current status",
        "pii_fields": "none",
    }
]


def get_raw_metadata(spark, path: str) -> dict:
    """Dossier raw (JSON) : nombre de fichiers de données et date du plus récent, lus par la liste des objets."""
    jvm = spark.sparkContext._jvm
    hpath = jvm.org.apache.hadoop.fs.Path(f"{ROOT}/{path}")
    try:
        fs = hpath.getFileSystem(spark.sparkContext._jsc.hadoopConfiguration())
        if not fs.exists(hpath):
            return {"schema": None, "row_count": None, "delta_version": None, "last_updated_at": None, "file_count": 0}
        files, latest = 0, 0
        it = fs.listFiles(hpath, True)
        while it.hasNext():
            status = it.next()
            name = status.getPath().getName()
            if name.endswith((".json", ".jsonl")) and not name.startswith("_"):
                files += 1
                latest = max(latest, status.getModificationTime())
        last = datetime.fromtimestamp(latest / 1000, tz=timezone.utc) if latest else None
        return {"schema": None, "row_count": None, "delta_version": None, "last_updated_at": last, "file_count": files}
    except Exception as e:
        log.warning("Could not list raw folder %s: %s", path, e)
        return {"schema": None, "row_count": None, "delta_version": None, "last_updated_at": None, "file_count": None}


def get_table_metadata(spark, path: str) -> dict:
    """Get metadata for a Delta table."""
    full_path = f"{ROOT}/{path}"
    
    try:
        dt = DeltaTable.forPath(spark, full_path)
        df = spark.read.format("delta").load(full_path)
        
        # Get schema as JSON string
        schema_json = df.schema.json()
        
        # Get row count
        row_count = df.count()
        
        # Get version from history
        history = dt.history(1)
        version = history.select("version").first()[0]
        last_updated = history.select("timestamp").first()[0]
        
        return {
            "schema": schema_json,
            "row_count": row_count,
            "delta_version": version,
            "last_updated_at": last_updated,
        }
        
    except Exception as e:
        log.warning("Could not read table %s: %s", path, e)
        return {
            "schema": None,
            "row_count": None,
            "delta_version": None,
            "last_updated_at": None,
        }


CATALOG_SCHEMA = StructType(
    [StructField(name, StringType()) for name in ("dataset_name", "zone", "path", "source_service", "business_owner",
                                                   "technical_owner", "description", "pii_fields", "schema", "format")]
    + [StructField("file_count", LongType()), StructField("row_count", LongType()), StructField("delta_version", LongType()),
       StructField("last_updated_at", TimestampType()), StructField("catalog_updated_at", TimestampType())]
)


def build_catalog(spark):
    """Build the data catalog with current metadata."""
    catalog_rows = []
    
    for entry in CATALOG_ENTRIES:
        if entry.get("format") == "json":
            metadata = get_raw_metadata(spark, entry["path"])
        else:
            metadata = {**get_table_metadata(spark, entry["path"]), "file_count": None}
        
        row = {
            "format": "delta",
            **entry,
            **metadata,
            "catalog_updated_at": datetime.now(timezone.utc),
        }
        catalog_rows.append(row)
    
    # Schéma explicite : sans lui, une colonne vide partout (table pas encore écrite, row_count None)
    # fait échouer l'inférence de createDataFrame (CANNOT_DETERMINE_TYPE).
    catalog_df = spark.createDataFrame([tuple(r.get(f.name) for f in CATALOG_SCHEMA.fields) for r in catalog_rows],
                                       CATALOG_SCHEMA)
    
    # Write as Delta table
    (
        catalog_df.write
        .format("delta")
        .mode("overwrite")
        .option("overwriteSchema", "true")
        .save(CATALOG_PATH)
    )
    
    log.info("Data catalog written to %s", CATALOG_PATH)
    
    return catalog_df


def show_catalog(spark):
    """Display the data catalog."""
    try:
        catalog = spark.read.format("delta").load(CATALOG_PATH)
        
        print("\n" + "="*80)
        print("K-Market Data Lake Catalog")
        print("="*80)
        
        catalog.select(
            "zone",
            "dataset_name",
            "source_service",
            "business_owner",
            "row_count",
            "delta_version",
            "last_updated_at"
        ).orderBy("zone", "dataset_name").show(truncate=False)
        
        return catalog
        
    except Exception as e:
        log.warning("Catalog not found: %s", e)
        return None


def main():
    spark = create_spark()
    spark.sparkContext.setLogLevel("WARN")

    try:
        log.info("Building data catalog...")
        catalog = build_catalog(spark)
        
        log.info("Displaying catalog...")
        show_catalog(spark)
        
        log.info("Data catalog completed successfully")

    finally:
        spark.stop()


if __name__ == "__main__":
    main()
