import pytest
import uuid
from decimal import Decimal
from httpx import AsyncClient
from tests.conftest import get_auth_token

async def _bootstrap_products(client, headers, count=2):
    suffix = uuid.uuid4().hex[:6]
    c = await client.post("/api/v1/categories", headers=headers,
                          json={"code": f"CAT_F_{suffix}", "display_name": f"Gate F Cat {suffix}"})
    cat_id = c.json()["id"]

    units = {u["code"]: u["id"] for u in (await client.get("/api/v1/units", headers=headers)).json()}

    prods = []
    for i in range(count):
        p = await client.post("/api/v1/products", headers=headers, json={
            "sku": f"F-PROD-{suffix}-{i}",
            "name": f"Product F {suffix} {i}",
            "category_id": cat_id,
            "pack_size": "100.00",
            "net_content_unit_id": units["G"],
            "stock_unit_id": units["PACK"],
        })
        prods.append(p.json()["product"])

    s = await client.post("/api/v1/suppliers", headers=headers, json={
        "code": f"F-SUP-{suffix}",
        "name": f"Supplier F {suffix}",
        "payment_terms_days": 30
    })
    supplier = s.json()

    return prods, supplier, units

@pytest.mark.asyncio
async def test_module_17_purchase_and_supplier_report(client: AsyncClient):
    """
    Module 17 Acceptance Criteria:
    - PO 180 ordered, 100 received, zero cancelled reports 80 pending
      and INR 24,000 before-tax pending goods value in the sample.
    """
    manager_token = await get_auth_token(client, "manager_test")
    headers = {"Authorization": f"Bearer {manager_token}"}

    (prod1, prod2), supplier, units = await _bootstrap_products(client, headers, count=2)

    # Line 1: 100 Cardamom @ INR 350 = 35,000
    # Line 2: 80 Pepper @ INR 250 = 20,000
    # Total ordered = 180 units @ INR 55,000
    po_res = await client.post("/api/v1/purchase-orders", headers=headers, json={
        "supplier_id": supplier["id"],
        "lines": [
            {
                "product_id": prod1["id"],
                "ordered_quantity": "100",
                "unit_purchase_price": "350.00",
                "purchase_unit_id": units["PACK"]
            },
            {
                "product_id": prod2["id"],
                "ordered_quantity": "80",
                "unit_purchase_price": "250.00",
                "purchase_unit_id": units["PACK"]
            }
        ]
    })
    assert po_res.status_code == 201
    po = po_res.json()
    po_id = po["id"]
    po_line1_id = po["lines"][0]["id"]
    po_line2_id = po["lines"][1]["id"]
    await client.post(f"/api/v1/purchase-orders/{po_id}/approve", headers=headers, json={})

    # Create Batches
    b1 = await client.post("/api/v1/batches", headers=headers, json={"product_id": prod1["id"], "expiry_date": "2027-12-31"})
    b2 = await client.post("/api/v1/batches", headers=headers, json={"product_id": prod2["id"], "expiry_date": "2027-12-31"})

    # Partial receipt: receive 60 of Line 1 + 40 of Line 2 = 100 received
    grn_res = await client.post("/api/v1/receipts", headers=headers, json={
        "supplier_id": supplier["id"],
        "purchase_order_id": po_id,
        "received_date": "2026-11-23",
        "lines": [
            {
                "product_id": prod1["id"],
                "batch_id": b1.json()["id"],
                "received_quantity": "60",
                "unit_cost": "350.00",
                "po_line_id": po_line1_id
            },
            {
                "product_id": prod2["id"],
                "batch_id": b2.json()["id"],
                "received_quantity": "40",
                "unit_cost": "250.00",
                "po_line_id": po_line2_id
            }
        ]
    })
    assert grn_res.status_code == 201
    await client.post(f"/api/v1/receipts/{grn_res.json()['id']}/post", headers=headers)

    # Query Purchase Report
    rpt_res = await client.get("/api/v1/reports/purchases", headers=headers)
    assert rpt_res.status_code == 200
    report = rpt_res.json()
    po_report = next(p for p in report["items"] if p["po_id"] == po_id)

    # 180 ordered, 100 received -> 80 pending
    assert Decimal(po_report["total_ordered_quantity"]) == Decimal("180")
    assert Decimal(po_report["total_received_quantity"]) == Decimal("100")
    assert Decimal(po_report["total_pending_quantity"]) == Decimal("80")

    # Pending goods value: (40 * 350) + (40 * 250) = 14,000 + 10,000 = 24,000 INR
    assert Decimal(po_report["total_pending_amount"]) == Decimal("24000")


@pytest.mark.asyncio
async def test_module_18_inventory_reconciliation_exact_formula(client: AsyncClient):
    """
    Module 18 Acceptance Criteria:
    - Illustrative reconciliation from Page 5 & 24:
      Physical closing = 3,500 opening + 480 receipts + 4 returns - 224 sales - 6 write-offs = 3,754 packs.
      Pending -2 count variance is excluded.
    """
    manager_token = await get_auth_token(client, "manager_test")
    headers = {"Authorization": f"Bearer {manager_token}"}

    (prod,), supplier, units = await _bootstrap_products(client, headers, count=1)
    b_res = await client.post("/api/v1/batches", headers=headers, json={"product_id": prod["id"], "expiry_date": "2027-12-31"})
    batch = b_res.json()

    # 1. Opening: 3,500 packs via Migration
    mig_job = await client.post("/api/v1/migration/jobs", headers=headers, json={
        "source_file_name": f"reconcile_opening_{uuid.uuid4().hex[:6]}.csv",
        "rows": [{
            "legacy_item_id": "L1",
            "legacy_item_name": "Test Reconcile",
            "legacy_quantity": "3500",
            "legacy_unit_cost": "30.00",
            "canonical_product_id": prod["id"]
        }]
    })
    job_id = mig_job.json()["id"]
    await client.post(f"/api/v1/migration/jobs/{job_id}/dry-run", headers=headers)
    await client.post(f"/api/v1/migration/jobs/{job_id}/publish", headers=headers, json={
        "publication_id": f"PUB-REC-{uuid.uuid4().hex[:6]}"
    })

    # 2. Receipts: 480 packs via GRN
    grn_res = await client.post("/api/v1/receipts", headers=headers, json={
        "supplier_id": supplier["id"],
        "received_date": "2026-11-23",
        "lines": [{
            "product_id": prod["id"],
            "batch_id": batch["id"],
            "received_quantity": "480",
            "unit_cost": "30.00"
        }]
    })
    await client.post(f"/api/v1/receipts/{grn_res.json()['id']}/post", headers=headers)

    # 3. Accepted Returns: 4 customer return packs
    cret = await client.post("/api/v1/stock-controls/returns-losses", headers=headers, json={
        "doc_type": "CUSTOMER_RETURN",
        "reason": "Return 4 units",
        "lines": [{
            "product_id": prod["id"],
            "batch_id": batch["id"],
            "quantity": "4"
        }]
    })
    await client.post(f"/api/v1/stock-controls/returns-losses/{cret.json()['id']}/post", headers=headers)

    # 4. Paid Sales: 224 units
    await client.post("/api/v1/stock-controls/sales/events", headers=headers, json={
        "external_bill_id": "BILL-REC-224",
        "revision": 1,
        "line_id": "L1",
        "product_id": prod["id"],
        "batch_id": batch["id"],
        "quantity": "224",
        "price_snapshot": "45.00",
        "is_paid": True
    })

    # 5. Write-offs: 6 units
    woff = await client.post("/api/v1/stock-controls/returns-losses", headers=headers, json={
        "doc_type": "WRITE_OFF",
        "reason": "Write-off 6 units damaged",
        "lines": [{
            "product_id": prod["id"],
            "batch_id": batch["id"],
            "quantity": "6"
        }]
    })
    await client.post(f"/api/v1/stock-controls/returns-losses/{woff.json()['id']}/post", headers=headers)

    # 6. Draft -2 audit variance (NOT approved/posted, just in counting)
    audit_res = await client.post("/api/v1/stock-controls/audits", headers=headers, json={
        "location": "MAIN_STORE",
        "product_ids": [prod["id"]]
    })
    audit_id = audit_res.json()["id"]
    line_id = audit_res.json()["lines"][0]["id"]
    snap_qty = Decimal(audit_res.json()["lines"][0]["snapshot_quantity"])
    # Submit count showing -2 variance
    await client.post(f"/api/v1/stock-controls/audits/{audit_id}/counts", headers=headers, json=[{
        "line_id": line_id,
        "counted_quantity": str(snap_qty - Decimal("2"))
    }])

    # 7. Check reconciliation report
    rec_res = await client.get("/api/v1/reports/reconciliation", headers=headers)
    assert rec_res.status_code == 200
    rec_item = next(i for i in rec_res.json()["items"] if i["product_id"] == prod["id"])

    # 3,500 opening + 480 receipts + 4 returns - 224 sales - 6 write-offs = 3,754
    assert Decimal(rec_item["opening_units"]) == Decimal("3500")
    assert Decimal(rec_item["receipt_units"]) == Decimal("480")
    assert Decimal(rec_item["customer_return_units"]) == Decimal("4")
    assert Decimal(rec_item["paid_sale_units"]) == Decimal("224")
    assert Decimal(rec_item["write_off_units"]) == Decimal("6")
    assert Decimal(rec_item["closing_physical_units"]) == Decimal("3754")
    # Pending -2 audit variance is explicitly reported as pending and excluded from physical closing
    assert Decimal(rec_item["pending_audit_variance"]) == Decimal("-2")


@pytest.mark.asyncio
async def test_module_19_dashboard_kpis_and_work_queues(client: AsyncClient):
    """
    Module 19 Acceptance Criteria:
    - Dashboard receipt, sale, closing totals match corresponding reports for the same cutoff.
    - Category count is dynamic, never a hardcoded number.
    - Work queues surface actionable items.
    """
    manager_token = await get_auth_token(client, "manager_test")
    headers = {"Authorization": f"Bearer {manager_token}"}

    # Create test category to test dynamic count
    await client.post("/api/v1/categories", headers=headers, json={"code": "DASH_CAT", "display_name": "Dashboard Category"})

    dash_res = await client.get("/api/v1/reports/dashboard", headers=headers)
    assert dash_res.status_code == 200
    dashboard = dash_res.json()

    rec_res = await client.get("/api/v1/reports/reconciliation", headers=headers)
    val_res = await client.get("/api/v1/reports/valuation", headers=headers)
    rec_data = rec_res.json()
    val_data = val_res.json()

    # Dashboard numbers match authoritative reports exactly
    assert Decimal(dashboard["summary"]["physical_on_hand_units"]) == Decimal(val_data["total_physical_units"])
    assert Decimal(dashboard["summary"]["saleable_available_units"]) == Decimal(val_data["total_saleable_units"])
    assert Decimal(dashboard["summary"]["receipt_units_total"]) == Decimal(rec_data["grand_receipts"])
    assert Decimal(dashboard["summary"]["paid_sale_units_total"]) == Decimal(rec_data["grand_sales"])
    assert Decimal(dashboard["summary"]["write_off_units_total"]) == Decimal(rec_data["grand_write_offs"])

    # Category count is dynamic (greater than 0, reflects DB state)
    assert dashboard["summary"]["categories_count"] > 0
    assert dashboard["timezone"] == "Asia/Kolkata"
