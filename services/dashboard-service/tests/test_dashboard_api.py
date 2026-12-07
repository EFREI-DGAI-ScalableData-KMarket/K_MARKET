"""Tests d'intégration du service Dashboard (contrat : contracts/dashboard.openapi.yaml).

Prérequis : pile lancée et migration analytics appliquée. Lancement : make test-dashboard.
Variables : JWT_SECRET (obligatoire), DASHBOARD_URL, DASHBOARD_DIRECT_URL.
"""
import os
import time

import httpx
import jwt
import pytest

URL = os.getenv("DASHBOARD_URL", "http://localhost:8000/v1/dashboard/summary")   # via la gateway
DIRECT = os.getenv("DASHBOARD_DIRECT_URL", "http://localhost:8006")               # service en direct
SECRET = os.environ["JWT_SECRET"]


def token(*roles: str, expires_in: int = 600) -> dict:
    claims = {"iss": "kmarket-auth", "sub": "tests", "roles": list(roles), "exp": int(time.time()) + expires_in}
    return {"Authorization": "Bearer " + jwt.encode(claims, SECRET, algorithm="HS256")}


def test_health():
    r = httpx.get(f"{DIRECT}/v1/health", timeout=5)
    assert r.status_code == 200 and r.json() == {"status": "ok", "version": "v1"}


def test_sans_jeton_ou_jeton_expire_401():
    assert httpx.get(URL, timeout=5).status_code == 401
    r = httpx.get(URL, headers=token("admin", expires_in=-10), timeout=5)
    assert r.status_code == 401 and r.json()["code"] == "UNAUTHORIZED"


@pytest.mark.parametrize("role", ["customer", "service_account"])
def test_roles_refuses_403(role):
    r = httpx.get(URL, headers=token(role), timeout=5)
    assert r.status_code == 403 and r.json()["code"] == "FORBIDDEN"


@pytest.mark.parametrize("role", ["admin", "catalog_manager", "analyst", "logistics"])
def test_roles_autorises_et_forme_de_la_reponse(role):
    r = httpx.get(URL, headers=token(role), timeout=5)
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"data_as_of", "stream_alive_at", "today", "hourly", "stock_alerts", "activity_alerts",
                         "warehouses", "comparison"}
    assert set(body["today"]) == {"orders", "orders_paid", "revenue_cents", "average_basket_cents", "payments_failed"}


def test_panier_moyen_et_alertes_coherents():
    body = httpx.get(URL, headers=token("analyst"), timeout=5).json()
    t = body["today"]
    if t["orders_paid"]:
        assert t["average_basket_cents"] == round(t["revenue_cents"] / t["orders_paid"])
    minutes = [a["minutes_left"] for a in body["stock_alerts"]]
    assert minutes == sorted(minutes)                                  # la plus urgente d'abord
    assert all((w["fill_rate"] > 0.9) == w["near_full"] for w in body["warehouses"])


def test_comparaison_avec_la_veille():
    """Lake absent (CI, profil « lake » non lancé) : 200 quand même, statut no_history, sans KPI."""
    c = httpx.get(URL, headers=token("analyst"), timeout=10).json()["comparison"]
    assert set(c) == {"status", "until", "history_as_of", "kpis"}
    assert c["status"] in {"ok", "too_early", "no_history"}
    if c["status"] == "ok":
        assert set(c["kpis"]) == {"orders", "orders_paid", "revenue_cents", "average_basket_cents", "payments_failed"}
        assert c["until"] is not None
    else:
        assert c["kpis"] is None and c["until"] is None


KPI_URL = URL.rsplit("/summary", 1)[0] + "/kpi"
LOGISTICS_URL = URL.rsplit("/summary", 1)[0] + "/logistics"


@pytest.mark.parametrize("name, unit", [("orders", "count"), ("revenue_cents", "cents"), ("average_basket_cents", "cents")])
def test_detail_d_un_kpi(name, unit):
    r = httpx.get(f"{KPI_URL}/{name}", headers=token("catalog_manager"), timeout=10)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["kpi"] == name and body["unit"] == unit
    assert body["history_status"] in {"ok", "no_history"}
    assert [h["hour"] for h in body["hours"]] == list(range(24))
    if body["history_status"] == "no_history":
        assert all(h["yesterday"] is None for h in body["hours"])


def test_detail_kpi_inconnu_400_et_roles():
    r = httpx.get(f"{KPI_URL}/marge", headers=token("admin"), timeout=5)
    assert r.status_code == 400 and r.json()["code"] == "BAD_REQUEST"
    assert httpx.get(f"{KPI_URL}/orders", headers=token("customer"), timeout=5).status_code == 403
    assert httpx.get(f"{KPI_URL}/orders", timeout=5).status_code == 401


@pytest.mark.parametrize("role", ["admin", "analyst", "logistics"])
def test_logistique_roles_et_forme(role):
    """Onglet Logistique (état courant du flux, historique du lake) : no_data si ni l'un ni l'autre (jamais 500)."""
    r = httpx.get(LOGISTICS_URL, headers=token(role), timeout=10)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] in ("ok", "no_data") and body["near_full_threshold"] == 0.9
    assert set(body) == {"status", "fill_source", "live_as_of", "data_as_of", "near_full_threshold",
                         "warehouses", "history"}
    assert body["fill_source"] in (("stream", "lake") if body["status"] == "ok" else (None,))
    for w in body["warehouses"]:
        assert w["status"] == ("near_full" if w["fill_rate"] > 0.9 else "normal")


@pytest.mark.parametrize("role", ["catalog_manager", "customer", "service_account"])
def test_logistique_refusee_403(role):
    assert httpx.get(LOGISTICS_URL, headers=token(role), timeout=5).status_code == 403


@pytest.mark.parametrize("role", ["admin", "analyst"])
def test_catalogue_de_donnees(role):
    """Page « Données » : catalogue du lake ; unavailable sans lake (CI), jamais 500."""
    r = httpx.get(LOGISTICS_URL.replace("/logistics", "/data-catalog"), headers=token(role), timeout=10)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] in ("ok", "unavailable")
    if body["status"] == "unavailable":
        assert body["datasets"] == []
    for d in body["datasets"]:
        assert d["zone"] in ("raw", "staging", "curated", "consumption")


@pytest.mark.parametrize("role", ["catalog_manager", "logistics", "customer"])
def test_catalogue_de_donnees_refuse_403(role):
    assert httpx.get(LOGISTICS_URL.replace("/logistics", "/data-catalog"), headers=token(role), timeout=5).status_code == 403


def test_metriques_prometheus():
    r = httpx.get(f"{DIRECT}/metrics", timeout=5)
    assert r.status_code == 200 and "http_requests_total" in r.text