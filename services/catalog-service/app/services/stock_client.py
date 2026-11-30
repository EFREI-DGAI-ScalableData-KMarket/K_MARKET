"""Client du service Stock (compte technique du catalogue, D6) : création et suppression du stock d'un produit."""
from app.core.config import settings
from app.core.errors import gql_error
from app.services.upstream import call, error_message


def create_stock(product_id: int, warehouse_id: int, quantity: int) -> None:
    """POST /stock (stock initial). Non idempotent : rejoué seulement si la requête n'est jamais partie."""
    r = call("POST", f"{settings.stock_url}/stock", idempotent=False, service="Stock",
             json={"product_id": product_id, "warehouse_id": warehouse_id, "quantity": quantity})
    if r.status_code == 201:
        return
    code = {400: "VALIDATION_ERROR", 404: "NOT_FOUND", 409: "CONFLICT"}.get(r.status_code, "UPSTREAM_ERROR")
    raise gql_error(code, f"Service Stock : {error_message(r)}")


def delete_stock(product_id: int) -> None:
    """DELETE /stock/{product_id} : le stock du produit disparaît de tous les entrepôts (idempotent)."""
    r = call("DELETE", f"{settings.stock_url}/stock/{product_id}", idempotent=True, service="Stock")
    if r.status_code == 204:
        return
    code = "CONFLICT" if r.status_code == 409 else "UPSTREAM_ERROR"
    raise gql_error(code, f"Service Stock : {error_message(r)}")
