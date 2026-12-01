"""Client du service Commandes (compte technique du catalogue, D6)."""
from app.core.config import settings
from app.core.errors import gql_error
from app.services.upstream import call, error_message


def product_ordered(product_id: int) -> bool:
    """GET /orders/products/{product_id}/ordered : le produit figure-t-il dans au moins une commande ?

    Le catalogue ne lit jamais orders.order_items : il demande au service propriétaire des données.
    """
    r = call("GET", f"{settings.orders_url}/orders/products/{product_id}/ordered", idempotent=True, service="Commandes")
    if r.status_code == 200:
        return bool(r.json()["ordered"])
    raise gql_error("UPSTREAM_ERROR", f"Service Commandes : {error_message(r)}")
