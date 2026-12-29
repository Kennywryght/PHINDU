"""Tests for inventory: locations, intake, transfers, movements, stock limits."""


def _get_location_id(client, name):
    """Fetch a seeded location id by name for the current shop."""
    res = client.get("/inventory/locations")
    assert res.status_code == 200, res.text
    locs = res.json()
    match = next((l for l in locs if l["name"] == name), None)
    assert match is not None, f"Seeded location '{name}' missing"
    return match["id"]


def _get_retail_location(client):
    return _get_location_id(client, "retail")


def _get_wholesale_location(client):
    return _get_location_id(client, "wholesale")


def _make_pack_product(client, *, name, pack_name="carton", pack_size=12):
    """Create a product with one pack size; return (product_id, pack_id)."""
    res = client.post(
        "/products/",
        json={
            "name": name,
            "category": "Test",
            "type": "variant",
            "unit": "piece",
            "stock_qty": 0,
            "pack_sizes": [{"name": pack_name, "base_quantity": pack_size}],
        },
    )
    assert res.status_code == 200, res.text
    product = res.json()
    return product["id"], product["pack_sizes"][0]["id"]


def _balance(client, product_id, location_id):
    """Read a single (product, location) balance; 0 if not yet present."""
    res = client.get(f"/inventory/balances?product_id={product_id}")
    assert res.status_code == 200, res.text
    for b in res.json():
        if b["location_id"] == location_id:
            return b["quantity"]
    return 0


# ─── Locations ────────────────────────────────────────────────────


def test_seeded_locations_exist(owner_client):
    """Migration seeds retail (default) + wholesale per shop."""
    res = owner_client.get("/inventory/locations")
    assert res.status_code == 200
    locs = res.json()
    names = {l["name"] for l in locs}
    assert "retail" in names
    assert "wholesale" in names
    defaults = [l for l in locs if l["is_default"]]
    assert len(defaults) == 1
    assert defaults[0]["name"] == "retail"


def test_create_custom_location(owner_client):
    res = owner_client.post(
        "/inventory/locations",
        json={"name": "store-a", "is_default": False},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["name"] == "store-a"
    assert body["is_default"] is False

    locs = owner_client.get("/inventory/locations").json()
    assert any(l["name"] == "store-a" for l in locs)


def test_create_duplicate_location_rejected(owner_client):
    owner_client.post("/inventory/locations", json={"name": "store-x"})
    res = owner_client.post("/inventory/locations", json={"name": "store-x"})
    assert res.status_code == 400
    assert "exists" in res.json()["detail"].lower()


def test_cashier_cannot_create_location(cashier_client):
    res = cashier_client.post("/inventory/locations", json={"name": "x"})
    assert res.status_code == 403


def test_locations_shop_scoped(owner_client, app_client):
    """Shop B doesn't see Shop A's custom locations."""
    owner_client.post("/inventory/locations", json={"name": "shop-a-only"})

    app_client.post(
        "/auth/register",
        json={
            "shop_name": "Shop B",
            "full_name": "Owner B",
            "email": "owner-b-loc@test.com",
            "password": "test1234",
        },
    )
    token_b = app_client.post(
        "/auth/login",
        data={"username": "owner-b-loc@test.com", "password": "test1234"},
    ).json()["access_token"]

    res = app_client.get(
        "/inventory/locations",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert res.status_code == 200
    names = {l["name"] for l in res.json()}
    assert "shop-a-only" not in names
    # Shop B still has its own seeded locations
    assert "retail" in names
    assert "wholesale" in names


# ─── Intake ──────────────────────────────────────────────────────


def test_intake_derives_unit_cost(owner_client):
    """2 cartons × 12 pieces, total 24000 → unit_cost 1000, balance 24."""
    product_id, pack_id = _make_pack_product(owner_client, name="IntakeSoda")
    retail_id = _get_retail_location(owner_client)

    res = owner_client.post(
        "/inventory/intake",
        json={
            "product_id": product_id,
            "location_id": retail_id,
            "pack_size_id": pack_id,
            "pack_quantity": 2,
            "total_cost": 24000,
        },
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["quantity_base"] == 24
    assert data["unit_cost"] == 1000.0
    assert data["total_cost"] == 24000
    assert data["new_balance"] == 24

    assert _balance(owner_client, product_id, retail_id) == 24


def test_intake_without_pack_uses_base_units(owner_client):
    """No pack_size_id → pack_quantity is in base units, base_per_pack = 1."""
    product_id, _ = _make_pack_product(owner_client, name="BulkIntake")
    retail_id = _get_retail_location(owner_client)

    res = owner_client.post(
        "/inventory/intake",
        json={
            "product_id": product_id,
            "location_id": retail_id,
            "pack_quantity": 10,
            "total_cost": 5000,
        },
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["quantity_base"] == 10
    assert data["unit_cost"] == 500.0


def test_intake_updates_legacy_stock_qty(owner_client):
    """Product.stock_qty stays in sync with base units added."""
    product_id, pack_id = _make_pack_product(owner_client, name="SyncedStock")
    retail_id = _get_retail_location(owner_client)

    owner_client.post(
        "/inventory/intake",
        json={
            "product_id": product_id,
            "location_id": retail_id,
            "pack_size_id": pack_id,
            "pack_quantity": 3,
            "total_cost": 18000,
        },
    )
    product = owner_client.get(f"/products/{product_id}").json()
    assert product["stock_qty"] == 36  # 3 × 12


def test_intake_requires_total_cost(owner_client):
    product_id, _ = _make_pack_product(owner_client, name="NoCost")
    retail_id = _get_retail_location(owner_client)

    res = owner_client.post(
        "/inventory/intake",
        json={
            "product_id": product_id,
            "location_id": retail_id,
            "pack_quantity": 5,
        },
    )
    assert res.status_code == 422  # missing required field


def test_intake_rejects_negative_cost(owner_client):
    product_id, _ = _make_pack_product(owner_client, name="NegCost")
    retail_id = _get_retail_location(owner_client)

    res = owner_client.post(
        "/inventory/intake",
        json={
            "product_id": product_id,
            "location_id": retail_id,
            "pack_quantity": 5,
            "total_cost": -1,
        },
    )
    assert res.status_code == 422


def test_intake_rejects_zero_quantity(owner_client):
    product_id, _ = _make_pack_product(owner_client, name="ZeroQty")
    retail_id = _get_retail_location(owner_client)

    res = owner_client.post(
        "/inventory/intake",
        json={
            "product_id": product_id,
            "location_id": retail_id,
            "pack_quantity": 0,
            "total_cost": 100,
        },
    )
    assert res.status_code == 422


def test_intake_rejects_unknown_location(owner_client):
    product_id, _ = _make_pack_product(owner_client, name="BadLoc")

    res = owner_client.post(
        "/inventory/intake",
        json={
            "product_id": product_id,
            "location_id": "nonexistent-location",
            "pack_quantity": 5,
            "total_cost": 100,
        },
    )
    assert res.status_code == 404


def test_intake_rejects_foreign_pack_size(owner_client):
    """pack_size_id from another product → 400."""
    other_product_id, other_pack_id = _make_pack_product(
        owner_client, name="OtherProduct"
    )
    product_id, _ = _make_pack_product(owner_client, name="TargetProduct")
    retail_id = _get_retail_location(owner_client)

    res = owner_client.post(
        "/inventory/intake",
        json={
            "product_id": product_id,
            "location_id": retail_id,
            "pack_size_id": other_pack_id,
            "pack_quantity": 1,
            "total_cost": 1000,
        },
    )
    assert res.status_code == 400
    assert "pack_size" in res.json()["detail"].lower()


def test_intake_shop_scoped(owner_client, app_client):
    """Shop B cannot intake into Shop A's product/location."""
    product_id, _ = _make_pack_product(owner_client, name="ShopAStock")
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
            "product_id": product_id,
            "location_id": retail_id,
            "pack_quantity": 5,
            "total_cost": 1000,
        },
        headers={"Authorization": f"Bearer {token_b}"},
    )
    # Product not found in shop B → 404; or location not found → 404
    assert res.status_code == 404


# ─── Transfers ───────────────────────────────────────────────────


def _seed_stock(client, product_id, pack_id, location_id, packs, cost_per_pack=12000):
    res = client.post(
        "/inventory/intake",
        json={
            "product_id": product_id,
            "location_id": location_id,
            "pack_size_id": pack_id,
            "pack_quantity": packs,
            "total_cost": packs * cost_per_pack,
        },
    )
    assert res.status_code == 200, res.text


def test_transfer_moves_stock_between_locations(owner_client):
    """Wholesale → retail, 1 carton: source -12, destination +12."""
    product_id, pack_id = _make_pack_product(owner_client, name="TransferBasic")
    retail_id = _get_retail_location(owner_client)
    wholesale_id = _get_wholesale_location(owner_client)
    _seed_stock(owner_client, product_id, pack_id, wholesale_id, packs=3)

    res = owner_client.post(
        "/inventory/transfer",
        json={
            "product_id": product_id,
            "from_location_id": wholesale_id,
            "to_location_id": retail_id,
            "pack_size_id": pack_id,
            "pack_quantity": 1,
            "note": "Open 1 carton at retail",
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()

    assert body["quantity_base"] == 12
    assert body["from_balance_after"] == 24  # 36 - 12
    assert body["to_balance_after"] == 12

    assert _balance(owner_client, product_id, wholesale_id) == 24
    assert _balance(owner_client, product_id, retail_id) == 12


def test_transfer_creates_paired_movements(owner_client):
    """Transfer writes transfer_out + transfer_in linked by reference_id."""
    product_id, pack_id = _make_pack_product(owner_client, name="TransferPaired")
    retail_id = _get_retail_location(owner_client)
    wholesale_id = _get_wholesale_location(owner_client)
    _seed_stock(owner_client, product_id, pack_id, wholesale_id, packs=2)

    res = owner_client.post(
        "/inventory/transfer",
        json={
            "product_id": product_id,
            "from_location_id": wholesale_id,
            "to_location_id": retail_id,
            "pack_size_id": pack_id,
            "pack_quantity": 1,
        },
    )
    assert res.status_code == 200
    body = res.json()

    from_id = body["from_movement_id"]
    to_id = body["to_movement_id"]
    assert from_id != to_id

    # Fetch both legs by reference_id
    mv_res = owner_client.get(
        f"/inventory/movements?product_id={product_id}"
    )
    assert mv_res.status_code == 200
    movements = mv_res.json()
    legs = [m for m in movements if m["id"] in (from_id, to_id)]
    assert len(legs) == 2

    out_leg = next(m for m in legs if m["movement_type"] == "transfer_out")
    in_leg = next(m for m in legs if m["movement_type"] == "transfer_in")
    assert out_leg["quantity"] == -12
    assert in_leg["quantity"] == 12
    assert out_leg["reference_id"] == in_leg["reference_id"]


def test_transfer_open_pack_flag_recorded_in_note(owner_client):
    """open_pack=True annotates the transfer_in movement note."""
    product_id, pack_id = _make_pack_product(owner_client, name="OpenPack")
    retail_id = _get_retail_location(owner_client)
    wholesale_id = _get_wholesale_location(owner_client)
    _seed_stock(owner_client, product_id, pack_id, wholesale_id, packs=1)

    res = owner_client.post(
        "/inventory/transfer",
        json={
            "product_id": product_id,
            "from_location_id": wholesale_id,
            "to_location_id": retail_id,
            "pack_size_id": pack_id,
            "pack_quantity": 1,
            "open_pack": True,
        },
    )
    assert res.status_code == 200
    in_id = res.json()["to_movement_id"]

    mv_res = owner_client.get(f"/inventory/movements?product_id={product_id}")
    movements = mv_res.json()
    in_leg = next(m for m in movements if m["id"] == in_id)
    assert in_leg["note"] is not None
    assert "open_pack" in in_leg["note"].lower()


def test_transfer_rejects_insufficient_source_stock(owner_client):
    """Source has 12; trying to transfer 24 → 400; balances unchanged."""
    product_id, pack_id = _make_pack_product(owner_client, name="InsufficientSrc")
    retail_id = _get_retail_location(owner_client)
    wholesale_id = _get_wholesale_location(owner_client)
    _seed_stock(owner_client, product_id, pack_id, wholesale_id, packs=1)  # 12

    res = owner_client.post(
        "/inventory/transfer",
        json={
            "product_id": product_id,
            "from_location_id": wholesale_id,
            "to_location_id": retail_id,
            "pack_size_id": pack_id,
            "pack_quantity": 2,  # 24 > 12
        },
    )
    assert res.status_code == 400
    assert "stock" in res.json()["detail"].lower()

    assert _balance(owner_client, product_id, wholesale_id) == 12
    assert _balance(owner_client, product_id, retail_id) == 0


def test_transfer_rejects_same_location(owner_client):
    product_id, pack_id = _make_pack_product(owner_client, name="SameLoc")
    retail_id = _get_retail_location(owner_client)

    res = owner_client.post(
        "/inventory/transfer",
        json={
            "product_id": product_id,
            "from_location_id": retail_id,
            "to_location_id": retail_id,
            "pack_size_id": pack_id,
            "pack_quantity": 1,
        },
    )
    assert res.status_code == 400
    assert "differ" in res.json()["detail"].lower()


def test_transfer_rejects_unknown_destination(owner_client):
    product_id, pack_id = _make_pack_product(owner_client, name="BadDst")
    wholesale_id = _get_wholesale_location(owner_client)
    _seed_stock(owner_client, product_id, pack_id, wholesale_id, packs=1)

    res = owner_client.post(
        "/inventory/transfer",
        json={
            "product_id": product_id,
            "from_location_id": wholesale_id,
            "to_location_id": "nonexistent-loc",
            "pack_size_id": pack_id,
            "pack_quantity": 1,
        },
    )
    assert res.status_code == 404


def test_transfer_cashier_forbidden(cashier_client, owner_client):
    """Cashier cannot call /inventory/transfer."""
    product_id, pack_id = _make_pack_product(owner_client, name="CashierDeny")
    wholesale_id = _get_wholesale_location(owner_client)
    retail_id = _get_retail_location(owner_client)
    _seed_stock(owner_client, product_id, pack_id, wholesale_id, packs=1)

    res = cashier_client.post(
        "/inventory/transfer",
        json={
            "product_id": product_id,
            "from_location_id": wholesale_id,
            "to_location_id": retail_id,
            "pack_size_id": pack_id,
            "pack_quantity": 1,
        },
    )
    assert res.status_code == 403


# ─── Balances endpoint ───────────────────────────────────────────


def test_balances_list_all_for_product(owner_client):
    product_id, pack_id = _make_pack_product(owner_client, name="MultiLocBalance")
    retail_id = _get_retail_location(owner_client)
    wholesale_id = _get_wholesale_location(owner_client)
    _seed_stock(owner_client, product_id, pack_id, retail_id, packs=1)
    _seed_stock(owner_client, product_id, pack_id, wholesale_id, packs=2)

    res = owner_client.get(f"/inventory/balances?product_id={product_id}")
    assert res.status_code == 200
    balances = res.json()
    by_name = {b["location_name"]: b["quantity"] for b in balances}
    assert by_name["retail"] == 12
    assert by_name["wholesale"] == 24


# ─── Movement history ────────────────────────────────────────────


def test_movements_filter_by_product(owner_client):
    p1_id, p1_pack = _make_pack_product(owner_client, name="MvP1")
    p2_id, p2_pack = _make_pack_product(owner_client, name="MvP2")
    retail_id = _get_retail_location(owner_client)
    _seed_stock(owner_client, p1_id, p1_pack, retail_id, packs=1)
    _seed_stock(owner_client, p2_id, p2_pack, retail_id, packs=1)

    res = owner_client.get(f"/inventory/movements?product_id={p1_id}")
    assert res.status_code == 200
    ids = {m["product_id"] for m in res.json()}
    assert ids == {p1_id}


def test_movements_filter_by_type(owner_client):
    product_id, pack_id = _make_pack_product(owner_client, name="MvType")
    retail_id = _get_retail_location(owner_client)
    wholesale_id = _get_wholesale_location(owner_client)
    _seed_stock(owner_client, product_id, pack_id, wholesale_id, packs=2)

    owner_client.post(
        "/inventory/transfer",
        json={
            "product_id": product_id,
            "from_location_id": wholesale_id,
            "to_location_id": retail_id,
            "pack_size_id": pack_id,
            "pack_quantity": 1,
        },
    )

    intakes = owner_client.get(
        f"/inventory/movements?product_id={product_id}&movement_type=intake"
    ).json()
    assert all(m["movement_type"] == "intake" for m in intakes)

    outs = owner_client.get(
        f"/inventory/movements?product_id={product_id}&movement_type=transfer_out"
    ).json()
    assert len(outs) == 1
    assert outs[0]["quantity"] == -12


def test_movements_pagination(owner_client):
    product_id, pack_id = _make_pack_product(owner_client, name="MvPaging")
    retail_id = _get_retail_location(owner_client)
    # 5 separate intakes → 5 movements
    for _ in range(5):
        _seed_stock(owner_client, product_id, pack_id, retail_id, packs=1)

    page1 = owner_client.get(
        f"/inventory/movements?product_id={product_id}&limit=2&offset=0"
    ).json()
    page2 = owner_client.get(
        f"/inventory/movements?product_id={product_id}&limit=2&offset=2"
    ).json()
    assert len(page1) == 2
    assert len(page2) == 2
    assert {m["id"] for m in page1}.isdisjoint({m["id"] for m in page2})


def test_movements_shop_scoped(owner_client, app_client):
    product_id, pack_id = _make_pack_product(owner_client, name="MvScoped")
    retail_id = _get_retail_location(owner_client)
    _seed_stock(owner_client, product_id, pack_id, retail_id, packs=1)

    app_client.post(
        "/auth/register",
        json={
            "shop_name": "Shop B",
            "full_name": "Owner B",
            "email": "owner-b-mv@test.com",
            "password": "test1234",
        },
    )
    token_b = app_client.post(
        "/auth/login",
        data={"username": "owner-b-mv@test.com", "password": "test1234"},
    ).json()["access_token"]

    res = app_client.get(
        f"/inventory/movements?product_id={product_id}",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert res.status_code == 200
    assert res.json() == []


# ─── Movement intake costing ─────────────────────────────────────


def test_intake_movement_records_cost_and_pack(owner_client):
    """The intake StockMovement row stores pack_size_id, pack_quantity, total_cost."""
    product_id, pack_id = _make_pack_product(owner_client, name="IntakeAudit")
    retail_id = _get_retail_location(owner_client)

    res = owner_client.post(
        "/inventory/intake",
        json={
            "product_id": product_id,
            "location_id": retail_id,
            "pack_size_id": pack_id,
            "pack_quantity": 4,
            "total_cost": 48000,
            "note": "Shipment #42",
        },
    )
    assert res.status_code == 200
    mv_id = res.json()["movement_id"]

    movements = owner_client.get(f"/inventory/movements?product_id={product_id}").json()
    mv = next(m for m in movements if m["id"] == mv_id)
    assert mv["movement_type"] == "intake"
    assert mv["pack_size_id"] == pack_id
    assert mv["pack_quantity"] == 4
    assert mv["total_cost"] == 48000
    assert mv["note"] == "Shipment #42"
    assert mv["quantity"] == 48  # 4 × 12


# ─── Multi-step flow (intake → transfer → verify balances) ───────


def test_full_inventory_flow(owner_client):
    """End-to-end: intake at wholesale → transfer to retail → balances match."""
    product_id, pack_id = _make_pack_product(
        owner_client, name="FullFlow", pack_size=6
    )
    retail_id = _get_retail_location(owner_client)
    wholesale_id = _get_wholesale_location(owner_client)

    # 1. Intake 5 cartons at wholesale (30 base)
    r1 = owner_client.post(
        "/inventory/intake",
        json={
            "product_id": product_id,
            "location_id": wholesale_id,
            "pack_size_id": pack_id,
            "pack_quantity": 5,
            "total_cost": 30000,
        },
    )
    assert r1.status_code == 200

    # 2. Transfer 2 cartons wholesale → retail (12 base)
    r2 = owner_client.post(
        "/inventory/transfer",
        json={
            "product_id": product_id,
            "from_location_id": wholesale_id,
            "to_location_id": retail_id,
            "pack_size_id": pack_id,
            "pack_quantity": 2,
            "open_pack": True,
        },
    )
    assert r2.status_code == 200
    body = r2.json()
    assert body["quantity_base"] == 12
    assert body["from_balance_after"] == 18  # 30 - 12
    assert body["to_balance_after"] == 12

    # 3. Verify both balances
    assert _balance(owner_client, product_id, wholesale_id) == 18
    assert _balance(owner_client, product_id, retail_id) == 12

    # 4. Verify audit trail has 3 movements (1 intake + 2 transfer legs)
    movements = owner_client.get(f"/inventory/movements?product_id={product_id}").json()
    assert len(movements) == 3
    types = [m["movement_type"] for m in movements]
    assert types.count("intake") == 1
    assert types.count("transfer_out") == 1
    assert types.count("transfer_in") == 1
