# Appels vers Stock et Commandes avec le compte technique : 5 s par tentative, 3 tentatives, puis UPSTREAM_ERROR.
import time

import httpx

from app.core.config import settings
from app.core.errors import gql_error

ATTEMPTS = 3
BACKOFF_S = 0.2
TIMEOUT_S = 5
RETRYABLE_STATUS = {502, 503, 504}

_token: dict = {"value": None, "expires_at": 0.0}


def _send(method: str, url: str, *, idempotent: bool, **kwargs) -> httpx.Response:
    for attempt in range(1, ATTEMPTS + 1):
        try:
            r = httpx.request(method, url, timeout=TIMEOUT_S, **kwargs)
        except (httpx.ConnectError, httpx.ConnectTimeout):
            if attempt == ATTEMPTS:
                raise
        except httpx.TransportError:
            if not idempotent or attempt == ATTEMPTS:
                raise
        else:
            if not (idempotent and r.status_code in RETRYABLE_STATUS and attempt < ATTEMPTS):
                return r
        time.sleep(BACKOFF_S * 2 ** (attempt - 1))
    raise AssertionError("inatteignable")


def service_token() -> str:
    if _token["value"] and time.time() < _token["expires_at"] - 30:
        return _token["value"]
    if not settings.auth_url:
        raise gql_error("UPSTREAM_ERROR", "auth-api non configurée (AUTH_URL vide) : appel inter-services impossible")
    if not settings.catalog_api_key:
        raise gql_error("UPSTREAM_ERROR", "CATALOG_API_KEY non configurée : appel inter-services impossible")
    try:
        # Échanger la clé ne crée rien : idempotent.
        r = _send("POST", f"{settings.auth_url}/auth/token", idempotent=True,
                  headers={"X-API-Key": settings.catalog_api_key})
        r.raise_for_status()
    except httpx.HTTPError as e:
        raise gql_error("UPSTREAM_ERROR", f"auth-api indisponible ou clé refusée : {e}")
    body = r.json()
    _token.update(value=body["access_token"], expires_at=time.time() + body.get("expires_in", 900))
    return _token["value"]


def call(method: str, url: str, *, idempotent: bool, service: str, **kwargs) -> httpx.Response:
    headers = {**kwargs.pop("headers", {}), "Authorization": f"Bearer {service_token()}"}
    try:
        return _send(method, url, idempotent=idempotent, headers=headers, **kwargs)
    except httpx.HTTPError as e:
        raise gql_error("UPSTREAM_ERROR", f"Service {service} injoignable : {e}")


def error_message(r: httpx.Response) -> str:
    if r.headers.get("content-type", "").startswith("application/json"):
        return r.json().get("message", r.text)
    return r.text
