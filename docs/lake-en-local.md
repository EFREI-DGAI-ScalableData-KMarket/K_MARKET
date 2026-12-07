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
| `PSEUDONYMIZATION_SECRET` | une valeur au hasard, gardée ensuite | sert à remplacer l'email du client par un code en staging ; si elle change, les codes changent |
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

**Streaming (stock, expéditions)** — le conteneur `spark-raw-ingest`, démarré par `make up-all`, tourne en arrière-plan :

```bash
make status                              # spark-raw-ingest doit être « Up »
make traffic-start SALES=1               # du trafic en arrière-plan pour avoir des événements (make traffic-stop)
make mc-ls                               # raw/kafka/topic=…/event_date=…/part-….json (au bout d'1 minute)
make jobs-logs                           # en cas de doute : journaux des jobs (Ctrl+C n'arrête que l'affichage)
```

**Entrepôts (nom, capacité)** — exportés par stock-service au démarrage puis chaque nuit à 2 h UTC ;
tout de suite : `make lake-export-warehouses` (→ `raw/inventory/warehouses/…`).

## 4. raw → staging → curated → consumption (Delta)

Le conteneur `lake-scheduler` (démarré par `make up-all`) lance le pipeline toutes les 10 minutes.
Pour le lancer tout de suite :

```bash
make lake-run        # raw → staging (contrôles, doublons, email remplacé, quarantaine) → curated → consumption → logistique → catalogue
make lake-verify     # contenu des 4 zones
make lake-history    # versions Delta et lecture d'une version passée (démo time travel)
```

Chaque étape existe aussi seule : `make lake-raw-to-staging`, `lake-staging-to-curated`,
`lake-curated-to-consumption`, `lake-logistics`, `lake-catalog`. Le détail des zones et des règles : `data-pipeline/README.md`.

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
