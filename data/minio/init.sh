#!/bin/sh
# Bucket du lake et comptes à moindre privilège ; root ne sert plus qu'à cette initialisation.
# Relancé à chaque démarrage : chaque commande est sans effet si c'est déjà fait.
set -eu

mc mb --ignore-existing "local/$LAKE_BUCKET"

for p in lake-rw lake-read raw-orders raw-catalog raw-inventory; do
  sed "s/__BUCKET__/$LAKE_BUCKET/g" "/init/policies/$p.json" > "/tmp/$p.json"
  mc admin policy create local "$p" "/tmp/$p.json"
done

account() {   # identifiant, secret, politique
  mc admin user add local "$1" "$2"
  mc admin policy attach local "$3" --user "$1" || true   # déjà attachée : rien à faire
}
account spark-lake       "$MINIO_SPARK_SECRET"          lake-rw
account dashboard-reader "$MINIO_DASHBOARD_SECRET"      lake-read
account orders-export    "$MINIO_ORDERS_EXPORT_SECRET"  raw-orders
account catalog-export   "$MINIO_CATALOG_EXPORT_SECRET" raw-catalog
account stock-export     "$MINIO_STOCK_EXPORT_SECRET"   raw-inventory
