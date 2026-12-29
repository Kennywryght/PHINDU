"""add inventory locations, pack sizes, price tiers, balances, movements

Revision ID: 9c4f1a7b2e3d
Revises: 22185537bbe7
Create Date: 2026-12-29 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '9c4f1a7b2e3d'
down_revision: Union[str, None] = '22185537bbe7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. Inventory locations
    # ------------------------------------------------------------------
    op.create_table(
        'inventory_locations',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('shop_id', sa.String(), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('is_default', sa.Boolean(), nullable=True, server_default=sa.text('0')),
        sa.Column('is_deleted', sa.Boolean(), nullable=True, server_default=sa.text('0')),
        sa.ForeignKeyConstraint(['shop_id'], ['shops.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('shop_id', 'name', name='uq_location_shop_name'),
    )

    # ------------------------------------------------------------------
    # 2. Product pack sizes
    # ------------------------------------------------------------------
    op.create_table(
        'product_pack_sizes',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('product_id', sa.String(), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('base_quantity', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['product_id'], ['products.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('product_id', 'name', name='uq_pack_product_name'),
    )

    # ------------------------------------------------------------------
    # 3. Price tiers
    # ------------------------------------------------------------------
    op.create_table(
        'price_tiers',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('product_id', sa.String(), nullable=False),
        sa.Column('tier', sa.String(), nullable=False),
        sa.Column('pack_size_id', sa.String(), nullable=True),
        sa.Column('price', sa.Float(), nullable=False),
        sa.ForeignKeyConstraint(['product_id'], ['products.id']),
        sa.ForeignKeyConstraint(['pack_size_id'], ['product_pack_sizes.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint(
            'product_id', 'tier', 'pack_size_id', name='uq_price_product_tier_pack'
        ),
    )

    # ------------------------------------------------------------------
    # 4. Stock balances
    # ------------------------------------------------------------------
    op.create_table(
        'stock_balances',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('product_id', sa.String(), nullable=False),
        sa.Column('location_id', sa.String(), nullable=False),
        sa.Column('quantity', sa.Float(), nullable=False, server_default=sa.text('0')),
        sa.ForeignKeyConstraint(['product_id'], ['products.id']),
        sa.ForeignKeyConstraint(['location_id'], ['inventory_locations.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint(
            'product_id', 'location_id', name='uq_balance_product_location'
        ),
    )

    # ------------------------------------------------------------------
    # 5. Stock movements
    #    NOTE: created AFTER sale_items exists (it already does) so the
    #    sale_item_id FK resolves.
    # ------------------------------------------------------------------
    op.create_table(
        'stock_movements',
        sa.Column('id', sa.String(), nullable=False),
        sa.Column('product_id', sa.String(), nullable=False),
        sa.Column('location_id', sa.String(), nullable=False),
        sa.Column('movement_type', sa.String(), nullable=False),
        sa.Column('quantity', sa.Float(), nullable=False),
        sa.Column('reference_id', sa.String(), nullable=True),
        sa.Column('pack_size_id', sa.String(), nullable=True),
        sa.Column('pack_quantity', sa.Integer(), nullable=True),
        sa.Column('total_cost', sa.Float(), nullable=True),
        sa.Column('sale_item_id', sa.String(), nullable=True),
        sa.Column('note', sa.String(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(['product_id'], ['products.id']),
        sa.ForeignKeyConstraint(['location_id'], ['inventory_locations.id']),
        sa.ForeignKeyConstraint(['pack_size_id'], ['product_pack_sizes.id']),
        sa.ForeignKeyConstraint(['sale_item_id'], ['sale_items.id']),
        sa.PrimaryKeyConstraint('id'),
    )

    # ------------------------------------------------------------------
    # 6. Extend sale_items with inventory & pricing context
    # ------------------------------------------------------------------
    with op.batch_alter_table('sale_items', schema=None) as batch_op:
        batch_op.add_column(sa.Column('location_id', sa.String(), nullable=True))
        batch_op.add_column(sa.Column('pack_size_id', sa.String(), nullable=True))
        batch_op.add_column(sa.Column('pack_quantity', sa.Float(), nullable=True))
        batch_op.add_column(sa.Column('price_tier', sa.String(), nullable=True))
        batch_op.add_column(sa.Column('unit_price_at_sale', sa.Float(), nullable=True))
        batch_op.add_column(sa.Column('unit_cost_at_sale', sa.Float(), nullable=True))

    # SQLite cannot add a FK via ALTER TABLE; batch mode rebuilds the table.
    with op.batch_alter_table('sale_items', schema=None) as batch_op:
        batch_op.create_foreign_key(
            'fk_sale_items_location_id', 'inventory_locations', ['location_id'], ['id']
        )
        batch_op.create_foreign_key(
            'fk_sale_items_pack_size_id', 'product_pack_sizes', ['pack_size_id'], ['id']
        )

    # ------------------------------------------------------------------
    # 7. Data backfill
    # ------------------------------------------------------------------
    conn = op.get_bind()

    # 7a. Seed a "retail" and "wholesale" location for every existing shop.
    shops = conn.execute(sa.text('SELECT id FROM shops')).fetchall()
    import uuid as _uuid

    retail_loc_ids = {}
    for (shop_id,) in shops:
        for loc_name, is_default in (('retail', True), ('wholesale', False)):
            # Skip if a location with this name already exists (idempotent).
            existing = conn.execute(
                sa.text(
                    'SELECT id FROM inventory_locations '
                    'WHERE shop_id = :shop_id AND name = :name'
                ),
                {'shop_id': shop_id, 'name': loc_name},
            ).fetchone()
            if existing:
                loc_id = existing[0]
            else:
                loc_id = str(_uuid.uuid4())
                conn.execute(
                    sa.text(
                        'INSERT INTO inventory_locations '
                        '(id, shop_id, name, is_default, is_deleted) '
                        'VALUES (:id, :shop_id, :name, :is_default, 0)'
                    ),
                    {
                        'id': loc_id,
                        'shop_id': shop_id,
                        'name': loc_name,
                        'is_default': 1 if is_default else 0,
                    },
                )
            if loc_name == 'retail':
                retail_loc_ids[shop_id] = loc_id

    # 7b. Backfill each product's stock_qty into the shop's retail location.
    products = conn.execute(
        sa.text('SELECT id, shop_id, stock_qty FROM products')
    ).fetchall()
    for product_id, shop_id, stock_qty in products:
        retail_id = retail_loc_ids.get(shop_id)
        if not retail_id:
            continue
        qty = stock_qty if stock_qty is not None else 0
        conn.execute(
            sa.text(
                'INSERT INTO stock_balances (id, product_id, location_id, quantity) '
                'VALUES (:id, :product_id, :location_id, :quantity)'
            ),
            {
                'id': str(_uuid.uuid4()),
                'product_id': product_id,
                'location_id': retail_id,
                'quantity': qty,
            },
        )

    # 7c. Backfill a "retail" PriceTier from the deprecated selling_price
    #     (base unit, pack_size_id = NULL).
    priced_products = conn.execute(
        sa.text(
            'SELECT id, selling_price FROM products '
            'WHERE selling_price IS NOT NULL'
        )
    ).fetchall()
    for product_id, selling_price in priced_products:
        conn.execute(
            sa.text(
                'INSERT INTO price_tiers '
                '(id, product_id, tier, pack_size_id, price) '
                'VALUES (:id, :product_id, :tier, NULL, :price)'
            ),
            {
                'id': str(_uuid.uuid4()),
                'product_id': product_id,
                'tier': 'retail',
                'price': selling_price,
            },
        )


def downgrade() -> None:
    # Reverse order of creation to respect FKs.
    with op.batch_alter_table('sale_items', schema=None) as batch_op:
        batch_op.drop_constraint('fk_sale_items_pack_size_id', type_='foreignkey')
        batch_op.drop_constraint('fk_sale_items_location_id', type_='foreignkey')
        batch_op.drop_column('unit_cost_at_sale')
        batch_op.drop_column('unit_price_at_sale')
        batch_op.drop_column('price_tier')
        batch_op.drop_column('pack_quantity')
        batch_op.drop_column('pack_size_id')
        batch_op.drop_column('location_id')

    op.drop_table('stock_movements')
    op.drop_table('stock_balances')
    op.drop_table('price_tiers')
    op.drop_table('product_pack_sizes')
    op.drop_table('inventory_locations')
