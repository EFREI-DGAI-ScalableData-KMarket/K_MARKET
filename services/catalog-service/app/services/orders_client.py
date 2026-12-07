from app.core.config import settings
from app.core.errors import gql_error
from app.services.upstream import call, error_message


def product_ordered(product_id: int) -> bool:
    r = call("GET", f"{settings.orders_url}/orders/products/{product_id}/ordered", idempotent=True, service="Commandes")
    if r.status_code == 200:
        return bool(r.json()["ordered"])
    raise gql_error("UPSTREAM_ERROR", f"Service Commandes : {error_message(r)}")
