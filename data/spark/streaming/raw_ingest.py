import logging
import os

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql.functions import col, current_timestamp, to_date
from pyspark.sql.streaming import StreamingQuery

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("raw-ingest")

BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP", "kafka:19092")          # listener INTERNAL
TOPICS = os.getenv("RAW_TOPICS", "inventory.stock-changed,inventory.shipment-status-changed")
BUCKET = os.getenv("MINIO_BUCKET", "kmarket-lake")
RAW_PATH = os.getenv("RAW_KAFKA_PATH", f"s3a://{BUCKET}/raw/kafka")
CHECKPOINT = os.getenv("RAW_CHECKPOINT", "/opt/spark-checkpoints/raw_kafka")  # volume partagé master/worker
TRIGGER = os.getenv("RAW_TRIGGER", "1 minute")    # un lot par minute : peu de petits fichiers dans MinIO
MAX_OFFSETS = os.getenv("RAW_MAX_OFFSETS_PER_TRIGGER", "200000")  # premier lancement : tout l'historique du topic
TIMEZONE = "Europe/Paris"                         # règle R1 : les jours sont ceux de Paris


def to_raw(kafka: DataFrame) -> DataFrame:
    return kafka.select(
        col("topic"),
        col("partition"),
        col("offset"),
        col("key").cast("string").alias("event_key"),
        col("value").cast("string").alias("payload"),
        col("timestamp").alias("kafka_timestamp"),
        current_timestamp().alias("ingested_at"),
        # Jour d'arrivée dans Kafka, à Paris (fuseau de la session) : sert seulement à ranger les fichiers.
        to_date(col("timestamp")).alias("event_date"),
    )


# Checkpoint : après une panne, le flux reprend sans perte ni doublon.
def start(raw: DataFrame, path: str, checkpoint: str, trigger: dict) -> StreamingQuery:
    return (raw.writeStream
            .format("json")
            .outputMode("append")
            .partitionBy("topic", "event_date")
            .option("path", path)
            .option("checkpointLocation", checkpoint)
            .trigger(**trigger)
            .queryName("raw_kafka")
            .start())


def spark_session() -> SparkSession:
    return (SparkSession.builder
            .appName("kmarket-raw-ingest")
            .config("spark.sql.session.timeZone", TIMEZONE)
            .config("spark.hadoop.fs.s3a.endpoint", os.getenv("MINIO_ENDPOINT", "http://minio:9000"))
            .config("spark.hadoop.fs.s3a.access.key", os.environ["MINIO_ACCESS_KEY"])
            .config("spark.hadoop.fs.s3a.secret.key", os.environ["MINIO_SECRET_KEY"])
            .config("spark.hadoop.fs.s3a.path.style.access", "true")
            .config("spark.hadoop.fs.s3a.connection.ssl.enabled", "false")
            .config("spark.hadoop.fs.s3a.aws.credentials.provider",
                    "org.apache.hadoop.fs.s3a.SimpleAWSCredentialsProvider")
            .getOrCreate())


def main() -> None:
    spark = spark_session()
    kafka = (spark.readStream.format("kafka")
             .option("kafka.bootstrap.servers", BOOTSTRAP)
             .option("subscribe", TOPICS)
             .option("startingOffsets", "earliest")       # premier lancement : tout ce que Kafka garde encore
             .option("maxOffsetsPerTrigger", MAX_OFFSETS)
             # Après `make reset-all`, Kafka repart de zéro mais un ancien checkpoint attend des offsets
             # plus grands : on le signale dans les logs au lieu d'arrêter l'ingestion.
             .option("failOnDataLoss", "false")
             .load())
    query = start(to_raw(kafka), RAW_PATH, CHECKPOINT, {"processingTime": TRIGGER})
    log.info("ingestion %s -> %s (checkpoint %s, un lot toutes les %s)", TOPICS, RAW_PATH, CHECKPOINT, TRIGGER)
    query.awaitTermination()


if __name__ == "__main__":
    main()
