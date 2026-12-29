"""Product database models.

Product is a single identity for a good (e.g. "Coca-Cola 500ml").
Stock is tracked per inventory location (retail, wholesale) via StockBalance,
and every change is recorded as an auditable StockMovement.
Pack sizes define conversions (e.g. 1 carton = 12 pieces).
Price tiers define retail vs wholesale selling prices.
"""

import uuid

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import relationship

from app.db.session import Base


class Product(Base):
    """Product model representing items for sale."""

    __tablename__ = "products"

    shop_id = Column(String, ForeignKey("shops.id"), nullable=False)
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))

    name = Column(String, nullable=False)
    category = Column(String)

    type = Column(String)  # "variant" or "bulk"
    unit = Column(String)  # "kg", "g", "piece" (base unit for stock)

    # --- DEPRECATED (kept for migration compatibility; do not write to these) ---
    # These single-value fields cannot represent multi-location stock or
    # retail/wholesale price tiers. They are retained only so the Alembic
    # migration can backfill the new tables. Remove in a later migration.
    selling_price = Column(Float)
    purchase_price = Column(Float)
    stock_qty = Column(Float, default=0)

    parent_id = Column(String, ForeignKey("products.id"), nullable=True)
    is_deleted = Column(Boolean, default=False)
    archived = Column(Boolean, default=False)

    low_stock_threshold = Column(Float, default=5)

    # Relationships
    shop = relationship("Shop", back_populates="products")
    sale_items = relationship("SaleItem", back_populates="product")
    stock_batches = relationship("StockBatch", back_populates="product")

    pack_sizes = relationship(
        "ProductPackSize",
        back_populates="product",
        cascade="all, delete-orphan",
    )
    price_tiers = relationship(
        "PriceTier",
        back_populates="product",
        cascade="all, delete-orphan",
    )
    stock_balances = relationship(
        "StockBalance",
        back_populates="product",
        cascade="all, delete-orphan",
    )
    stock_movements = relationship(
        "StockMovement",
        back_populates="product",
        cascade="all, delete-orphan",
    )


class InventoryLocation(Base):
    """A physical or logical stock location (e.g. retail, wholesale).

    Locations are scoped to a shop. A product's stock is tracked per location
    through StockBalance.
    """

    __tablename__ = "inventory_locations"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    shop_id = Column(String, ForeignKey("shops.id"), nullable=False)
    name = Column(String, nullable=False)  # "retail", "wholesale", "store A"
    is_default = Column(Boolean, default=False)
    is_deleted = Column(Boolean, default=False)

    __table_args__ = (
        UniqueConstraint("shop_id", "name", name="uq_location_shop_name"),
    )

    shop = relationship("Shop")
    stock_balances = relationship("StockBalance", back_populates="location")
    stock_movements = relationship("StockMovement", back_populates="location")


class ProductPackSize(Base):
    """A pack conversion for a product (e.g. 1 carton = 12 pieces).

    `base_quantity` is how many base units (Product.unit) are in one pack.
    A product can have multiple pack sizes: carton (12), case (24), piece (1).
    The piece-level pack (base_quantity=1) is implied but can be stored for
    convenience when selling by the piece.
    """

    __tablename__ = "product_pack_sizes"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    product_id = Column(String, ForeignKey("products.id"), nullable=False)
    name = Column(String, nullable=False)  # "carton", "case", "piece"
    base_quantity = Column(Integer, nullable=False)  # e.g. 12 pieces per carton

    __table_args__ = (
        UniqueConstraint("product_id", "name", name="uq_pack_product_name"),
    )

    product = relationship("Product", back_populates="pack_sizes")


class PriceTier(Base):
    """A selling price for a product at a given tier and optional pack size.

    Examples:
      - retail, per piece: 500
      - wholesale, per carton (pack_size="carton"): 4800
    If pack_size is NULL, the price applies to the base unit.
    """

    __tablename__ = "price_tiers"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    product_id = Column(String, ForeignKey("products.id"), nullable=False)
    tier = Column(String, nullable=False)  # "retail" | "wholesale"
    pack_size_id = Column(
        String, ForeignKey("product_pack_sizes.id"), nullable=True
    )
    price = Column(Float, nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "product_id",
            "tier",
            "pack_size_id",
            name="uq_price_product_tier_pack",
        ),
    )

    product = relationship("Product", back_populates="price_tiers")
    pack_size = relationship("ProductPackSize")


class StockBalance(Base):
    """Current stock of a product at a location, expressed in base units.

    Always stored in the product's base unit (e.g. pieces) so transfers and
    conversions are arithmetic-safe. Pack-level views are derived.
    """

    __tablename__ = "stock_balances"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    product_id = Column(String, ForeignKey("products.id"), nullable=False)
    location_id = Column(
        String, ForeignKey("inventory_locations.id"), nullable=False
    )
    quantity = Column(Float, nullable=False, default=0)  # in base units

    __table_args__ = (
        UniqueConstraint(
            "product_id", "location_id", name="uq_balance_product_location"
        ),
    )

    product = relationship("Product", back_populates="stock_balances")
    location = relationship("InventoryLocation", back_populates="stock_balances")


class StockMovement(Base):
    """An auditable record of a stock change.

    Every stock change (intake, transfer, pack-open, sale) writes a movement.
    Transfers are represented as TWO movements (negative on source, positive on
    destination) linked by `reference_id` so the pair can be reconciled.

    movement_type values:
      - "intake"       : new stock received (positive qty)
      - "transfer_out" : stock leaving a location (negative qty)
      - "transfer_in"  : stock arriving at a location (positive qty)
      - "pack_open"    : opening a pack into smaller units (recorded as a
                         conversion note; balances are updated in base units)
      - "sale"         : stock sold (negative qty)
      - "adjustment"   : manual correction
    """

    __tablename__ = "stock_movements"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    product_id = Column(String, ForeignKey("products.id"), nullable=False)
    location_id = Column(
        String, ForeignKey("inventory_locations.id"), nullable=False
    )

    movement_type = Column(String, nullable=False)
    quantity = Column(Float, nullable=False)  # signed, in base units

    # Optional reference to a paired movement (e.g. transfer_out <-> transfer_in)
    reference_id = Column(String, nullable=True)

    # --- Intake costing (populated for "intake" movements) ---
    # Lets the API derive unit cost = total_cost / (pack_quantity * base_quantity)
    # without storing a separate per-product cost field.
    pack_size_id = Column(
        String, ForeignKey("product_pack_sizes.id"), nullable=True
    )
    pack_quantity = Column(Integer, nullable=True)  # number of packs received
    total_cost = Column(Float, nullable=True)  # total order cost for this intake

    # --- Sale traceability (populated for "sale" movements) ---
    sale_item_id = Column(
        String, ForeignKey("sale_items.id"), nullable=True
    )

    # Free-form note for audit (e.g. "opened 1 carton -> 12 pieces")
    note = Column(String, nullable=True)

    created_at = Column(DateTime, nullable=False, server_default=func.now())

    product = relationship("Product", back_populates="stock_movements")
    location = relationship("InventoryLocation", back_populates="stock_movements")
    pack_size = relationship("ProductPackSize")
    sale_item = relationship("SaleItem")
