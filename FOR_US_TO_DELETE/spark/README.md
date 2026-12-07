# Jobs Spark

- `streaming/` : Spark Structured Streaming sur Kafka (fenêtres, watermark, checkpoint, alertes).
  - `realtime.py` (conteneur `spark-realtime`) : KPI du jour dans le schéma PostgreSQL `analytics`.
  - `raw_ingest.py` (conteneur `spark-raw-ingest`) : copie des topics `inventory.*` dans MinIO `raw/kafka/`
    (format : `docs/lake-logistics-tables.md`).
  - Les deux tournent en même temps sur le worker : chaque job plafonne ses cœurs (`spark.cores.max`).
  - `make up-all` les démarre (profil `streaming-jobs`) et Docker les relance s'ils s'arrêtent ;
    `make realtime-stop` / `make realtime` (idem `raw-ingest`) pour les arrêter ou les relancer seuls,
    `make jobs-logs` pour suivre leurs journaux.
- `lake/` : transformations du Data Lake (raw → staging → curated → consumption), qualité, catalogue.

Le Data Lake est alimenté uniquement par ces pipelines, jamais par le seed.
