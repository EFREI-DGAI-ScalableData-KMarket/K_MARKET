# Recette : services, boutique client, observabilité (patchs 01 à 10 du 30/11/2026)

Branche `feat/services-ui-fin`. À dérouler dans le Codespace, **dans l'ordre** : chaque bloc suppose le précédent réussi.
Cocher au fur et à mesure ; noter l'erreur exacte en cas d'échec.

## 0. Préparation

- [ ] Codespace en **4-core** si on enchaîne sur le volet 4 ; 2-core suffit pour cette recette.
- [ ] `git fetch && git switch feat/services-ui-fin && git log --oneline -11` : les 10 commits au-dessus de `develop`.
- [ ] Après redémarrage du Codespace : `make fix-net`.
- [ ] Mot de passe de démo dans le shell :
  `export DEMO_PASSWORD="$(grep -E '^DEMO_PASSWORD=' .env | cut -d= -f2-)"`

## 1. Compilation et tests Java (patchs 01, 05, 07, 09 : rien n'a été compilé avant)

- [ ] `cd services/orders-service && ./mvnw -B -ntp test && cd -`
  (unitaires + `*IntegrationTest` avec Testcontainers ; attendu : tous verts, dont les tests `listOrders_*` et `productOrdered_*`)
- [ ] `cd services/payment-service && ./mvnw -B -ntp test && cd -`
- [ ] `cd services/auth-service && ./mvnw -B -ntp test && cd -`
- [ ] Si un échec vient d'une dépendance (`spring-boot-starter-opentelemetry`, `micrometer-registry-prometheus`) ou d'une propriété inconnue : copier le message exact.

## 2. Pile et tests d'intégration Python

- [ ] `docker compose up -d --build` puis `docker builder prune -f`
- [ ] `docker compose ps` : orders-service, auth-service, payment-service, catalog-service, stock-service, dashboard-service, gateway, prometheus, grafana, jaeger en `running`
- [ ] `docker compose logs --tail 50 orders-service auth-service payment-service` : pas d'erreur au démarrage, pas d'erreur d'export OTLP en boucle
- [ ] `make test-stock` (attendu : 3 nouveaux tests `test_delete_stock*` verts)
- [ ] `make test-catalog` (attendu : `test_delete_product_*` verts, **pas ignorés** puisque orders tourne)
- [ ] `make test-dashboard`
- [ ] Workflow CI : `docker run --rm -v "$PWD:/repo" -w /repo rhysd/actionlint:latest` (aucune erreur)

## 3. Back-office : onglet Commandes (patch 01)

- [ ] Connexion `admin@market.test` sur `/gestion` → onglet Commandes : **toutes** les commandes du seed s'affichent (avant le correctif : liste vide)
- [ ] Filtre client : seules les commandes de ce client
- [ ] `catalog@market.test` : onglet Commandes grisé ; appel direct à `GET /v1/orders` → 403

## 4. Boutique client (patchs 02, 03, 04)

Connexion
- [ ] `/panier` sans être connecté → bouton « Se connecter pour commander » → `/connexion?next=%2Fpanier`
- [ ] Connexion `client1@market.test` → retour sur `/panier`, email dans l'en-tête, lien « Mes commandes »
- [ ] Recharger la page (F5) : toujours connecté
- [ ] Connexion boutique avec `admin@market.test` → message « compte de l'équipe », pas de connexion
- [ ] `/connexion?next=//exemple.com` puis connexion client → arrive sur `/`, pas sur un autre site
- [ ] En-tête sur écran étroit (DevTools, 375 px) : rien ne déborde

Commande (saga)
- [ ] Panier < 200 € → « Commander et payer » → écran « Merci », commande **payée**, panier vidé
- [ ] Panier > 200 € → message « Paiement refusé… remis en stock » ; panier **gardé** ; le stock du produit est revenu à sa valeur (onglet Catalogue ou `GET /v1/stock/{id}`)
- [ ] Quantité supérieure au stock (stock d'un produit mis à 1 dans **chaque** entrepôt, puis commander 2 : la réservation prend un seul entrepôt) → « Stock insuffisant », rien de débité
- [ ] Double clic rapide sur « Commander » : **une seule** commande créée (onglet Commandes)
- [ ] `docker compose stop payment-service`, commander → message « réessayez » (502) ; `docker compose start payment-service`, cliquer « Réessayer » → **même** commande, payée (même n°, pas de doublon)

Mes commandes
- [ ] `/mes-commandes` : seulement les commandes de client1, la plus récente en premier
- [ ] Détail : frise Payée → Préparation → Expédiée → Livrée, articles, total
- [ ] Back-office (logistics) : passer la commande en préparation → le client la voit « En préparation » (≤ 30 s)
- [ ] `/mes-commandes/<n° d'une commande de client2>` connecté en client1 → « Commande introuvable » (404)
- [ ] Une commande refusée pour stock affiche « Stock insuffisant… aucun paiement n'a été tenté » (et plus « Paiement refusé »)
- [ ] Déconnexion → `/mes-commandes` renvoie vers `/connexion`

## 5. Métriques Prometheus (patchs 05, 06)

- [ ] `curl -s localhost:8001/v1/actuator/prometheus | grep -E '^(resilience4j_circuitbreaker_state|http_server_requests_seconds_bucket)' | head`
  → des lignes pour les deux (si `resilience4j_*` absent : noter, la ligne « Circuits » de l'UI restera vide)
- [ ] `curl -s -o /dev/null -w '%{http_code}\n' localhost:8005/v1/actuator/prometheus` → 200
- [ ] `curl -s localhost:8000/v1/actuator/prometheus | head -c 200` → **pas** de métriques (la gateway envoie /v1/actuator vers l'UI, pas vers les services)
- [ ] http://localhost:9090/targets : `orders-service`, `auth-service`, `payment-service` UP
- [ ] http://localhost:9090/rules : groupe `kmarket-http` sans erreur d'évaluation
- [ ] Requête `job_status:http_requests:rate1m` dans Prometheus : des séries pour les services Python **et** Java, sans `handler="/metrics"` ni `/actuator`
- [ ] `docker compose stop auth-service` → alerte `ServiceDown` pour auth-service en < 15 s → `docker compose start auth-service`

## 6. Circuit breaker (C1.4) et onglet Observabilité (patch 08)

- [ ] Onglet Observabilité : lignes Commandes, Paiement, Auth, Tableau de bord avec débit, 5xx, 4xx, p95
- [ ] Sous Commandes : « Circuits : catalog fermé · payment fermé · stock fermé »
- [ ] `docker compose stop stock-service`, passer 5 à 6 commandes (boutique) → « stock ouvert » sous Commandes, alerte `CircuitOpen`, ligne Commandes « Dégradé », réponse immédiate (502 sans attendre le délai)
- [ ] `docker compose start stock-service` → circuit semi-ouvert puis fermé ; alerte éteinte en ≤ 30 s
- [ ] `GET /v1/actuator/circuitbreakers` sur orders (`curl -s localhost:8001/v1/actuator/circuitbreakers` avec un jeton admin) : noter la config du circuit `catalog` (vérifier si `recordException` personnalisé est bien appliqué, point soulevé pour Emmy)
- [ ] Grafana (http://localhost:3000, tableau « KMarket — Vue d'ensemble ») : 2e ligne de statuts (Commandes, Paiement, Auth, Tableau de bord), courbes avec les services Java, « Alertes actives » sur 2 lignes

## 7. Traces (patch 07)

- [ ] Passer une commande payée, puis Jaeger (http://localhost:16686) → service `orders-service` → la trace du `POST /orders`
- [ ] La trace contient plusieurs services : auth (jeton technique), catalog, stock, payment
- [ ] Pas de traces `/actuator/prometheus` toutes les 5 s dans la liste
- [ ] Services `auth-service` et `payment-service` présents dans la liste de Jaeger

## 8. Suppression d'un produit (patch 09)

- [ ] Back-office, catalog_manager : créer un produit avec stock initial → l'ouvrir → « Supprimer » → « Confirmer la suppression » → toast « supprimé, avec son stock » ; `GET /v1/stock/{id}` → 404
- [ ] Produit déjà commandé (ex. un produit de la commande de l'étape 4) → message orange « déjà commandé… archivez-le », produit intact
- [ ] `docker compose stop orders-service`, supprimer un produit neuf → « rien n'a été supprimé » ; produit et stock intacts → `docker compose start orders-service`
- [ ] Kafka lancé (`--profile stream`) : la suppression publie un `stock_changed` avec `reason: removal` (`make kafka-tail TOPIC=inventory.stock-changed`)

## 9. Avant la PR

- [ ] `git status` propre, aucun `.patch` dans le dépôt
- [ ] CI verte sur la branche (dont les nouvelles étapes Java)
- [ ] PR `feat/services-ui-fin` → `develop`, description : liste des 10 commits + résultats de cette recette
