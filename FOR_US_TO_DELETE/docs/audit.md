# Journal d'audit

Le sujet demande, pour le rôle admin : « Rien n'est interdit, mais chaque action est tracée dans les logs ».
Chaque **écriture réussie**, quel que soit le rôle, laisse une ligne `AUDIT` dans les logs du service qui l'a faite.
Les **refus** (401 / 403) sont journalisés à part (`refus …`).

```
AUDIT user=<sub du jeton> roles=<rôles du jeton> action=<action> cible=<objet> détails=<ce qui a changé>
```

L'auteur vient du jeton JWT vérifié par le service : il ne peut pas être choisi par l'appelant.

| Service | Actions tracées | Voir |
|---|---|---|
| catalog-service | `createProduct`, `updateProduct` (ancienne → nouvelle valeur), `archiveProduct`, `reactivateProduct`, `deleteProduct` | `docker compose logs catalog-service \| grep AUDIT` |
| stock-service | `createStock`, `setStock` (ancienne → nouvelle quantité), `deleteStock`, `createShipment`, `updateShipmentStatus` | `docker compose logs stock-service \| grep AUDIT` |
| orders-service | `createOrder`, `updateOrderStatus`, `reconcileOrder` (réconciliation, `user=system`) | `docker compose logs orders-service \| grep AUDIT` |
| auth-service | `createUser`, `createApiKey`, `revokeApiKey` | `docker compose logs auth-service \| grep AUDIT` |

Les étapes de la saga côté stock (réserver, confirmer, libérer, par le compte technique d'orders-service) ne sont pas
répétées : chaque commande les laisse déjà dans `inventory.reservations` et dans les événements Kafka.

Limite assumée : le journal est dans les logs des conteneurs (pas d'écran « activité récente », pas de copie dans le
lake). Évolution possible : publier ces événements dans l'outbox de chaque service, puis Kafka et une table lue par
l'interface.
