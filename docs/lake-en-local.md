# Faire tourner le data lake chez soi (MinIO + Spark), avec les règles du dépôt

Chacune peut avoir son propre MinIO dans son Codespace : il fait partie de `docker-compose.yml`.
Le bucket, les zones et les chemins viennent du dépôt, donc ils sont les mêmes pour tout le monde.
Ce qui diffère, ce sont les **données** : un lake neuf est vide tant que les pipelines n'ont pas tourné.

Pour lire le MinIO d'une coéquipière au lieu du sien : `FOR_US_TO_DELETE/connexion-minio-distant.md`.

## 1. Le `.env`

Partir de `.env.example` (ou de son `.env` actuel) et vérifier :

| Variable | Valeur | Pourquoi |
|---|---|---|
| `MINIO_ROOT_USER`, `MINIO_ROOT_PASSWORD` | ses propres valeurs (mot de passe de 8 caractères ou plus) | compte de son MinIO ; jamais dans le dépôt |
| `LAKE_BUCKET` | `kmarket-lake` | même nom de bucket que dans le code |
| `SPARK_WORKER_CORES` | `4` | avec `2`, le job temps réel prend tout et les autres jobs restent en attente |
| `BATCH_EXPORT_CRON` | `"0 */5 * * * *"` (avec les guillemets) pendant les tests, puis à retirer | sinon l'export PostgreSQL → raw n'a lieu qu'à 2 h du matin (UTC) |

## 2. Démarrer

```bash
make up-all        # bases + seed + MinIO + Kafka + Spark ; crée le bucket kmarket-lake (conteneur minio-init)
make mc-ls         # contenu du bucket (vide au début)
```

Console web MinIO : port 9001 (dans un Codespace, onglet « Ports »), avec `MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD`.
Interface Spark : port 8081.

## 3. Remplir raw

**Batch (commandes)** — `OrdersRawExportJob` dans orders-service :

```bash
docker compose up -d orders-service     # relu avec BATCH_EXPORT_CRON du .env
docker compose logs -f orders-service | grep "Raw batch export"
make mc-ls                               # raw/orders/orders/snapshot_date=…/run_….jsonl
```

**Streaming (stock, expéditions)** — dans un 2e terminal, qui reste ouvert :

```bash
make raw-ingest
make traffic                             # 3e terminal : du trafic pour avoir des événements
make mc-ls                               # raw/kafka/topic=…/event_date=…/part-….json (au bout d'1 minute)
```

## 4. raw → staging

```bash
make raw-to-staging                      # contrôles, doublons, quarantaine
make mc-ls                               # staging/orders/… et staging/quarantine/…
```

Les étapes suivantes (curated, consumption en Delta) auront leur commande `make` quand les jobs existeront.

## 5. Recommencer de zéro

```bash
make reset-all     # supprime aussi les volumes : MinIO vide, checkpoints Spark effacés
```

Ne supprimer que les checkpoints d'un job relance ce job depuis le début de Kafka : ses fichiers raw
déjà écrits seraient alors réécrits en double. On efface le lake et les checkpoints ensemble, jamais l'un sans l'autre.

## Ce qui n'est pas dans le dépôt

Tout ce qui a été fait à la main dans une console (utilisateurs ou droits MinIO, fichiers déposés avec
`make mc-up`, commandes `spark-submit` lancées à la main) n'existe que chez la personne qui l'a fait.
Pour avoir les mêmes règles, cela doit passer dans le dépôt (compose, Makefile, scripts).
