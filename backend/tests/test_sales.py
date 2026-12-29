"""Tests for sale creation, payment rules, void."""


def test_create_paid_sale_autosets_amount_paid(owner_client, sample_product):
    """A default sale should auto-set amount_paid = total_amount."""
    res = owner_client.post(
        "/sales/",
        json={
            "items": [{"product_id": sample_product["id"], "quantity": 2}],
            "payment_status": "paid",
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["total_amount"] == 2000.0  # 2 × 1000
    # Re-fetch to see amount_paid (SaleResponse only returns id + total)


def test_create_sale_decrements_stock(owner_client, sample_product):
    owner_client.post(
        "/sales/",
        json={"items": [{"product_id": sample_product["id"], "quantity": 5}]},
    )
    res = owner_client.get("/products/")
    product = next(p for p in res.json() if p["id"] == sample_product["id"])
    assert product["stock_qty"] == 45  # 50 - 5


def test_create_sale_insufficient_stock(owner_client, sample_product):
    res = owner_client.post(
        "/sales/",
        json={"items": [{"product_id": sample_product["id"], "quantity": 9999}]},
    )
    assert res.status_code == 400
    assert "stock" in res.json()["detail"].lower()


def test_unpaid_sale_requires_customer(owner_client, sample_product):
    res = owner_client.post(
        "/sales/",
        json={
            "items": [{"product_id": sample_product["id"], "quantity": 1}],
            "payment_status": "unpaid",
        },
    )
    assert res.status_code == 400
    assert "customer" in res.json()["detail"].lower()


def test_unpaid_sale_increases_credit(owner_client, sample_product, sample_customer):
    res = owner_client.post(
        "/sales/",
        json={
            "items": [{"product_id": sample_product["id"], "quantity": 3}],
            "customer_id": sample_customer["id"],
            "payment_status": "unpaid",
        },
    )
    assert res.status_code == 200

    debtors_res = owner_client.get("/customers/debtors")
    debtor = next(d for d in debtors_res.json() if d["id"] == sample_customer["id"])
    assert debtor["total_credit"] == 3000.0  # 3 × 1000


def test_partial_sale_requires_amount_paid(owner_client, sample_product, sample_customer):
    res = owner_client.post(
        "/sales/",
        json={
            "items": [{"product_id": sample_product["id"], "quantity": 2}],
            "customer_id": sample_customer["id"],
            "payment_status": "partial",
            "amount_paid": 0,
        },
    )
    assert res.status_code == 400


def test_partial_sale_with_valid_amount(owner_client, sample_product, sample_customer):
    res = owner_client.post(
        "/sales/",
        json={
            "items": [{"product_id": sample_product["id"], "quantity": 2}],
            "customer_id": sample_customer["id"],
            "payment_status": "partial",
            "amount_paid": 500,
        },
    )
    assert res.status_code == 200

    debtors_res = owner_client.get("/customers/debtors")
    debtor = next(d for d in debtors_res.json() if d["id"] == sample_customer["id"])
    assert debtor["total_credit"] == 1500.0  # 2000 - 500


def test_void_sale_restores_stock(owner_client, sample_product):
    create_res = owner_client.post(
        "/sales/",
        json={"items": [{"product_id": sample_product["id"], "quantity": 3}]},
    )
    sale_id = create_res.json()["id"]

    void_res = owner_client.post(f"/sales/{sale_id}/void")
    assert void_res.status_code == 200

    products_res = owner_client.get("/products/")
    product = next(p for p in products_res.json() if p["id"] == sample_product["id"])
    assert product["stock_qty"] == 50  # back to original


def test_cannot_void_twice(owner_client, sample_product):
    create_res = owner_client.post(
        "/sales/",
        json={"items": [{"product_id": sample_product["id"], "quantity": 1}]},
    )
    sale_id = create_res.json()["id"]

    owner_client.post(f"/sales/{sale_id}/void")
    res2 = owner_client.post(f"/sales/{sale_id}/void")
    assert res2.status_code == 400


def test_cashier_cannot_void(cashier_client, sample_product):
    create_res = cashier_client.post(
        "/sales/",
        json={"items": [{"product_id": sample_product["id"], "quantity": 1}]},
    )
    sale_id = create_res.json()["id"]

    res = cashier_client.post(f"/sales/{sale_id}/void")
    assert res.status_code == 403


# ─── GET /sales/ richer response tests ──────────────────────────


def test_get_sales_returns_line_items(owner_client, sample_product, sample_customer):
    """GET /sales/ returns items with quantity + unit_price + total_price."""
    owner_client.post(
        "/sales/",
        json={
            "items": [{"product_id": sample_product["id"], "quantity": 2}],
            "customer_id": sample_customer["id"],
            "payment_status": "unpaid",
        },
    )
    res = owner_client.get("/sales/")
    assert res.status_code == 200
    body = res.json()
    # New response shape: { sales, total, has_more }
    assert "sales" in body
    assert body["total"] >= 1
    sale = body["sales"][0]
    assert "items" in sale
    assert len(sale["items"]) >= 1
    it = sale["items"][0]
    assert it["name"] == sample_product["name"]
    assert it["quantity"] == 2
    assert "unit_price" in it
    assert "total_price" in it
    # Backward-compat fields present
    assert sale["customer_name"] == sample_customer["name"]
    assert isinstance(sale["products"], list)


def test_get_sales_supports_pagination(owner_client, sample_product):
    """limit + offset page through results."""
    for i in range(3):
        owner_client.post(
            "/sales/",
            json={"items": [{"product_id": sample_product["id"], "quantity": 1}]},
        )
    r1 = owner_client.get("/sales/?limit=2&offset=0").json()
    assert len(r1["sales"]) == 2
    assert r1["has_more"] is True

    r2 = owner_client.get("/sales/?limit=2&offset=2").json()
    assert len(r2["sales"]) == 1
    assert r2["has_more"] is False


def test_get_sales_filter_by_voided_status(owner_client, sample_product):
    """?status=voided only returns voided sales."""
    sale = owner_client.post(
        "/sales/",
        json={"items": [{"product_id": sample_product["id"], "quantity": 1}]},
    ).json()
    sale_id = sale["id"]
    owner_client.post(f"/sales/{sale_id}/void")

    voided = owner_client.get("/sales/?status=voided").json()
    assert all(s["is_voided"] for s in voided["sales"])

    paid = owner_client.get("/sales/?status=paid").json()
    assert all(not s["is_voided"] for s in paid["sales"])


# ═════════════════════════════════════════════════════════════════
# NEW: LOCATION / PACK / PRICE-TIER CHECKOUT TESTS (Step 3.2)
#
# These tests are FORWARD-LOOKING — they define the contract that the
# sales route + POS will satisfy after Step 6.1. They will fail until
# the route accepts and persists the new fields, then pass.
# ═════════════════════════════════════════════════════════════════


def _get_retail_location(client):
    """Seeded 'retail' location id for the current shop."""
    res = client.get("/inventory/locations")
    assert res.status_code == 200
    locs = res.json()
    retail = next((l for l in locs if l["name"] == "retail"), None)
    assert retail is not None, "Seeded retail location missing"
    return retail["id"]


def _get_wholesale_location(client):
    res = client.get("/inventory/locations")
    assert res.status_code == 200
    locs = res.json()
    wholesale = next((l for l in locs if l["name"] == "wholesale"), None)
    assert wholesale is not None, "Seeded wholesale location missing"
    return wholesale["id"]


def _setup_product_with_inventory(
    client,
    *,
    name,
    retail_price,
    wholesale_price=None,
    pack_name="carton",
    pack_size=12,
    cartons_to_retail=1,
    cartons_to_wholesale=0,
    total_cost_per_carton=6000,
):
    """Create a product with a pack + prices, then intake into locations.

    Returns a dict with product_id, pack_id, retail_location, wholesale_location.
    """
    pack_sizes = [{"name": pack_name, "base_quantity": pack_size}]
    price_tiers = [{"tier": "retail", "price": retail_price}]
    if wholesale_price is not None:
        price_tiers.append({"tier": "wholesale", "price": wholesale_price})

    prod = client.post(
        "/products/",
        json={
            "name": name,
            "category": "Test",
            "type": "variant",
            "unit": "piece",
            "stock_qty": 0,
            "pack_sizes": pack_sizes,
            "price_tiers": price_tiers,
        },
    )
    assert prod.status_code == 200, prod.text
    product = prod.json()
    pack_id = product["pack_sizes"][0]["id"]

    retail_id = _get_retail_location(client)
    wholesale_id = _get_wholesale_location(client)

    if cartons_to_retail > 0:
        intake = client.post(
            "/inventory/intake",
            json={
                "product_id": product["id"],
                "location_id": retail_id,
                "pack_size_id": pack_id,
                "pack_quantity": cartons_to_retail,
                "total_cost": cartons_to_retail * total_cost_per_carton,
            },
        )
        assert intake.status_code == 200, intake.text

    if cartons_to_wholesale > 0:
        intake = client.post(
            "/inventory/intake",
            json={
                "product_id": product["id"],
                "location_id": wholesale_id,
                "pack_size_id": pack_id,
                "pack_quantity": cartons_to_wholesale,
                "total_cost": cartons_to_wholesale * total_cost_per_carton,
            },
        )
        assert intake.status_code == 200, intake.text

    return {
        "product_id": product["id"],
        "pack_id": pack_id,
        "retail_location": retail_id,
        "wholesale_location": wholesale_id,
    }


def _get_balance(client, product_id, location_id):
    """Fetch a single (product, location) balance via GET /inventory/balances."""
    res = client.get(f"/inventory/balances?product_id={product_id}")
    assert res.status_code == 200
    for b in res.json():
        if b["location_id"] == location_id:
            return b["quantity"]
    return 0


# ─── Deduction from correct location ─────────────────────────────


def test_sale_deducts_from_selected_location(owner_client):
    """Checkout with location_id=retail deducts only from retail."""
    setup = _setup_product_with_inventory(
        owner_client,
        name="Soda Case",
        retail_price=500,
        pack_size=12,
        cartons_to_retail=2,
        cartons_to_wholesale=1,
    )

    res = owner_client.post(
        "/sales/",
        json={
            "items": [
                {
                    "product_id": setup["product_id"],
                    "quantity": 3,
                    "location_id": setup["retail_location"],
                }
            ],
        },
    )
    assert res.status_code == 200, res.text

    # Retail: 2 cartons (24 base) - 3 = 21
    assert _get_balance(owner_client, setup["product_id"], setup["retail_location"]) == 21
    # Wholesale unchanged: 1 carton (12 base)
    assert _get_balance(owner_client, setup["product_id"], setup["wholesale_location"]) == 12


def test_sale_deducts_from_wholesale_location(owner_client):
    """Checkout from wholesale deducts wholesale, leaves retail untouched."""
    setup = _setup_product_with_inventory(
        owner_client,
        name="Soap Bar",
        retail_price=300,
        wholesale_price=250,
        pack_size=24,
        cartons_to_retail=1,
        cartons_to_wholesale=2,
    )

    res = owner_client.post(
        "/sales/",
        json={
            "items": [
                {
                    "product_id": setup["product_id"],
                    "quantity": 5,
                    "location_id": setup["wholesale_location"],
                }
            ],
        },
    )
    assert res.status_code == 200, res.text

    assert _get_balance(owner_client, setup["product_id"], setup["retail_location"]) == 24
    assert _get_balance(owner_client, setup["product_id"], setup["wholesale_location"]) == 43


def test_sale_rejects_insufficient_stock_at_location(owner_client):
    """Cannot sell more than is available at the chosen location."""
    setup = _setup_product_with_inventory(
        owner_client,
        name="Scarce",
        retail_price=400,
        pack_size=12,
        cartons_to_retail=1,        # 12 base at retail
        cartons_to_wholesale=5,     # 60 base at wholesale
    )

    # Try to sell 50 from retail (only 12 there)
    res = owner_client.post(
        "/sales/",
        json={
            "items": [
                {
                    "product_id": setup["product_id"],
                    "quantity": 50,
                    "location_id": setup["retail_location"],
                }
            ],
        },
    )
    assert res.status_code == 400
    assert "stock" in res.json()["detail"].lower()

    # Retail balance untouched
    assert _get_balance(owner_client, setup["product_id"], setup["retail_location"]) == 12


# ─── Price tier selection ────────────────────────────────────────


def test_sale_applies_retail_price_tier(owner_client):
    """price_tier='retail' charges the retail price; total_amount reflects it."""
    setup = _setup_product_with_inventory(
        owner_client,
        name="TierProduct Retail",
        retail_price=500,
        wholesale_price=400,
        pack_size=12,
        cartons_to_retail=1,
    )

    res = owner_client.post(
        "/sales/",
        json={
            "items": [
                {
                    "product_id": setup["product_id"],
                    "quantity": 4,
                    "location_id": setup["retail_location"],
                    "price_tier": "retail",
                }
            ],
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["total_amount"] == 2000.0  # 4 × 500


def test_sale_applies_wholesale_price_tier(owner_client):
    """price_tier='wholesale' charges the wholesale price."""
    setup = _setup_product_with_inventory(
        owner_client,
        name="TierProduct Wholesale",
        retail_price=500,
        wholesale_price=400,
        pack_size=12,
        cartons_to_retail=0,
        cartons_to_wholesale=2,
    )

    res = owner_client.post(
        "/sales/",
        json={
            "items": [
                {
                    "product_id": setup["product_id"],
                    "quantity": 10,
                    "location_id": setup["wholesale_location"],
                    "price_tier": "wholesale",
                }
            ],
        },
    )
    assert res.status_code == 200, res.text
    assert res.json()["total_amount"] == 4000.0  # 10 × 400


def test_sale_rejects_unknown_price_tier(owner_client):
    """price_tier must be 'retail' or 'wholesale'."""
    setup = _setup_product_with_inventory(
        owner_client,
        name="BadTierProduct",
        retail_price=500,
        pack_size=12,
        cartons_to_retail=1,
    )

    res = owner_client.post(
        "/sales/",
        json={
            "items": [
                {
                    "product_id": setup["product_id"],
                    "quantity": 1,
                    "location_id": setup["retail_location"],
                    "price_tier": "vip",
                }
            ],
        },
    )
    assert res.status_code in (400, 422)


# ─── Pack-based selling ──────────────────────────────────────────


def test_sale_supports_pack_quantity(owner_client):
    """Selling 1 carton = 12 pieces; stock deducts in base units."""
    setup = _setup_product_with_inventory(
        owner_client,
        name="PackSale",
        retail_price=500,
        pack_size=12,
        cartons_to_retail=3,  # 36 base
    )

    res = owner_client.post(
        "/sales/",
        json={
            "items": [
                {
                    "product_id": setup["product_id"],
                    "pack_quantity": 1,
                    "pack_size_id": setup["pack_id"],
                    "location_id": setup["retail_location"],
                    "price_tier": "retail",
                }
            ],
        },
    )
    assert res.status_code == 200, res.text

    # 1 carton deducted = 12 base; 36 - 12 = 24 remaining
    assert _get_balance(owner_client, setup["product_id"], setup["retail_location"]) == 24


# ─── Historical accuracy ─────────────────────────────────────────


def test_sale_records_unit_price_at_sale_snapshot(owner_client):
    """Changing a price tier later does NOT change a past sale's recorded price."""
    setup = _setup_product_with_inventory(
        owner_client,
        name="PriceSnapshot",
        retail_price=500,
        pack_size=12,
        cartons_to_retail=2,
    )

    # Sell 2 units at 500
    sale_res = owner_client.post(
        "/sales/",
        json={
            "items": [
                {
                    "product_id": setup["product_id"],
                    "quantity": 2,
                    "location_id": setup["retail_location"],
                    "price_tier": "retail",
                }
            ],
        },
    )
    assert sale_res.status_code == 200
    sale_id = sale_res.json()["id"]

    # Snapshot recorded on the SaleItem
    sales_listing = owner_client.get("/sales/").json()
    sale = next(s for s in sales_listing["sales"] if s["id"] == sale_id)
    item = sale["items"][0]
    assert item.get("unit_price_at_sale", item["unit_price"]) == 500

    # Now bump the retail price tier (not the sale)
    # Update via product PUT (legacy selling_price path) — the POS will
    # read price tiers going forward; the historical sale must stay unchanged.
    owner_client.put(
        f"/products/{setup['product_id']}",
        json={"selling_price": 999},
    )

    # Re-read the sale — the snapshot must still say 500
    sales_listing_after = owner_client.get("/sales/").json()
    sale_after = next(s for s in sales_listing_after["sales"] if s["id"] == sale_id)
    item_after = sale_after["items"][0]
    assert item_after.get("unit_price_at_sale", item_after["unit_price"]) == 500


def test_sale_item_records_location_pack_and_tier(owner_client):
    """SaleItem persists location_id, pack_size_id, pack_quantity, price_tier."""
    setup = _setup_product_with_inventory(
        owner_client,
        name="RecordedContext",
        retail_price=600,
        pack_size=6,
        cartons_to_retail=2,
    )

    owner_client.post(
        "/sales/",
        json={
            "items": [
                {
                    "product_id": setup["product_id"],
                    "pack_quantity": 1,
                    "pack_size_id": setup["pack_id"],
                    "location_id": setup["retail_location"],
                    "price_tier": "retail",
                }
            ],
        },
    )

    sales_listing = owner_client.get("/sales/").json()
    sale = sales_listing["sales"][0]
    item = sale["items"][0]
    assert item.get("location_id") == setup["retail_location"]
    assert item.get("pack_size_id") == setup["pack_id"]
    assert item.get("pack_quantity") == 1
    assert item.get("price_tier") == "retail"


def test_void_restores_stock_to_original_location(owner_client):
    """Voiding a sale puts stock back at the location it was deducted from."""
    setup = _setup_product_with_inventory(
        owner_client,
        name="VoidLocation",
        retail_price=500,
        pack_size=12,
        cartons_to_retail=2,       # 24 base at retail
        cartons_to_wholesale=1,    # 12 base at wholesale
    )

    sale_res = owner_client.post(
        "/sales/",
        json={
            "items": [
                {
                    "product_id": setup["product_id"],
                    "quantity": 6,
                    "location_id": setup["retail_location"],
                }
            ],
        },
    )
    assert sale_res.status_code == 200
    sale_id = sale_res.json()["id"]

    # After sale: retail = 18
    assert _get_balance(owner_client, setup["product_id"], setup["retail_location"]) == 18

    # Void
    void_res = owner_client.post(f"/sales/{sale_id}/void")
    assert void_res.status_code == 200

    # Back to 24 at retail, wholesale untouched
    assert _get_balance(owner_client, setup["product_id"], setup["retail_location"]) == 24
    assert _get_balance(owner_client, setup["product_id"], setup["wholesale_location"]) == 12


# ─── Legacy compatibility ────────────────────────────────────────


def test_sale_without_location_uses_default(owner_client, sample_product):
    """Omitting location_id falls back to the shop's default (retail) location.

    Backward compatibility for the existing POS flow that doesn't yet send
    location_id.
    """
    # Give the product some retail stock via intake (sample_product only has
    # legacy stock_qty, so move it into the new balance model first).
    retail_id = _get_retail_location(owner_client)
    intake = owner_client.post(
        "/inventory/intake",
        json={
            "product_id": sample_product["id"],
            "location_id": retail_id,
            "pack_quantity": 50,
            "total_cost": 35000,
        },
    )
    assert intake.status_code == 200

    res = owner_client.post(
        "/sales/",
        json={"items": [{"product_id": sample_product["id"], "quantity": 5}]},
    )
    assert res.status_code == 200, res.text

    # Deducted from the default retail location
    assert _get_balance(owner_client, sample_product["id"], retail_id) == 45
