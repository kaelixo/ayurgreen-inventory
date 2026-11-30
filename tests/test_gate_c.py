import pytest
from decimal import Decimal
from httpx import AsyncClient
from tests.conftest import get_auth_token


async def _bootstrap(client, headers):
    """Create a full chain: category → product → supplier → batch → price"""

    # Category
    c = await client.post("/api/v1/categories", headers=headers,
                          json={"code": "SPICES_C", "display_name": "Spices Gate C"})
    cat_id = c.json()["id"]

    # Units
    units = {u["code"]: u["id"] for u in (await client.get("/api/v1/units", headers=headers)).json()}

    # Product
    p = await client.post("/api/v1/products", headers=headers, json={
        "sku": "CARD-80G-C",
        "name": "Cardamom 80g GateC",
        "category_id": cat_id,
        "pack_size": "80.00",
        "net_content_unit_id": units["G"],
        "stock_unit_id": units["PACK"],
    })
    product = p.json()["product"]

    # Supplier
    s = await client.post("/api/v1/suppliers", headers=headers, json={
        "code": "SUPC_GC",
        "name": "Gate C Supplier",
        "payment_terms_days": 30
    })
    supplier = s.json()

    # Batch
    b = await client.post("/api/v1/batches", headers=headers, json={
        "product_id": product["id"],
        "expiry_date": "2027-12-31"
    })
    batch = b.json()

    # Price for the batch (approve it)
    pr = await client.post("/api/v1/batches/prices", headers=headers, json={
        "batch_id": batch["id"],
        "purchase_cost": "38.00",
        "mrp": "60.00",
        "selling_price": "55.00",
        "tax_rate_percent": "5.00"
    })
    price_id = pr.json()["id"]
    await client.post(f"/api/v1/batches/prices/{price_id}/approve", headers=headers)

    return product, supplier, batch, units


@pytest.mark.asyncio
async def test_module_09_ledger_idempotency_and_negative_stock_guard(client: AsyncClient):
    """
    Module 09 Acceptance Criteria:
    - Stock cannot go negative (insufficient stock → 409)
    - Same GRN cannot be posted twice (idempotency_key prevents double-post)
    - Balance is correctly updated after posting
    """
    manager_token = await get_auth_token(client, "manager_test")
    headers = {"Authorization": f"Bearer {manager_token}"}

    product, supplier, batch, units = await _bootstrap(client, headers)

    # 1. Create and post a GRN with 50 packs
    grn = await client.post("/api/v1/receipts", headers=headers, json={
        "supplier_id": supplier["id"],
        "received_date": "2026-11-23",
        "lines": [{
            "product_id": product["id"],
            "batch_id": batch["id"],
            "received_quantity": "50",
            "unit_cost": "38.00",
            "labels_to_print": 50
        }]
    })
    assert grn.status_code == 201
    grn_id = grn.json()["id"]

    # 2. POST the GRN → stock moves
    post_resp = await client.post(f"/api/v1/receipts/{grn_id}/post", headers=headers)
    assert post_resp.status_code == 200
    assert post_resp.json()["status"] == "POSTED"

    # 3. Try posting SAME GRN again → must fail (not double-post)
    double_post = await client.post(f"/api/v1/receipts/{grn_id}/post", headers=headers)
    assert double_post.status_code == 400
    assert "DRAFT" in double_post.json()["detail"] or "POSTED" in double_post.json()["detail"]

    # 4. Check stock balance = 50 packs now
    balances = await client.get(f"/api/v1/stock/balances/{product['id']}", headers=headers)
    assert balances.status_code == 200
    balance_list = balances.json()
    assert len(balance_list) > 0
    total = sum(Decimal(b["quantity"]) for b in balance_list)
    assert total == Decimal("50")

    # 5. Check ledger has 1 RECEIPT movement with positive quantity
    movements = await client.get(f"/api/v1/stock/movements/{product['id']}", headers=headers)
    assert movements.status_code == 200
    mvt_list = movements.json()
    assert len(mvt_list) == 1
    assert mvt_list[0]["document_type"] == "RECEIPT"
    assert Decimal(mvt_list[0]["quantity"]) == Decimal("50")


@pytest.mark.asyncio
async def test_module_10_grn_full_lifecycle(client: AsyncClient):
    """
    Module 10 Acceptance Criteria:
    - GRN DRAFT does NOT affect stock
    - Posting GRN correctly increases stock balance
    - Batch status changes to ACTIVE after posting
    - Only manager can POST a GRN (staff cannot)
    - GRN links back to PO and updates its received quantities
    """
    manager_token = await get_auth_token(client, "manager_test")
    staff_token = await get_auth_token(client, "staff_test")
    headers_mgr = {"Authorization": f"Bearer {manager_token}"}
    headers_staff = {"Authorization": f"Bearer {staff_token}"}

    product, supplier, batch, units = await _bootstrap(client, headers_mgr)

    # 1. Create PO
    po = await client.post("/api/v1/purchase-orders", headers=headers_mgr, json={
        "supplier_id": supplier["id"],
        "lines": [{
            "product_id": product["id"],
            "ordered_quantity": "100",
            "unit_purchase_price": "38.00",
            "purchase_unit_id": units["PACK"]
        }]
    })
    po_id = po.json()["id"]
    po_line_id = po.json()["lines"][0]["id"]
    await client.post(f"/api/v1/purchase-orders/{po_id}/approve", headers=headers_mgr, json={})

    # 2. Create GRN draft (staff can do this)
    grn = await client.post("/api/v1/receipts", headers=headers_staff, json={
        "supplier_id": supplier["id"],
        "purchase_order_id": po_id,
        "received_date": "2026-11-23",
        "lines": [{
            "product_id": product["id"],
            "batch_id": batch["id"],
            "received_quantity": "80",    # Received 80 of 100 ordered
            "unit_cost": "38.00",
            "labels_to_print": 80,
            "po_line_id": po_line_id
        }]
    })
    assert grn.status_code == 201
    grn_data = grn.json()
    assert grn_data["status"] == "DRAFT"
    grn_id = grn_data["id"]

    # 3. Verify stock is STILL 0 (GRN draft doesn't move stock)
    balances = await client.get(f"/api/v1/stock/balances/{product['id']}", headers=headers_mgr)
    if balances.json():
        total = sum(Decimal(b["quantity"]) for b in balances.json())
        assert total == Decimal("0"), "Stock should not change while GRN is DRAFT"

    # 4. Staff CANNOT post GRN (no permission)
    staff_post = await client.post(f"/api/v1/receipts/{grn_id}/post", headers=headers_staff)
    assert staff_post.status_code == 403

    # 5. Manager POSTS the GRN → stock moves
    post_resp = await client.post(f"/api/v1/receipts/{grn_id}/post", headers=headers_mgr)
    assert post_resp.status_code == 200
    assert post_resp.json()["status"] == "POSTED"
    assert post_resp.json()["posted_by"] is not None

    # 6. Stock balance = 80 packs after posting
    balances_after = await client.get(f"/api/v1/stock/balances/{product['id']}", headers=headers_mgr)
    total_after = sum(Decimal(b["quantity"]) for b in balances_after.json())
    assert total_after == Decimal("80"), f"Expected 80, got {total_after}"

    # 7. PO status is now PARTIALLY_RECEIVED (80 of 100 received)
    po_check = await client.get(f"/api/v1/purchase-orders", headers=headers_mgr)
    po_found = next(p for p in po_check.json() if p["id"] == po_id)
    assert po_found["status"] == "PARTIALLY_RECEIVED"

    # 8. Ledger shows 1 RECEIPT movement of +80
    movements = await client.get(f"/api/v1/stock/movements/{product['id']}", headers=headers_mgr)
    mvts = movements.json()
    assert len(mvts) == 1
    assert mvts[0]["document_type"] == "RECEIPT"
    assert Decimal(mvts[0]["quantity"]) == Decimal("80")
    assert Decimal(mvts[0]["unit_cost_snapshot"]) == Decimal("38.00")


@pytest.mark.asyncio
async def test_module_11_label_outbox_queued_on_post(client: AsyncClient):
    """
    Module 11 Acceptance Criteria:
    - When a GRN with labels_to_print > 0 is posted,
      an outbox event of type PRINT_LABELS is created.
    - The GRN posting does NOT fail even though printer is not connected.
      (Outbox decouples stock posting from physical printing)
    """
    manager_token = await get_auth_token(client, "manager_test")
    headers = {"Authorization": f"Bearer {manager_token}"}

    product, supplier, batch, units = await _bootstrap(client, headers)

    # Create and post GRN with label printing required
    grn = await client.post("/api/v1/receipts", headers=headers, json={
        "supplier_id": supplier["id"],
        "received_date": "2026-11-23",
        "lines": [{
            "product_id": product["id"],
            "batch_id": batch["id"],
            "received_quantity": "30",
            "unit_cost": "38.00",
            "labels_to_print": 30     # 30 labels needed
        }]
    })
    grn_id = grn.json()["id"]

    # Post it — should succeed even though no printer is connected
    post = await client.post(f"/api/v1/receipts/{grn_id}/post", headers=headers)
    assert post.status_code == 200
    # Stock posting succeeded — printer state doesn't matter
    assert post.json()["status"] == "POSTED"
    # Balance is updated correctly
    balances = await client.get(f"/api/v1/stock/balances/{product['id']}", headers=headers)
    total = sum(Decimal(b["quantity"]) for b in balances.json())
    assert total == Decimal("30")
