"""Routes du service Stock — contrat : contracts/inventory.openapi.yaml (monté sous /v1)."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app.core.audit import audit
from app.core.security import require_roles
from app.repositories.stock import StockRepository
from app.schemas.stock import (
    OrderRef, ReleaseRequest, ReservationResult, ReserveRequest,
    Shipment, ShipmentCreate, ShipmentPage, ShipmentStatus, ShipmentStatusUpdate,
    StockCreate, StockItem, StockSummary, StockUpdate, Warehouse,WarehouseName
)

router = APIRouter()
repo = StockRepository()

SERVICE = Depends(require_roles("service_account", "admin"))                                    # Saga, catalogue
READ = Depends(require_roles("admin", "logistics", "analyst", "catalog_manager", "service_account"))  # lire le stock
UPDATE = Depends(require_roles("admin", "logistics", "service_account"))                        # créer ou ajuster une ligne de stock
WAREHOUSES = Depends(require_roles("admin", "logistics", "analyst"))                            # GET /warehouses
SHIPMENTS_READ = Depends(require_roles("admin", "logistics", "analyst"))
LOGISTICS = Depends(require_roles("admin", "logistics"))                                        # faire avancer une expédition
SHIPMENT_CREATE = Depends(require_roles("admin", "logistics", "service_account"))               # orders-service, au passage en preparing
WAREHOUSE_NAMES = Depends(require_roles("admin", "logistics", "analyst", "catalog_manager"))    # id + nom seulement

# - STOCK
@router.post("/stock", status_code=201, response_model=StockItem)
def create_stock(body: StockCreate, claims: dict = UPDATE):
    item = repo.create_initial_stock(body.product_id, body.warehouse_id, body.quantity)
    audit(claims, "createStock", f"produit#{body.product_id}/entrepôt#{body.warehouse_id}", f"quantité={body.quantity}")
    return item


@router.get("/stock", response_model=list[StockSummary], dependencies=[READ])
def get_stocks(product_ids: str = Query(..., description="Identifiants séparés par des virgules, 200 maximum",
                                        examples=["1,2,3"])):
    try:
        ids = [int(x) for x in product_ids.split(",") if x.strip()]
    except ValueError:
        raise HTTPException(400, "product_ids : entiers séparés par des virgules")
    if not 1 <= len(ids) <= 200:
        raise HTTPException(400, "product_ids : entre 1 et 200 identifiants")
    return repo.get_stock_summaries(ids)


@router.get("/stock/low", response_model=list[StockSummary], dependencies=[READ])
def get_low_stock(threshold: int = Query(10, ge=0), limit: int = Query(20, ge=1, le=200)):
    return repo.get_low_stock(threshold, limit)

@router.get("/stock/{product_id}", response_model=StockSummary, dependencies=[READ])
def get_stock(product_id: int):
    return repo.get_stock_summary(product_id)


@router.get("/stock/{product_id}/warehouses/{warehouse_id}", response_model=StockItem, dependencies=[READ])
def get_stock_in_warehouse(product_id: int, warehouse_id: int):
    return repo.get_stock_item(product_id, warehouse_id)

@router.delete("/stock/{product_id}", status_code=204, response_class=Response)
def delete_stock(product_id: int, claims: dict = SERVICE):
    """Suppression d'un produit au catalogue : son stock disparaît de tous les entrepôts (idempotent)."""
    repo.delete_product_stock(product_id)
    audit(claims, "deleteStock", f"produit#{product_id}", "tous les entrepôts")
    return Response(status_code=204)


@router.put("/stock/{product_id}/warehouses/{warehouse_id}", response_model=StockItem)
def set_stock_in_warehouse(product_id: int, warehouse_id: int, body: StockUpdate, claims: dict = UPDATE):
    try:
        before = repo.get_stock_item(product_id, warehouse_id)["quantity"]
    except Exception:            # ligne absente : le PUT la crée (ou répond 404, selon le dépôt)
        before = None
    item = repo.set_quantity(product_id, warehouse_id, body.quantity)
    audit(claims, "setStock", f"produit#{product_id}/entrepôt#{warehouse_id}", f"quantité: {before} → {body.quantity}")
    return item

# - RÉSERVATIONS (Saga)
@router.post("/stock/reserve", status_code=201, response_model=ReservationResult, dependencies=[SERVICE])
def reserve_stock(body: ReserveRequest):
    items = [(i.product_id, i.quantity) for i in body.items]
    return {"order_id": body.order_id, "reservations": repo.reserve_stock(body.order_id, items)}


@router.post("/stock/commit", response_model=ReservationResult, dependencies=[SERVICE])
def commit_stock(body: OrderRef):
    return {"order_id": body.order_id, "reservations": repo.commit_reservations(body.order_id)}


@router.post("/stock/release", response_model=ReservationResult, dependencies=[SERVICE])
def release_stock(body: ReleaseRequest):
    return {"order_id": body.order_id, "reservations": repo.release_stock(body.order_id, body.product_id)}

@router.get("/warehouses/names", response_model=list[WarehouseName], dependencies=[WAREHOUSE_NAMES])
def get_warehouse_names():
    """Id et nom seulement (formulaire catalogue) : le remplissage reste réservé à GET /warehouses."""
    return repo.get_warehouse_names()


# - ENTREPÔTS
@router.get("/warehouses", response_model=list[Warehouse], dependencies=[WAREHOUSES])
def get_warehouses():
    return repo.get_warehouses()


# - EXPÉDITIONS
@router.get("/shipments", response_model=ShipmentPage, dependencies=[SHIPMENTS_READ])
def get_shipments(
    warehouse_id: Optional[int] = None,
    status: Optional[ShipmentStatus] = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    return repo.get_shipments(warehouse_id, status, limit, offset)


@router.post("/shipments", status_code=201, response_model=Shipment)
def create_shipment(body: ShipmentCreate, claims: dict = SHIPMENT_CREATE):
    shipment = repo.create_shipment(body.order_id, body.warehouse_id)
    audit(claims, "createShipment", f"expédition#{shipment['id']}", f"commande#{body.order_id}, entrepôt#{shipment['warehouse_id']}")
    return shipment


@router.patch("/shipments/{shipment_id}/status", response_model=Shipment)
def update_shipment_status(shipment_id: int, body: ShipmentStatusUpdate, claims: dict = LOGISTICS):
    shipment = repo.update_shipment_status(shipment_id, body.status)
    audit(claims, "updateShipmentStatus", f"expédition#{shipment_id}", f"statut → {shipment['status']}")
    return shipment