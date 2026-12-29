"""Tests for product CRUD, soft-delete, archive, variants."""


def _create_product(client, **overrides):
    """Helper to create a product."""
    payload = {
        "name": "Test Product",
        "category": "Test",
        "type": "variant",
        "unit": "piece",
        "selling_price": 1000.0,
        "purchase_price": 700.0,
        "stock_qty": 10,
    }
    payload.update(overrides)
    return client.post("/products/", json=payload)


def _make_sale(client, product_id, quantity):
    """Helper to record a sale containing the given product (cash, fully paid)."""
    res = client.post(
        "/sales/",
        json={"items": [{"product_id": product_id, "quantity": quantity}]},
    )
    assert res.status_code in (200, 201), f"Sale creation failed: {res.text}"
    return res.json()


def test_create_product(owner_client):
    res = owner_client.post(
        "/products/",
        json={
            "name": "Rice 5kg",
            "category": "Food",
            "type": "variant",
            "unit": "piece",
            "selling_price": 8000.0,
            "purchase_price": 6000.0,
            "stock_qty": 20,
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["name"] == "Rice 5kg"
    assert data["stock_qty"] == 20
    assert "id" in data
    assert data["parent_id"] is None
    assert data["is_parent"] is False
    assert data["variant_count"] == 0


def test_create_product_creates_stock_batch(owner_client):
    res = _create_product(owner_client, name="Salt", stock_qty=10)
    assert res.status_code == 200
    product_id = res.json()["id"]

    from app.db.models.stock import StockBatch
    from app.db.session import SessionLocal

    db = SessionLocal()
    try:
        batch = db.query(StockBatch).filter(StockBatch.product_id == product_id).first()
        assert batch is not None
        assert batch.quantity_added == 10
        assert batch.shop_id is not None
    finally:
        db.close()


def test_list_products(owner_client, sample_product):
    res = owner_client.get("/products/")
    assert res.status_code == 200
    products = res.json()
    assert any(p["id"] == sample_product["id"] for p in products)


def test_get_single_product(owner_client, sample_product):
    res = owner_client.get(f"/products/{sample_product['id']}")
    assert res.status_code == 200
    assert res.json()["id"] == sample_product["id"]
    assert "is_parent" in res.json()
    assert "variant_count" in res.json()


def test_update_product(owner_client, sample_product):
    res = owner_client.put(
        f"/products/{sample_product['id']}",
        json={"selling_price": 1500.0},
    )
    assert res.status_code == 200
    assert res.json()["selling_price"] == 1500.0


def test_update_stock_creates_batch(owner_client, sample_product):
    res = owner_client.put(
        f"/products/{sample_product['id']}",
        json={"stock_qty": 100},
    )
    assert res.status_code == 200
    assert res.json()["stock_qty"] == 100

    from app.db.models.stock import StockBatch
    from app.db.session import SessionLocal

    db = SessionLocal()
    try:
        batches = (
            db.query(StockBatch)
            .filter(StockBatch.product_id == sample_product["id"])
            .order_by(StockBatch.date_added.desc())
            .all()
        )
        assert len(batches) >= 2
        assert batches[0].quantity_added == 50
    finally:
        db.close()


def test_delete_product_soft_when_used(owner_client, sample_product):
    """DELETE on a product with sale history → soft-deletes, flags soft_deleted=True."""
    owner_client.post(
        "/sales/",
        json={"items": [{"product_id": sample_product["id"], "quantity": 1}]},
    )

    res = owner_client.delete(f"/products/{sample_product['id']}")
    assert res.status_code == 200
    body = res.json()

    # Backend contract: returns soft_deleted=True and a message that mentions
    # "deleted" (either "soft-deleted" or "moved to Deleted tab instead")
    assert body.get("soft_deleted") is True
    assert "deleted" in body["message"].lower()

    # Still visible when include_deleted=true
    res2 = owner_client.get("/products/?include_deleted=true")
    assert any(p["id"] == sample_product["id"] for p in res2.json())


def test_delete_product_hard_when_unused(owner_client):
    res = _create_product(owner_client, name="Unused Product", stock_qty=1)
    product_id = res.json()["id"]

    del_res = owner_client.delete(f"/products/{product_id}")
    assert del_res.status_code == 200

    res2 = owner_client.get("/products/?include_deleted=true")
    assert not any(p["id"] == product_id for p in res2.json())


def test_archive_and_restore(owner_client, sample_product):
    res = owner_client.put(f"/products/archive/{sample_product['id']}")
    assert res.status_code == 200

    res2 = owner_client.put(f"/products/unarchive/{sample_product['id']}")
    assert res2.status_code == 200


def test_cashier_cannot_delete_product(cashier_client, sample_product):
    res = cashier_client.delete(f"/products/{sample_product['id']}")
    assert res.status_code == 403
    assert "owner" in res.json()["detail"].lower()


# ─── VARIANT TESTS ────────────────────────────────────────────────


def test_create_parent_product(owner_client):
    """A parent product has no price/stock but can hold variants."""
    res = _create_product(
        owner_client,
        name="Sugar",
        selling_price=0,
        purchase_price=0,
        stock_qty=0,
    )
    assert res.status_code == 200
    data = res.json()
    assert data["name"] == "Sugar"
    assert data["selling_price"] == 0
    assert data["stock_qty"] == 0
    assert data["parent_id"] is None


def test_create_variant_under_parent(owner_client):
    """Create parent then a variant."""
    parent_res = _create_product(
        owner_client,
        name="Sugar",
        selling_price=0,
        purchase_price=0,
        stock_qty=0,
    )
    parent_id = parent_res.json()["id"]

    variant_res = _create_product(
        owner_client,
        name="Sugar 1kg",
        selling_price=1500,
        purchase_price=1000,
        stock_qty=50,
        parent_id=parent_id,
    )
    assert variant_res.status_code == 200
    data = variant_res.json()
    assert data["parent_id"] == parent_id
    assert data["is_parent"] is False


def test_parent_has_variant_count(owner_client):
    """After adding variants, parent reports variant_count > 0."""
    parent_res = _create_product(
        owner_client,
        name="Sugar",
        selling_price=0,
        purchase_price=0,
        stock_qty=0,
    )
    parent_id = parent_res.json()["id"]

    _create_product(owner_client, name="Sugar 1kg", parent_id=parent_id)
    _create_product(owner_client, name="Sugar 2kg", parent_id=parent_id)

    res = owner_client.get(f"/products/{parent_id}")
    data = res.json()
    assert data["variant_count"] == 2
    assert data["is_parent"] is True


def test_get_parents_only(owner_client):
    """parents_only=true filters out variants."""
    parent_res = _create_product(
        owner_client, name="Parent", selling_price=0, purchase_price=0, stock_qty=0
    )
    parent_id = parent_res.json()["id"]
    _create_product(owner_client, name="Variant 1", parent_id=parent_id)

    res = owner_client.get("/products/?parents_only=true")
    assert res.status_code == 200
    products = res.json()
    assert any(p["id"] == parent_id for p in products)
    assert all(p["parent_id"] is None for p in products)


def test_get_variants_of_parent(owner_client):
    """GET /products/{parent_id}/variants returns only children."""
    parent_res = _create_product(
        owner_client, name="Parent", selling_price=0, purchase_price=0, stock_qty=0
    )
    parent_id = parent_res.json()["id"]

    v1 = _create_product(owner_client, name="Var 1", parent_id=parent_id, stock_qty=5)
    v2 = _create_product(owner_client, name="Var 2", parent_id=parent_id, stock_qty=10)

    res = owner_client.get(f"/products/{parent_id}/variants")
    assert res.status_code == 200
    variants = res.json()
    assert len(variants) == 2
    variant_ids = {v["id"] for v in variants}
    assert v1.json()["id"] in variant_ids
    assert v2.json()["id"] in variant_ids
    assert "selling_price" in variants[0]
    assert "stock_qty" in variants[0]


def test_cannot_create_variant_of_variant(owner_client):
    """Nested variants are rejected."""
    parent_res = _create_product(
        owner_client, name="Parent", selling_price=0, purchase_price=0, stock_qty=0
    )
    parent_id = parent_res.json()["id"]

    v1 = _create_product(owner_client, name="V1", parent_id=parent_id)
    v1_id = v1.json()["id"]

    res = _create_product(owner_client, name="V1 Sub", parent_id=v1_id)
    assert res.status_code == 400
    assert "nest" in res.json()["detail"].lower() or "top-level" in res.json()["detail"].lower()


def test_cannot_create_variant_with_invalid_parent(owner_client):
    """Parent_id that doesn't exist returns 404."""
    res = _create_product(
        owner_client,
        name="Orphan",
        parent_id="nonexistent-id-12345",
    )
    assert res.status_code == 404


def test_cannot_delete_parent_with_variants(owner_client):
    """Deleting a parent with variants is blocked."""
    parent_res = _create_product(
        owner_client, name="Parent", selling_price=0, purchase_price=0, stock_qty=0
    )
    parent_id = parent_res.json()["id"]
    _create_product(owner_client, name="V1", parent_id=parent_id)

    res = owner_client.delete(f"/products/{parent_id}")
    assert res.status_code == 400
    assert "variant" in res.json()["detail"].lower()


# ─── PRICE HISTORY TESTS ──────────────────────────────────────────


def test_price_history_seeded_on_create(owner_client):
    res = _create_product(
        owner_client,
        name="Sugar",
        selling_price=1500,
        purchase_price=1000,
    )
    product_id = res.json()["id"]

    history_res = owner_client.get(f"/products/{product_id}/price-history")
    assert history_res.status_code == 200
    data = history_res.json()
    types = {h["price_type"] for h in data["history"]}
    assert types == {"selling", "purchase"}


def test_price_history_selling_change(owner_client):
    res = _create_product(owner_client, name="A", selling_price=1000, purchase_price=700)
    product_id = res.json()["id"]

    owner_client.put(f"/products/{product_id}", json={"selling_price": 1500})

    history_res = owner_client.get(f"/products/{product_id}/price-history")
    data = history_res.json()
    selling_changes = [
        h for h in data["history"]
        if h["price_type"] == "selling" and h["old_price"] == 1000 and h["new_price"] == 1500
    ]
    assert len(selling_changes) == 1
    assert selling_changes[0]["change_percent"] == 50.0


def test_price_history_purchase_change(owner_client):
    res = _create_product(owner_client, name="B", selling_price=1000, purchase_price=700)
    product_id = res.json()["id"]

    owner_client.put(f"/products/{product_id}", json={"purchase_price": 900})

    history_res = owner_client.get(f"/products/{product_id}/price-history")
    data = history_res.json()
    purchase_changes = [
        h for h in data["history"]
        if h["price_type"] == "purchase" and h["old_price"] == 700 and h["new_price"] == 900
    ]
    assert len(purchase_changes) == 1


def test_price_history_no_change_no_log(owner_client):
    res = _create_product(owner_client, name="C", selling_price=1000, purchase_price=700)
    product_id = res.json()["id"]

    before = len(owner_client.get(f"/products/{product_id}/price-history").json()["history"])

    owner_client.put(f"/products/{product_id}", json={"selling_price": 1000})

    after = len(owner_client.get(f"/products/{product_id}/price-history").json()["history"])
    assert after == before


def test_price_history_returns_current_margin(owner_client):
    res = _create_product(owner_client, name="D", selling_price=1500, purchase_price=1000)
    product_id = res.json()["id"]

    data = owner_client.get(f"/products/{product_id}/price-history").json()
    product = data["product"]
    assert product["current_selling_price"] == 1500
    assert product["current_purchase_price"] == 1000
    assert product["current_margin_percent"] == 33.33


def test_price_history_shop_scoped(owner_client, app_client):
    res = _create_product(owner_client, name="E", selling_price=1000, purchase_price=700)
    product_id = res.json()["id"]

    app_client.post(
        "/auth/register",
        json={
            "shop_name": "Shop B",
            "full_name": "Owner B",
            "email": "owner-b@test.com",
            "password": "test1234",
        },
    )
    token_b = app_client.post(
        "/auth/login",
        data={"username": "owner-b@test.com", "password": "test1234"},
    ).json()["access_token"]

    res = app_client.get(
        f"/products/{product_id}/price-history",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert res.status_code == 404


# ─── RESTOCK TESTS ────────────────────────────────────────────────


def test_restock_adds_stock_and_batch(owner_client, sample_product):
    initial_stock = sample_product["stock_qty"]

    res = owner_client.post(
        f"/products/{sample_product['id']}/restock",
        json={"quantity": 25, "cost_per_unit": 800, "notes": "Restock from ABC"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["product"]["stock_qty"] == initial_stock + 25
    assert data["batch"]["quantity_added"] == 25
    assert data["batch"]["cost_per_unit"] == 800


def test_restock_validates_quantity(owner_client, sample_product):
    res = owner_client.post(
        f"/products/{sample_product['id']}/restock",
        json={"quantity": 0},
    )
    assert res.status_code in (400, 422)


def test_restock_creates_new_batch(owner_client, sample_product):
    from app.db.models.stock import StockBatch
    from app.db.session import SessionLocal

    db = SessionLocal()
    try:
        count_before = db.query(StockBatch).filter(
            StockBatch.product_id == sample_product["id"]
        ).count()
    finally:
        db.close()

    owner_client.post(
        f"/products/{sample_product['id']}/restock",
        json={"quantity": 10},
    )

    db = SessionLocal()
    try:
        count_after = db.query(StockBatch).filter(
            StockBatch.product_id == sample_product["id"]
        ).count()
        assert count_after == count_before + 1
    finally:
        db.close()


def test_restock_history_endpoint(owner_client, sample_product):
    owner_client.post(
        f"/products/{sample_product['id']}/restock",
        json={"quantity": 20, "cost_per_unit": 750},
    )

    res = owner_client.get(f"/products/{sample_product['id']}/restocks")
    assert res.status_code == 200
    data = res.json()
    assert "product" in data
    assert "summary" in data
    assert "batches" in data
    assert data["summary"]["total_restocks"] >= 1
    assert data["summary"]["total_quantity_restocked"] >= 50 + 20


def test_restock_history_shop_scoped(owner_client, app_client, sample_product):
    app_client.post(
        "/auth/register",
        json={
            "shop_name": "Shop B",
            "full_name": "Owner B",
            "email": "owner-b@test.com",
            "password": "test1234",
        },
    )
    token_b = app_client.post(
        "/auth/login",
        data={"username": "owner-b@test.com", "password": "test1234"},
    ).json()["access_token"]

    res = app_client.get(
        f"/products/{sample_product['id']}/restocks",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert res.status_code == 404


def test_cannot_restock_soft_deleted_product(owner_client):
    """Restock on a SOFT-deleted product (has sales) returns 400."""
    res = _create_product(owner_client, name="ToDelete", stock_qty=10)
    product_id = res.json()["id"]

    owner_client.post(
        "/sales/",
        json={"items": [{"product_id": product_id, "quantity": 1}]},
    )

    owner_client.delete(f"/products/{product_id}")

    restock_res = owner_client.post(
        f"/products/{product_id}/restock",
        json={"quantity": 10},
    )
    assert restock_res.status_code == 400
    assert "deleted" in restock_res.json()["detail"].lower()


def test_cannot_restock_hard_deleted_product(owner_client):
    """Restock on a HARD-deleted product (no sales) returns 404."""
    res = _create_product(owner_client, name="ToDeleteHard", stock_qty=10)
    product_id = res.json()["id"]

    owner_client.delete(f"/products/{product_id}")

    restock_res = owner_client.post(
        f"/products/{product_id}/restock",
        json={"quantity": 10},
    )
    assert restock_res.status_code == 404


def test_cannot_restock_parent_with_variants(owner_client):
    """Parent products with variants can't be restocked."""
    parent_res = _create_product(
        owner_client, name="Parent", selling_price=0, purchase_price=0, stock_qty=0
    )
    parent_id = parent_res.json()["id"]
    _create_product(owner_client, name="V1", parent_id=parent_id)

    res = owner_client.post(
        f"/products/{parent_id}/restock",
        json={"quantity": 10},
    )
    assert res.status_code == 400
    assert "variant" in res.json()["detail"].lower() or "parent" in res.json()["detail"].lower()


def test_sell_speed_endpoint(owner_client, sample_product):
    res = owner_client.get(f"/products/{sample_product['id']}/sell-speed")
    assert res.status_code == 200
    data = res.json()
    assert "product_id" in data
    assert "batches_analyzed" in data
    assert data["batches_analyzed"] == 0
    assert data["avg_days_to_sell"] is None


# ─── RESTOCK PREDICTION TESTS ─────────────────────────────────────


def test_restock_prediction_no_data(owner_client):
    """New product with no sales → method 'no_data'."""
    res = _create_product(owner_client, name="New Item", stock_qty=10)
    product_id = res.json()["id"]

    pred = owner_client.get(f"/products/{product_id}/restock-prediction")
    assert pred.status_code == 200
    data = pred.json()
    assert data["method"] == "no_data"
    assert data["days_until_restock"] is None


def test_restock_prediction_sales_velocity(owner_client):
    """Product with 1 batch, sells steadily → method 'sales_velocity'."""
    res = _create_product(owner_client, name="Steady", stock_qty=30)
    product_id = res.json()["id"]

    # Sell 10 units → avg 0.33/day, stock 20 → ~60 days
    _make_sale(owner_client, product_id, 10)

    pred = owner_client.get(f"/products/{product_id}/restock-prediction")
    data = pred.json()
    assert data["method"] == "sales_velocity"
    assert data["days_until_restock"] is not None


def test_restock_prediction_shop_scoped(owner_client, app_client):
    """Shop B cannot see Shop A's product prediction."""
    res = _create_product(owner_client, name="Secret", stock_qty=10)
    product_id = res.json()["id"]

    app_client.post(
        "/auth/register",
        json={
            "shop_name": "Shop B",
            "full_name": "Owner B",
            "email": "owner-b-pred@test.com",
            "password": "test1234",
        },
    )
    token_b = app_client.post(
        "/auth/login",
        data={"username": "owner-b-pred@test.com", "password": "test1234"},
    ).json()["access_token"]

    res = app_client.get(
        f"/products/{product_id}/restock-prediction",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert res.status_code == 404


def test_restock_prediction_returns_structure(owner_client):
    """Prediction response has all expected fields."""
    res = _create_product(owner_client, name="Structure Check", stock_qty=10)
    sample_product = res.json()

    pred = owner_client.get(f"/products/{sample_product['id']}/restock-prediction")
    assert pred.status_code == 200
    data = pred.json()

    assert "product_id" in data
    assert "name" in data
    assert "current_stock" in data
    assert "days_until_restock" in data
    assert "confidence" in data
    assert "method" in data


# ─── SOFT DELETE TESTS (Batch A) ─────────────────────────────────


def test_soft_delete_sets_flag_and_hides_from_default_list(owner_client):
    """PUT /products/soft-delete/{id} moves product to Deleted tab."""
    res = _create_product(owner_client, name="Soft Target", stock_qty=5)
    product_id = res.json()["id"]

    sd = owner_client.put(f"/products/soft-delete/{product_id}")
    assert sd.status_code == 200
    assert "deleted" in sd.json()["message"].lower()

    # Not in default list
    default_list = owner_client.get("/products/").json()
    assert not any(p["id"] == product_id for p in default_list)

    # Present when include_deleted=true, and flagged
    with_deleted = owner_client.get("/products/?include_deleted=true").json()
    target = next(p for p in with_deleted if p["id"] == product_id)
    assert target["is_deleted"] is True


def test_soft_delete_works_even_with_no_sales(owner_client):
    """The whole point of soft delete: recoverable without needing a sale."""
    res = _create_product(owner_client, name="Never Sold", stock_qty=3)
    product_id = res.json()["id"]

    sd = owner_client.put(f"/products/soft-delete/{product_id}")
    assert sd.status_code == 200

    # Restore brings it back
    r = owner_client.put(f"/products/restore/{product_id}")
    assert r.status_code == 200

    default_list = owner_client.get("/products/").json()
    assert any(p["id"] == product_id for p in default_list)


def test_soft_delete_is_idempotent(owner_client):
    res = _create_product(owner_client, name="Idem", stock_qty=1)
    product_id = res.json()["id"]

    owner_client.put(f"/products/soft-delete/{product_id}")
    again = owner_client.put(f"/products/soft-delete/{product_id}")
    assert again.status_code == 200
    assert "already" in again.json()["message"].lower()


def test_cashier_cannot_soft_delete(cashier_client, sample_product):
    """Soft delete is owner-only."""
    res = cashier_client.put(f"/products/soft-delete/{sample_product['id']}")
    assert res.status_code == 403


def test_permanent_delete_refuses_if_sold(owner_client, sample_product):
    """DELETE on a product with sale history → soft-deletes, flags soft_deleted=True."""
    _make_sale(owner_client, sample_product["id"], 1)

    res = owner_client.delete(f"/products/{sample_product['id']}")
    assert res.status_code == 200
    body = res.json()
    assert body["soft_deleted"] is True
    assert "sales" in body["message"].lower() or "history" in body["message"].lower()


# ─── TIER 3.1: BATCH RESTOCK ─────────────────────────────────────


def test_batch_restock_happy_path(owner_client):
    a = _create_product(owner_client, name="Batch A", stock_qty=5).json()
    b = _create_product(owner_client, name="Batch B", stock_qty=10).json()

    res = owner_client.post(
        "/products/batch-restock",
        json={
            "items": [
                {"product_id": a["id"], "quantity": 20, "cost_per_unit": 800, "notes": "From ABC"},
                {"product_id": b["id"], "quantity": 15},
            ]
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert len(body["items"]) == 2

    # Verify stock updated
    a_after = owner_client.get(f"/products/{a['id']}").json()
    b_after = owner_client.get(f"/products/{b['id']}").json()
    assert a_after["stock_qty"] == 25
    assert b_after["stock_qty"] == 25


def test_batch_restock_atomic_on_invalid_id(owner_client):
    """Any bad product_id rolls back the whole batch."""
    a = _create_product(owner_client, name="Valid P", stock_qty=5).json()

    res = owner_client.post(
        "/products/batch-restock",
        json={
            "items": [
                {"product_id": a["id"], "quantity": 10},
                {"product_id": "nonexistent-xyz", "quantity": 5},
            ]
        },
    )
    assert res.status_code == 400
    # Stock unchanged
    a_after = owner_client.get(f"/products/{a['id']}").json()
    assert a_after["stock_qty"] == 5


def test_batch_restock_rejects_negative_quantity(owner_client):
    a = _create_product(owner_client, name="Neg", stock_qty=5).json()

    res = owner_client.post(
        "/products/batch-restock",
        json={"items": [{"product_id": a["id"], "quantity": -5}]},
    )
    assert res.status_code == 422  # pydantic gt=0


def test_batch_restock_shop_scoped(owner_client, app_client):
    a = _create_product(owner_client, name="Shop A Prod", stock_qty=5).json()

    app_client.post(
        "/auth/register",
        json={
            "shop_name": "Shop B",
            "full_name": "Owner B",
            "email": "owner-b-batch@test.com",
            "password": "test1234",
        },
    )
    token_b = app_client.post(
        "/auth/login",
        data={"username": "owner-b-batch@test.com", "password": "test1234"},
    ).json()["access_token"]

    res = app_client.post(
        "/products/batch-restock",
        json={"items": [{"product_id": a["id"], "quantity": 10}]},
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert res.status_code == 400


# ─── TIER 3.2: CATEGORIES ────────────────────────────────────────


def test_list_categories_returns_distinct(owner_client):
    _create_product(owner_client, name="A", category="Food")
    _create_product(owner_client, name="B", category="Food")
    _create_product(owner_client, name="C", category="Cleaning")

    res = owner_client.get("/products/categories")
    assert res.status_code == 200
    data = res.json()
    assert isinstance(data, list)
    names = {c["name"]: c["count"] for c in data}
    assert names.get("Food") == 2
    assert names.get("Cleaning") == 1


def test_list_categories_shop_scoped(owner_client, app_client):
    _create_product(owner_client, name="A", category="Shop A Cat")

    app_client.post(
        "/auth/register",
        json={
            "shop_name": "Shop B",
            "full_name": "Owner B",
            "email": "owner-b-cats@test.com",
            "password": "test1234",
        },
    )
    token_b = app_client.post(
        "/auth/login",
        data={"username": "owner-b-cats@test.com", "password": "test1234"},
    ).json()["access_token"]

    res = app_client.get(
        "/products/categories",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert res.status_code == 200
    assert res.json() == []


# ─── TIER 3.3: /products/bulk (Variant Wizard) ───────────────────


def test_bulk_create_standalone(owner_client):
    res = owner_client.post(
        "/products/bulk",
        json={
            "name": "Standalone Item",
            "category": "Food",
            "unit": "piece",
            "has_variants": False,
            "selling_price": 1000,
            "purchase_price": 600,
            "stock_qty": 25,
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["variant_count"] == 0
    assert data["parent"]["name"] == "Standalone Item"
    assert data["parent"]["selling_price"] == 1000
    assert data["parent"]["stock_qty"] == 25


def test_bulk_create_parent_with_variants(owner_client):
    res = owner_client.post(
        "/products/bulk",
        json={
            "name": "Sugar",
            "category": "Food",
            "unit": "kg",
            "has_variants": True,
            "variants": [
                {"name": "1kg", "selling_price": 1500, "purchase_price": 1000, "stock_qty": 20},
                {"name": "2kg", "selling_price": 2800, "purchase_price": 1800, "stock_qty": 10},
                {"name": "5kg", "selling_price": 6500, "purchase_price": 4500, "stock_qty": 5},
            ],
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["variant_count"] == 3
    assert data["parent"]["name"] == "Sugar"
    assert data["parent"]["selling_price"] == 0
    assert data["parent"]["stock_qty"] == 0
    names = {v["name"] for v in data["variants"]}
    assert names == {"1kg", "2kg", "5kg"}

    # Parent should now report variant_count = 3
    parent_id = data["parent"]["id"]
    parent_res = owner_client.get(f"/products/{parent_id}")
    assert parent_res.json()["variant_count"] == 3
    assert parent_res.json()["is_parent"] is True


def test_bulk_create_rejects_empty_variants_list(owner_client):
    res = owner_client.post(
        "/products/bulk",
        json={
            "name": "Empty",
            "has_variants": True,
            "variants": [],
        },
    )
    assert res.status_code == 400


def test_bulk_create_rejects_duplicate_variant_names(owner_client):
    res = owner_client.post(
        "/products/bulk",
        json={
            "name": "Dupe",
            "has_variants": True,
            "variants": [
                {"name": "A", "selling_price": 100},
                {"name": "A", "selling_price": 200},
            ],
        },
    )
    assert res.status_code == 400
    assert "duplicate" in res.json()["detail"].lower()


def test_bulk_create_standalone_requires_price(owner_client):
    res = owner_client.post(
        "/products/bulk",
        json={
            "name": "Free",
            "has_variants": False,
            "selling_price": 0,
        },
    )
    assert res.status_code == 400


# ─── TIER 4.2: Bulk actions ──────────────────────────────────────


def test_bulk_archive(owner_client):
    a = _create_product(owner_client, name="BA1", stock_qty=5).json()
    b = _create_product(owner_client, name="BA2", stock_qty=5).json()

    res = owner_client.post(
        "/products/bulk-archive",
        json={"product_ids": [a["id"], b["id"]]},
    )
    assert res.status_code == 200
    assert res.json()["affected"] == 2

    a2 = owner_client.get(f"/products/{a['id']}").json()
    b2 = owner_client.get(f"/products/{b['id']}").json()
    assert a2["archived"] is True
    assert b2["archived"] is True


def test_bulk_soft_delete_and_restore(owner_client):
    a = _create_product(owner_client, name="BSD1", stock_qty=5).json()
    b = _create_product(owner_client, name="BSD2", stock_qty=5).json()

    sd = owner_client.post(
        "/products/bulk-soft-delete",
        json={"product_ids": [a["id"], b["id"]]},
    )
    assert sd.status_code == 200
    assert sd.json()["affected"] == 2

    # Not in default list
    default = owner_client.get("/products/").json()
    assert not any(p["id"] in (a["id"], b["id"]) for p in default)

    # Restore
    r = owner_client.post(
        "/products/bulk-restore",
        json={"product_ids": [a["id"], b["id"]]},
    )
    assert r.status_code == 200
    assert r.json()["affected"] == 2

    default = owner_client.get("/products/").json()
    assert any(p["id"] == a["id"] for p in default)


def test_bulk_actions_reject_missing_id(owner_client):
    a = _create_product(owner_client, name="BadRef", stock_qty=5).json()

    res = owner_client.post(
        "/products/bulk-archive",
        json={"product_ids": [a["id"], "nonexistent-xyz"]},
    )
    assert res.status_code == 400


def test_bulk_restock(owner_client):
    a = _create_product(owner_client, name="BR1", stock_qty=5).json()
    b = _create_product(owner_client, name="BR2", stock_qty=5).json()

    res = owner_client.post(
        "/products/bulk-restock",
        json={
            "items": [
                {"product_id": a["id"], "quantity": 20},
                {"product_id": b["id"], "quantity": 15},
            ]
        },
    )
    assert res.status_code == 200

    a2 = owner_client.get(f"/products/{a['id']}").json()
    b2 = owner_client.get(f"/products/{b['id']}").json()
    assert a2["stock_qty"] == 25
    assert b2["stock_qty"] == 20


def test_bulk_actions_shop_scoped(owner_client, app_client):
    a = _create_product(owner_client, name="ShopAProd", stock_qty=5).json()

    app_client.post(
        "/auth/register",
        json={
            "shop_name": "Shop B",
            "full_name": "Owner B",
            "email": "owner-b-bulk@test.com",
            "password": "test1234",
        },
    )
    token_b = app_client.post(
        "/auth/login",
        data={"username": "owner-b-bulk@test.com", "password": "test1234"},
    ).json()["access_token"]

    res = app_client.post(
        "/products/bulk-archive",
        json={"product_ids": [a["id"]]},
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert res.status_code == 400


def test_cashier_cannot_bulk_soft_delete(cashier_client, sample_product):
    res = cashier_client.post(
        "/products/bulk-soft-delete",
        json={"product_ids": [sample_product["id"]]},
    )
    assert res.status_code == 403


# ═════════════════════════════════════════════════════════════════
# NEW INVENTORY / PACKAGING / PRICING TESTS (Step 2.1-2.3)
# ═════════════════════════════════════════════════════════════════


def _get_retail_location(client):
    """Fetch the seeded 'retail' location id for the current shop."""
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


# ─── Enriched product output ─────────────────────────────────────


def test_product_out_includes_new_fields(owner_client):
    """ProductOut now returns pack_sizes, price_tiers, location_stock, unit_cost."""
    res = _create_product(owner_client, name="Enriched", stock_qty=0)
    data = res.json()
    assert "pack_sizes" in data
    assert "price_tiers" in data
    assert "location_stock" in data
    assert "unit_cost" in data
    # Empty on creation
    assert data["pack_sizes"] == []
    assert data["price_tiers"] == []
    assert data["unit_cost"] is None


def test_seeded_locations_exist_for_shop(owner_client):
    """Migration seeded retail + wholesale locations per shop."""
    res = owner_client.get("/inventory/locations")
    assert res.status_code == 200
    locs = res.json()
    names = {l["name"] for l in locs}
    assert "retail" in names
    assert "wholesale" in names
    # Exactly one of them is default
    defaults = [l for l in locs if l["is_default"]]
    assert len(defaults) == 1
    assert defaults[0]["name"] == "retail"


# ─── Pack sizes & price tiers via create_product ─────────────────


def test_create_product_with_pack_sizes_and_tiers(owner_client):
    """POST /products/ accepts nested pack_sizes and price_tiers."""
    res = owner_client.post(
        "/products/",
        json={
            "name": "Soda",
            "category": "Drinks",
            "type": "variant",
            "unit": "piece",
            "selling_price": 0,
            "purchase_price": 0,
            "stock_qty": 0,
            "pack_sizes": [
                {"name": "carton", "base_quantity": 12},
                {"name": "case", "base_quantity": 24},
            ],
            "price_tiers": [
                {"tier": "retail", "price": 500},
                {"tier": "wholesale", "price": 480},
            ],
        },
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert len(data["pack_sizes"]) == 2
    pack_names = {p["name"] for p in data["pack_sizes"]}
    assert pack_names == {"carton", "case"}
    assert len(data["price_tiers"]) == 2
    tiers = {t["tier"] for t in data["price_tiers"]}
    assert tiers == {"retail", "wholesale"}


def test_create_product_rejects_invalid_pack_quantity(owner_client):
    """Pack base_quantity must be > 0."""
    res = owner_client.post(
        "/products/",
        json={
            "name": "BadPack",
            "type": "variant",
            "unit": "piece",
            "pack_sizes": [{"name": "carton", "base_quantity": 0}],
        },
    )
    assert res.status_code == 422  # pydantic gt=0


def test_create_product_rejects_invalid_tier(owner_client):
    """Price tier must be 'retail' or 'wholesale'."""
    res = owner_client.post(
        "/products/",
        json={
            "name": "BadTier",
            "type": "variant",
            "unit": "piece",
            "price_tiers": [{"tier": "vip", "price": 100}],
        },
    )
    assert res.status_code == 422


def test_create_product_rejects_foreign_pack_size_id(owner_client):
    """A price_tier pointing at another product's pack_size is rejected."""
    a = owner_client.post(
        "/products/",
        json={
            "name": "ProductA",
            "type": "variant",
            "unit": "piece",
            "pack_sizes": [{"name": "carton", "base_quantity": 12}],
        },
    ).json()
    foreign_pack_id = a["pack_sizes"][0]["id"]

    res = owner_client.post(
        "/products/",
        json={
            "name": "ProductB",
            "type": "variant",
            "unit": "piece",
            "price_tiers": [
                {"tier": "retail", "price": 100, "pack_size_id": foreign_pack_id}
            ],
        },
    )
    assert res.status_code == 400
    assert "pack_size_id" in res.json()["detail"].lower()


# ─── Unit-cost derivation via intake ─────────────────────────────


def test_intake_derives_unit_cost(owner_client):
    """Intake with pack_quantity + total_cost → derived unit cost, shown on product."""
    product = _create_product(
        owner_client,
        name="Intake Product",
        stock_qty=0,
        pack_sizes=[{"name": "carton", "base_quantity": 12}],
    ).json()
    pack_id = product["pack_sizes"][0]["id"]
    retail_id = _get_retail_location(owner_client)

    res = owner_client.post(
        "/inventory/intake",
        json={
            "product_id": product["id"],
            "location_id": retail_id,
            "pack_size_id": pack_id,
            "pack_quantity": 2,
            "total_cost": 24000,
        },
    )
    assert res.status_code == 200, res.text
    data = res.json()
    # 2 cartons * 12 pieces = 24 base units; 24000 / 24 = 1000 per piece
    assert data["quantity_base"] == 24
    assert data["unit_cost"] == 1000.0
    assert data["total_cost"] == 24000
    assert data["new_balance"] == 24

    # Product now exposes the derived unit_cost
    product_after = owner_client.get(f"/products/{product['id']}").json()
    assert product_after["unit_cost"] == 1000.0
    # location_stock shows the 24 units at retail
    loc_stock = {ls["location_name"]: ls["quantity"] for ls in product_after["location_stock"]}
    assert loc_stock.get("retail") == 24


def test_intake_without_pack_uses_base_units(owner_client):
    """No pack_size_id → pack_quantity is treated as base units."""
    product = _create_product(owner_client, name="BulkIntake", stock_qty=0).json()
    retail_id = _get_retail_location(owner_client)

    res = owner_client.post(
        "/inventory/intake",
        json={
            "product_id": product["id"],
            "location_id": retail_id,
            "pack_quantity": 10,
            "total_cost": 5000,
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["quantity_base"] == 10
    assert data["unit_cost"] == 500.0


def test_intake_requires_total_cost(owner_client):
    """total_cost is mandatory; omitting it → 422."""
    product = _create_product(owner_client, name="NoCost", stock_qty=0).json()
    retail_id = _get_retail_location(owner_client)

    res = owner_client.post(
        "/inventory/intake",
        json={
            "product_id": product["id"],
            "location_id": retail_id,
            "pack_quantity": 5,
        },
    )
    assert res.status_code == 422


def test_intake_rejects_zero_cost_ok_but_negative_rejected(owner_client):
    """total_cost=0 is allowed (e.g. free sample); negative is not."""
    product = _create_product(owner_client, name="FreeSample", stock_qty=0).json()
    retail_id = _get_retail_location(owner_client)

    res = owner_client.post(
        "/inventory/intake",
        json={
            "product_id": product["id"],
            "location_id": retail_id,
            "pack_quantity": 5,
            "total_cost": -1,
        },
    )
    assert res.status_code == 422


def test_intake_shop_scoped(owner_client, app_client):
    """Shop B cannot intake stock into Shop A's product."""
    product = _create_product(owner_client, name="ShopAOnly", stock_qty=0).json()
    # Fetch shop A's retail location id
    retail_id = _get_retail_location(owner_client)

    app_client.post(
        "/auth/register",
        json={
            "shop_name": "Shop B",
            "full_name": "Owner B",
            "email": "owner-b-intake@test.com",
            "password": "test1234",
        },
    )
    token_b = app_client.post(
        "/auth/login",
        data={"username": "owner-b-intake@test.com", "password": "test1234"},
    ).json()["access_token"]

    res = app_client.post(
        "/inventory/intake",
        json={
            "product_id": product["id"],
            "location_id": retail_id,
            "pack_quantity": 10,
            "total_cost": 1000,
        },
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert res.status_code in (400, 404)


# ─── Search & pagination ─────────────────────────────────────────


def test_products_search_by_name(owner_client):
    _create_product(owner_client, name="Mango Juice", stock_qty=1)
    _create_product(owner_client, name="Orange Soda", stock_qty=1)
    _create_product(owner_client, name="Apple Cider", stock_qty=1)

    res = owner_client.get("/products/?q=mango")
    assert res.status_code == 200
    data = res.json()
    names = [p["name"] for p in data]
    assert "Mango Juice" in names
    assert "Orange Soda" not in names


def test_products_search_by_category(owner_client):
    _create_product(owner_client, name="X", category="Beverages", stock_qty=1)
    _create_product(owner_client, name="Y", category="Snacks", stock_qty=1)

    res = owner_client.get("/products/?q=beverage")
    assert res.status_code == 200
    names = [p["name"] for p in res.json()]
    assert "X" in names
    assert "Y" not in names


def test_products_pagination_limit_offset(owner_client):
    # Create 5 products with predictable names
    for i in range(5):
        _create_product(owner_client, name=f"PagingItem {i}", stock_qty=1)

    page1 = owner_client.get("/products/?limit=2&offset=0&q=PagingItem").json()
    page2 = owner_client.get("/products/?limit=2&offset=2&q=PagingItem").json()
    page3 = owner_client.get("/products/?limit=2&offset=4&q=PagingItem").json()

    assert len(page1) == 2
    assert len(page2) == 2
    assert len(page3) == 1
    all_ids = {p["id"] for p in page1 + page2 + page3}
    assert len(all_ids) == 5


def test_products_no_limit_returns_all(owner_client):
    """Backward compatibility: no limit param → all rows (existing frontend)."""
    for i in range(3):
        _create_product(owner_client, name=f"NoLimit {i}", stock_qty=1)

    res = owner_client.get("/products/?q=NoLimit")
    assert res.status_code == 200
    assert len(res.json()) == 3


def test_products_search_is_shop_scoped(owner_client, app_client):
    """Search only sees the current shop's products."""
    _create_product(owner_client, name="ShopAUnique", stock_qty=1)

    app_client.post(
        "/auth/register",
        json={
            "shop_name": "Shop B",
            "full_name": "Owner B",
            "email": "owner-b-search@test.com",
            "password": "test1234",
        },
    )
    token_b = app_client.post(
        "/auth/login",
        data={"username": "owner-b-search@test.com", "password": "test1234"},
    ).json()["access_token"]

    res = app_client.get(
        "/products/?q=ShopAUnique",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert res.status_code == 200
    assert res.json() == []


# ─── Location CRUD via inventory API ─────────────────────────────


def test_create_custom_location(owner_client):
    res = owner_client.post(
        "/inventory/locations",
        json={"name": "store-a", "is_default": False},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["name"] == "store-a"
    assert data["is_default"] is False

    locs = owner_client.get("/inventory/locations").json()
    assert any(l["name"] == "store-a" for l in locs)


def test_create_duplicate_location_rejected(owner_client):
    owner_client.post("/inventory/locations", json={"name": "store-x"})
    res = owner_client.post("/inventory/locations", json={"name": "store-x"})
    assert res.status_code == 400
    assert "exists" in res.json()["detail"].lower()


def test_cashier_cannot_create_location(cashier_client):
    res = cashier_client.post(
        "/inventory/locations",
        json={"name": "store-cashier"},
    )
    assert res.status_code == 403
