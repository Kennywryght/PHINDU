"""Product Pydantic schemas."""

from pydantic import BaseModel, Field, field_validator, model_validator


# ── Pack sizes ──────────────────────────────────────────────────


class PackSizeIn(BaseModel):
    """A pack conversion (e.g. 1 carton = 12 pieces)."""

    name: str = Field(..., min_length=1, max_length=50)
    base_quantity: int = Field(..., gt=0, description="Base units per pack")

    @field_validator("base_quantity")
    @classmethod
    def must_be_positive_int(cls, v: int) -> int:
        if v <= 0:
            raise ValueError("base_quantity must be a positive integer")
        return v


class PackSizeOut(BaseModel):
    id: str
    name: str
    base_quantity: int

    class Config:
        from_attributes = True


# ── Price tiers ─────────────────────────────────────────────────


class PriceTierIn(BaseModel):
    """A selling price at a tier, optionally bound to a pack size."""

    tier: str = Field(..., description='"retail" or "wholesale"')
    pack_size_id: str | None = None
    price: float = Field(..., ge=0)

    @field_validator("tier")
    @classmethod
    def valid_tier(cls, v: str) -> str:
        if v not in ("retail", "wholesale"):
            raise ValueError('tier must be "retail" or "wholesale"')
        return v


class PriceTierOut(BaseModel):
    id: str
    tier: str
    pack_size_id: str | None = None
    price: float

    class Config:
        from_attributes = True


# ── Location stock ──────────────────────────────────────────────


class LocationStockOut(BaseModel):
    """Stock of a product at one location, plus pack-level view."""

    location_id: str
    location_name: str
    quantity: float  # in base units


# ── Intake (create stock + derive unit cost) ────────────────────


class IntakeIn(BaseModel):
    """Record stock intake. Unit cost is derived, never entered.

    unit_cost = total_cost / (pack_quantity * pack_size.base_quantity)
    If pack_size_id is None, pack_quantity is treated as base units and
    base_quantity is 1.
    """

    location_id: str
    pack_size_id: str | None = None
    pack_quantity: float = Field(..., gt=0, description="Number of packs received")
    total_cost: float = Field(..., ge=0, description="Total order cost for this intake")
    note: str | None = None


class IntakeOut(BaseModel):
    movement_id: str
    quantity: float  # base units added
    unit_cost: float  # derived
    total_cost: float


# ── Transfers ───────────────────────────────────────────────────


class TransferIn(BaseModel):
    """Transfer stock between locations, optionally opening a pack.

    `pack_size_id` + `pack_quantity` describe what is being moved. If
    `open_pack` is true, the destination receives base-unit pieces while the
    source is debited in base units (the pack is "opened" on arrival).
    """

    product_id: str
    from_location_id: str
    to_location_id: str
    pack_size_id: str | None = None
    pack_quantity: float = Field(..., gt=0)
    open_pack: bool = False
    note: str | None = None

    @model_validator(mode="after")
    def locations_differ(self):
        if self.from_location_id == self.to_location_id:
            raise ValueError("from_location_id and to_location_id must differ")
        return self


class TransferOut(BaseModel):
    from_movement_id: str
    to_movement_id: str
    quantity_base: float  # base units moved
    from_balance_after: float
    to_balance_after: float


# ── Stock movements (audit) ─────────────────────────────────────


class StockMovementOut(BaseModel):
    id: str
    product_id: str
    location_id: str
    movement_type: str
    quantity: float
    reference_id: str | None = None
    pack_size_id: str | None = None
    pack_quantity: int | None = None
    total_cost: float | None = None
    sale_item_id: str | None = None
    note: str | None = None
    created_at: str

    class Config:
        from_attributes = True


# ── Product create / update (simplified entry) ──────────────────


class ProductCreate(BaseModel):
    """Schema for creating a new product.

    Simplified entry per the review: name/category/parent, pack quantity and
    total order cost (unit cost derived), then selling prices. The legacy
    `selling_price` / `purchase_price` / `stock_qty` fields are still accepted
    for backward compatibility but should not be relied on by new clients.
    """

    name: str = Field(..., min_length=1, max_length=200)
    category: str | None = None
    type: str = Field(..., description='"variant" or "bulk"')
    unit: str = Field(..., description='"kg", "g", "piece"')
    parent_id: str | None = None
    low_stock_threshold: float = Field(5, ge=0)

    # --- legacy fields (kept for compatibility; prefer the structured ones) ---
    selling_price: float = Field(0, ge=0, description="Deprecated; use price_tiers")
    purchase_price: float = Field(0, ge=0, description="Deprecated; use intake")
    stock_qty: float = Field(0, ge=0, description="Deprecated; use intake/locations")

    # --- new structured entry ---
    pack_sizes: list[PackSizeIn] = Field(default_factory=list)
    price_tiers: list[PriceTierIn] = Field(default_factory=list)


class ProductOut(BaseModel):
    """Schema for product output."""

    id: str
    shop_id: str
    name: str
    category: str | None
    type: str
    unit: str
    archived: bool = False
    is_deleted: bool = False
    parent_id: str | None = None
    low_stock_threshold: float = 5

    # Legacy fields retained so existing UI reads keep working during migration.
    selling_price: float = 0
    purchase_price: float = 0
    stock_qty: float = 0

    # New structured fields.
    pack_sizes: list[PackSizeOut] = Field(default_factory=list)
    price_tiers: list[PriceTierOut] = Field(default_factory=list)
    location_stock: list[LocationStockOut] = Field(default_factory=list)
    unit_cost: float | None = None  # derived from latest intake, for display

    # Computed fields (set by route)
    is_parent: bool = False
    variant_count: int = 0

    class Config:
        from_attributes = True


class ProductUpdate(BaseModel):
    """Schema for updating product fields."""

    name: str | None = None
    category: str | None = None
    type: str | None = None
    unit: str | None = None
    parent_id: str | None = None
    low_stock_threshold: float | None = None

    # Legacy fields (kept for compatibility).
    selling_price: float | None = None
    purchase_price: float | None = None
    stock_qty: float | None = None


class VariantSummary(BaseModel):
    """Minimal variant info for picker UI."""

    id: str
    name: str
    unit: str
    selling_price: float
    stock_qty: float

    class Config:
        from_attributes = True


# ── Tier 3.3: Bulk creation (Variant Wizard) ────────────────────


class BulkVariantItem(BaseModel):
    """One variant row inside a bulk product creation request."""

    name: str = Field(..., min_length=1, max_length=200)
    selling_price: float = Field(..., gt=0)
    purchase_price: float = Field(0, ge=0)
    stock_qty: float = Field(0, ge=0)
    low_stock_threshold: float = Field(5, ge=0)


class BulkProductCreate(BaseModel):
    """
    Create one parent product + N variants in a single atomic request.

    If `has_variants` is False, the wizard is treated as "create a single
    standalone product" — in that case the parent record itself carries
    the price/stock (like a normal ProductCreate).
    """

    name: str = Field(..., min_length=1, max_length=200)
    category: str | None = None
    type: str = Field("variant", description='"variant" or "bulk"')
    unit: str = Field("piece", description='"kg", "g", "piece"')
    low_stock_threshold: float = Field(5, ge=0)

    has_variants: bool = True
    # Only used when has_variants = False
    selling_price: float = Field(0, ge=0)
    purchase_price: float = Field(0, ge=0)
    stock_qty: float = Field(0, ge=0)

    # Only used when has_variants = True
    variants: list[BulkVariantItem] = Field(default_factory=list)
