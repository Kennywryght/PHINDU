"""Inventory API routes: locations, intake, transfers, movements.

All stock changes are written as StockMovement rows. Transfers are recorded
as a paired transfer_out + transfer_in linked by reference_id. Balances
(StockBalance) are derived from movements and kept in sync in the same
transaction — never edited directly by clients.

Unit cost is derived from intake data:
    unit_cost = total_cost / (pack_quantity * pack_size.base_quantity)
It is never accepted as client input.
"""

from datetime import datetime
from typing import Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_shop_id
from app.api.deps import require_role
from app.db.models.product import (
    InventoryLocation,
    Product,
    ProductPackSize,
    StockBalance,
    StockMovement,
)
from app.db.session import SessionLocal

router = APIRouter(prefix="/inventory", tags=["Inventory"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ── Schemas ───────────────────────────────────────────────────────


class LocationCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=50)
    is_default: bool = False


class LocationOut(BaseModel):
    id: str
    name: str
    is_default: bool


class IntakeRequest(BaseModel):
    """Record stock intake. Unit cost is derived, not entered."""

    product_id: str
    location_id: str
    pack_size_id: Optional[str] = None
    pack_quantity: float = Field(..., gt=0, description="Number of packs received")
    total_cost: float = Field(..., ge=0, description="Total order cost for this intake")
    note: Optional[str] = Field(None, max_length=500)


class IntakeResponse(BaseModel):
    movement_id: str
    product_id: str
    location_id: str
    quantity_base: float
    unit_cost: float
    total_cost: float
    new_balance: float


class TransferRequest(BaseModel):
    """Transfer stock between locations, optionally opening a pack."""

    product_id: str
    from_location_id: str
    to_location_id: str
    pack_size_id: Optional[str] = None
    pack_quantity: float = Field(..., gt=0)
    open_pack: bool = False
    note: Optional[str] = Field(None, max_length=500)


class TransferResponse(BaseModel):
    from_movement_id: str
    to_movement_id: str
    quantity_base: float
    from_balance_after: float
    to_balance_after: float


class MovementOut(BaseModel):
    id: str
    product_id: str
    location_id: str
    location_name: Optional[str] = None
    movement_type: str
    quantity: float
    reference_id: Optional[str] = None
    pack_size_id: Optional[str] = None
    pack_quantity: Optional[int] = None
    total_cost: Optional[float] = None
    sale_item_id: Optional[str] = None
    note: Optional[str] = None
    created_at: str


class BalanceOut(BaseModel):
    product_id: str
    location_id: str
    location_name: str
    quantity: float


# ── Internal helpers ──────────────────────────────────────────────


def _get_product(db: Session, product_id: str, shop_id: str) -> Product:
    product = (
        db.query(Product)
        .filter(Product.id == product_id, Product.shop_id == shop_id)
        .first()
    )
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    return product


def _get_location(db: Session, location_id: str, shop_id: str) -> InventoryLocation:
    loc = (
        db.query(InventoryLocation)
        .filter(
            InventoryLocation.id == location_id,
            InventoryLocation.shop_id == shop_id,
            InventoryLocation.is_deleted == False,
        )
        .first()
    )
    if not loc:
        raise HTTPException(status_code=404, detail="Inventory location not found")
    return loc


def _get_pack(db: Session, pack_size_id: str, product_id: str) -> ProductPackSize:
    pack = (
        db.query(ProductPackSize)
        .filter(
            ProductPackSize.id == pack_size_id,
            ProductPackSize.product_id == product_id,
        )
        .first()
    )
    if not pack:
        raise HTTPException(
            status_code=400,
            detail="pack_size_id does not belong to this product",
        )
    return pack


def _get_or_create_balance(
    db: Session, product_id: str, location_id: str
) -> StockBalance:
    bal = (
        db.query(StockBalance)
        .filter(
            StockBalance.product_id == product_id,
            StockBalance.location_id == location_id,
        )
        .first()
    )
    if not bal:
        bal = StockBalance(
            product_id=product_id, location_id=location_id, quantity=0
        )
        db.add(bal)
        db.flush()
    return bal


def _resolve_base_quantity(
    db: Session, product_id: str, pack_size_id: Optional[str], pack_quantity: float
) -> float:
    """Convert pack_quantity into base units. No pack_size_id = base units."""
    if pack_size_id is None:
        return pack_quantity
    pack = _get_pack(db, pack_size_id, product_id)
    return pack_quantity * pack.base_quantity


def _next_reference_id() -> str:
    return str(uuid.uuid4())


# ── Location endpoints ───────────────────────────────────────────


@router.get("/locations", response_model=list[LocationOut])
def list_locations(
    db: Session = Depends(get_db),
    shop_id: str = Depends(get_current_shop_id),
):
    rows = (
        db.query(InventoryLocation)
        .filter(
            InventoryLocation.shop_id == shop_id,
            InventoryLocation.is_deleted == False,
        )
        .order_by(InventoryLocation.is_default.desc(), InventoryLocation.name)
        .all()
    )
    return [
        LocationOut(id=r.id, name=r.name, is_default=bool(r.is_default))
        for r in rows
    ]


@router.post(
    "/locations",
    response_model=LocationOut,
    dependencies=[Depends(require_role("owner", "manager"))],
)
def create_location(
    payload: LocationCreate,
    db: Session = Depends(get_db),
    shop_id: str = Depends(get_current_shop_id),
):
    name = payload.name.strip()
    existing = (
        db.query(InventoryLocation)
        .filter(
            InventoryLocation.shop_id == shop_id,
            InventoryLocation.name == name,
        )
        .first()
    )
    if existing:
        raise HTTPException(
            status_code=400, detail=f"Location '{name}' already exists"
        )

    loc = InventoryLocation(
        shop_id=shop_id,
        name=name,
        is_default=payload.is_default,
        is_deleted=False,
    )
    db.add(loc)
    db.commit()
    db.refresh(loc)
    return LocationOut(id=loc.id, name=loc.name, is_default=bool(loc.is_default))


# ── Intake ───────────────────────────────────────────────────────


@router.post(
    "/intake",
    response_model=IntakeResponse,
    dependencies=[Depends(require_role("owner", "manager"))],
)
def record_intake(
    payload: IntakeRequest,
    db: Session = Depends(get_db),
    shop_id: str = Depends(get_current_shop_id),
):
    """Record stock arriving at a location. Derives unit cost from total cost."""
    product = _get_product(db, payload.product_id, shop_id)
    _get_location(db, payload.location_id, shop_id)

    # Resolve base quantity and per-pack base unit count
    if payload.pack_size_id is not None:
        pack = _get_pack(db, payload.pack_size_id, product.id)
        base_per_pack = pack.base_quantity
    else:
        base_per_pack = 1

    quantity_base = payload.pack_quantity * base_per_pack
    denom = quantity_base  # == pack_quantity * base_per_pack
    if denom <= 0:
        raise HTTPException(status_code=400, detail="Quantity must be positive")

    unit_cost = payload.total_cost / denom

    bal = _get_or_create_balance(db, product.id, payload.location_id)
    bal.quantity = (bal.quantity or 0) + quantity_base

    movement = StockMovement(
        product_id=product.id,
        location_id=payload.location_id,
        movement_type="intake",
        quantity=quantity_base,
        pack_size_id=payload.pack_size_id,
        pack_quantity=int(payload.pack_quantity)
        if float(payload.pack_quantity).is_integer()
        else None,
        total_cost=payload.total_cost,
        note=payload.note,
        created_at=datetime.utcnow(),
    )
    db.add(movement)

    # Keep legacy stock_qty in sync so existing endpoints/reports still work.
    product.stock_qty = (product.stock_qty or 0) + quantity_base

    db.commit()
    db.refresh(movement)
    db.refresh(bal)

    return IntakeResponse(
        movement_id=movement.id,
        product_id=product.id,
        location_id=payload.location_id,
        quantity_base=quantity_base,
        unit_cost=round(unit_cost, 4),
        total_cost=payload.total_cost,
        new_balance=bal.quantity,
    )


# ── Transfer ────────────────────────────────────────────────────


@router.post(
    "/transfer",
    response_model=TransferResponse,
    dependencies=[Depends(require_role("owner", "manager"))],
)
def transfer_stock(
    payload: TransferRequest,
    db: Session = Depends(get_db),
    shop_id: str = Depends(get_current_shop_id),
):
    """Move stock between locations, optionally opening a pack on arrival.

    The source is always debited in base units. The destination receives the
    same base-unit quantity. `open_pack=True` is a semantic flag recorded in
    the audit note — the arithmetic is identical (a carton of 12 opened on
    arrival is still 12 base units), but it lets the UI/log distinguish
    "moved a carton" from "moved 12 pieces and opened the carton".
    """
    product = _get_product(db, payload.product_id, shop_id)
    src = _get_location(db, payload.from_location_id, shop_id)
    dst = _get_location(db, payload.to_location_id, shop_id)

    if src.id == dst.id:
        raise HTTPException(
            status_code=400,
            detail="from_location_id and to_location_id must differ",
        )

    quantity_base = _resolve_base_quantity(
        db, product.id, payload.pack_size_id, payload.pack_quantity
    )
    if quantity_base <= 0:
        raise HTTPException(status_code=400, detail="Quantity must be positive")

    # Insufficient stock check (source balance must cover the transfer)
    src_bal = _get_or_create_balance(db, product.id, src.id)
    if (src_bal.quantity or 0) < quantity_base:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Insufficient stock at '{src.name}': have "
                f"{src_bal.quantity or 0}, need {quantity_base}"
            ),
        )

    dst_bal = _get_or_create_balance(db, product.id, dst.id)

    ref = _next_reference_id()

    out_mv = StockMovement(
        product_id=product.id,
        location_id=src.id,
        movement_type="transfer_out",
        quantity=-quantity_base,
        reference_id=ref,
        pack_size_id=payload.pack_size_id,
        pack_quantity=int(payload.pack_quantity)
        if float(payload.pack_quantity).is_integer()
        else None,
        note=payload.note,
        created_at=datetime.utcnow(),
    )
    in_mv = StockMovement(
        product_id=product.id,
        location_id=dst.id,
        movement_type="transfer_in",
        quantity=quantity_base,
        reference_id=ref,
        pack_size_id=payload.pack_size_id,
        pack_quantity=int(payload.pack_quantity)
        if float(payload.pack_quantity).is_integer()
        else None,
        note=(
            f"open_pack: {payload.note}"
            if payload.open_pack and payload.note
            else (
                "open_pack"
                if payload.open_pack
                else payload.note
            )
        ),
        created_at=datetime.utcnow(),
    )
    db.add(out_mv)
    db.add(in_mv)

    src_bal.quantity = (src_bal.quantity or 0) - quantity_base
    dst_bal.quantity = (dst_bal.quantity or 0) + quantity_base

    db.commit()
    db.refresh(out_mv)
    db.refresh(in_mv)
    db.refresh(src_bal)
    db.refresh(dst_bal)

    return TransferResponse(
        from_movement_id=out_mv.id,
        to_movement_id=in_mv.id,
        quantity_base=quantity_base,
        from_balance_after=src_bal.quantity,
        to_balance_after=dst_bal.quantity,
    )


# ── Balances ────────────────────────────────────────────────────


@router.get("/balances", response_model=list[BalanceOut])
def list_balances(
    product_id: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    shop_id: str = Depends(get_current_shop_id),
):
    q = (
        db.query(StockBalance, InventoryLocation)
        .join(
            InventoryLocation,
            InventoryLocation.id == StockBalance.location_id,
        )
        .filter(
            InventoryLocation.shop_id == shop_id,
            InventoryLocation.is_deleted == False,
        )
    )
    if product_id:
        q = q.filter(StockBalance.product_id == product_id)

    rows = q.all()
    return [
        BalanceOut(
            product_id=bal.product_id,
            location_id=loc.id,
            location_name=loc.name,
            quantity=bal.quantity or 0,
        )
        for bal, loc in rows
    ]


# ── Movement history ────────────────────────────────────────────


@router.get("/movements", response_model=list[MovementOut])
def list_movements(
    product_id: Optional[str] = Query(None),
    location_id: Optional[str] = Query(None),
    movement_type: Optional[str] = Query(
        None,
        description='Filter: intake | transfer_out | transfer_in | pack_open | sale | adjustment',
    ),
    reference_id: Optional[str] = Query(
        None, description="Fetch both legs of a transfer by reference_id"
    ),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    shop_id: str = Depends(get_current_shop_id),
):
    q = (
        db.query(StockMovement, InventoryLocation)
        .join(
            InventoryLocation,
            InventoryLocation.id == StockMovement.location_id,
        )
        .filter(InventoryLocation.shop_id == shop_id)
    )
    if product_id:
        q = q.filter(StockMovement.product_id == product_id)
    if location_id:
        q = q.filter(StockMovement.location_id == location_id)
    if movement_type:
        q = q.filter(StockMovement.movement_type == movement_type)
    if reference_id:
        q = q.filter(StockMovement.reference_id == reference_id)

    rows = (
        q.order_by(StockMovement.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )

    return [
        MovementOut(
            id=mv.id,
            product_id=mv.product_id,
            location_id=mv.location_id,
            location_name=loc.name,
            movement_type=mv.movement_type,
            quantity=mv.quantity,
            reference_id=mv.reference_id,
            pack_size_id=mv.pack_size_id,
            pack_quantity=mv.pack_quantity,
            total_cost=mv.total_cost,
            sale_item_id=mv.sale_item_id,
            note=mv.note,
            created_at=mv.created_at.isoformat() if mv.created_at else "",
        )
        for mv, loc in rows
    ]
