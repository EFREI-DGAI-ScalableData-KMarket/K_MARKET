"""Parcours complet, de bout en bout, à travers la gateway (comme l'écran) :

visiteur → catalogue sans jeton → connexion client → commande (saga : catalogue, stock, paiement) → rejeu de la
même commande (idempotence) → lecture par le client → refus pour un autre client, sans jeton et pour un rôle
interdit → passage en préparation par la logistique (création de l'expédition dans le service Stock).

Prérequis : pile lancée avec auth, catalog, stock, payment, orders et la gateway, seed terminé.
Lancement : make test-e2e. Variables : DEMO_PASSWORD (obligatoire), BASE_URL (défaut : la gateway).
"""
import os
import uuid

import httpx
import jwt
import pytest

BASE = os.getenv("BASE_URL", "http://localhost:8000/v1")
PASSWORD = os.environ["DEMO_PASSWORD"]
MAX_PRICE_CENTS = 15_000          # le service Paiement refuse au-delà de 200 € : on reste bien en dessous


@pytest.fixture(scope="module")
def api():
    with httpx.Client(base_url=BASE, timeout=20) as c:
        yield c


def login(api, email: str) -> dict:
    r = api.post("/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def subject(headers: dict) -> int:
    """Identifiant du client dans le jeton (sub) : lu sans vérifier la signature, c'est la gateway qui vérifie."""
    token = headers["Authorization"].removeprefix("Bearer ")
    return int(jwt.decode(token, options={"verify_signature": False})["sub"])


def order_body(customer_id: int, product_id: int) -> dict:
    return {"customer_id": customer_id, "items": [{"product_id": product_id, "quantity": 1}]}


@pytest.fixture(scope="module")
def paid_order(api):
    """Commande payée par client1 : on essaie les produits les moins chers jusqu'à trouver du stock (422 sinon)."""
    r = api.post("/catalog", json={"query": "{ products(limit: 100) { items { product_id price_cents } } }"})
    assert r.status_code == 200, r.text                                  # catalogue lisible sans jeton
    products = sorted((p for p in r.json()["data"]["products"]["items"] if p["price_cents"] <= MAX_PRICE_CENTS),
                      key=lambda p: p["price_cents"])
    assert products, "aucun produit actif sous 150 € dans le catalogue"

    client = login(api, "client1@market.test")
    customer_id = subject(client)
    for p in products[:20]:
        key = str(uuid.uuid4())
        body = order_body(customer_id, p["product_id"])
        r = api.post("/orders", headers={**client, "Idempotency-Key": key}, json=body)
        if r.status_code == 422:                                         # stock insuffisant : produit suivant
            continue
        assert r.status_code == 201, r.text
        return {"order": r.json(), "key": key, "body": body, "client": client, "price": p["price_cents"]}
    pytest.fail("aucun des 20 produits les moins chers n'a de stock")


def test_commande_payee(paid_order):
    order = paid_order["order"]
    assert order["status"] == "paid"
    assert order["total_cents"] == paid_order["price"]                   # prix fixé par le serveur (Catalogue)


def test_rejeu_meme_cle_meme_commande(api, paid_order):
    r = api.post("/orders", headers={**paid_order["client"], "Idempotency-Key": paid_order["key"]}, json=paid_order["body"])
    assert r.status_code in (200, 201), r.text
    assert r.json()["id"] == paid_order["order"]["id"]                   # pas de seconde commande ni de seconde réservation


def test_le_client_lit_sa_commande(api, paid_order):
    order_id = paid_order["order"]["id"]
    r = api.get(f"/orders/{order_id}", headers=paid_order["client"])
    assert r.status_code == 200, r.text
    assert r.json()["status"] in ("paid", "preparing")


def test_un_autre_client_ne_la_voit_pas(api, paid_order):
    other = login(api, "client2@market.test")
    r = api.get(f"/orders/{paid_order['order']['id']}", headers=other)
    assert r.status_code in (403, 404), r.text


def test_sans_jeton_401(api, paid_order):
    r = api.post("/orders", headers={"Idempotency-Key": str(uuid.uuid4())}, json=paid_order["body"])
    assert r.status_code == 401


def test_analyst_ne_peut_pas_commander_403(api, paid_order):
    analyst = login(api, "analyst@market.test")
    r = api.post("/orders", headers={**analyst, "Idempotency-Key": str(uuid.uuid4())}, json=paid_order["body"])
    assert r.status_code == 403, r.text


def test_la_logistique_prepare_la_commande(api, paid_order):
    logistics = login(api, "logistics@market.test")
    order_id = paid_order["order"]["id"]
    r = api.patch(f"/orders/{order_id}/status", headers=logistics, json={"status": "preparing"})
    assert r.status_code == 200, r.text                                  # 503 si l'expédition n'a pas pu être créée
    assert r.json()["status"] == "preparing"
    r = api.get(f"/orders/{order_id}", headers=paid_order["client"])
    assert r.json()["status"] == "preparing"                             # le client suit sa commande
