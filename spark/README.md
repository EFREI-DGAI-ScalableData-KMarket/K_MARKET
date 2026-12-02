# Jobs Spark

- `streaming/` : Spark Structured Streaming sur Kafka (fenêtres, watermark, checkpoint, alertes).
  - `realtime.py` (`make realtime`) : KPI du jour dans le schéma PostgreSQL `analytics`.
  - `raw_ingest.py` (`make raw-ingest`) : copie des topics `inventory.*` dans MinIO `raw/kafka/`
    (format : `docs/lake-logistics-tables.md`).
  - Les deux tournent en même temps sur le worker : chaque job plafonne ses cœurs (`spark.cores.max`).
- `lake/` : transformations du Data Lake (raw → staging → curated → consumption), qualité, catalogue.

Le Data Lake est alimenté uniquement par ces pipelines, jamais par le seed.
