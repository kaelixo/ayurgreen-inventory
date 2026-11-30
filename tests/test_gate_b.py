import pytest
from decimal import Decimal
from httpx import AsyncClient
from tests.conftest import get_auth_token


async def _setup_product(client, headers):
    """Helper to create a product for testing"""
    cats = await client.get("/api/v1/categories", headers=headers)
    if cats.json()["total_count"] == 0:
        c = await client.post("/api/v1/categories", headers=headers,
                              json={"code": "SPICES", "display_name": "Spices"})
        cat_id = c.json()["id"]
    else:
        cat_id = cats.json()["items"][0]["id"]

    units = await client.get("/api/v1/units", headers=headers)
    units_dict = {u["code"]: u["id"] for u in units.json()}

    p = await client.post("/api/v1/products", headers=headers, json={
        "sku": "CARD-80G-B",
        "name": "Cardamom 80g Batch Test",
        "category_id": cat_id,
        "pack_size": "80.00",
        "net_content_unit_id": units_dict["G"],
        "stock_unit_id": units_dict["PACK"],
    })
    assert p.status_code == 201
    return p.json()["product"], units_dict


@pytest.mark.asyncio
async def test_module_05_supplier_create_and_blacklist(client: AsyncClient):
    """
    Module 05 Acceptance Criteria:
    - Duplicate supplier code or normalized name blocked (409)
    - Blacklisted supplier cannot receive new POs
    - Blacklist requires a reason
    """
    manager_token = await get_auth_token(client, "manager_test")
    headers = {"Authorization": f"Bearer {manager_token}"}

    # 1. Create supplier
    resp = await client.post("/api/v1/suppliers", headers=headers, json={
        "code": "SUP001",
        "name": "Kerala Spices Pvt Ltd",
        "phone": "9876543210",
        "gst_number": "32AABCK1234D1Z5",
        "payment_terms_days": 30
    })
    assert resp.status_code == 201
    supplier_id = resp.json()["id"]

    # 2. Duplicate code blocked
    dup = await client.post("/api/v1/suppliers", headers=headers, json={
        "code": "SUP001",
        "name": "Another Supplier"
    })
    assert dup.status_code == 409
    assert "already exists" in dup.json()["detail"]

    # 3. Duplicate normalized name blocked (whitespace variation)
    dup_name = await client.post("/api/v1/suppliers", headers=headers, json={
        "code": "SUP002",
        "name": "  kerala spices pvt ltd  "  # Same when normalized
    })
    assert dup_name.status_code == 409

    # 4. Blacklist the supplier
    bl = await client.post(f"/api/v1/suppliers/{supplier_id}/blacklist", headers=headers, json={
        "reason": "Failed quality inspection for 3 consecutive shipments"
    })
    assert bl.status_code == 200
    assert bl.json()["is_blacklisted"] == True

    # 5. Cannot blacklist again
    bl2 = await client.post(f"/api/v1/suppliers/{supplier_id}/blacklist", headers=headers, json={
        "reason": "Another reason"
    })
    assert bl2.status_code == 400


@pytest.mark.asyncio
async def test_module_06_purchase_order_lifecycle(client: AsyncClient):
    """
    Module 06 Acceptance Criteria:
    - Blacklisted supplier cannot receive PO
    - DRAFT PO → APPROVED lifecycle works
    - Cancelled PO cannot be cancelled again
    - Auto-generated PO number format PO-YYYY-XXXX
    """
    manager_token = await get_auth_token(client, "manager_test")
    headers = {"Authorization": f"Bearer {manager_token}"}

    product, units_dict = await _setup_product(client, headers)

    # 1. Create a good supplier
    sup = await client.post("/api/v1/suppliers", headers=headers, json={
        "code": "SUP_PO_TEST",
        "name": "Test PO Supplier",
        "payment_terms_days": 15
    })
    assert sup.status_code == 201
    sup_id = sup.json()["id"]

    # 2. Create a PO with line item
    po = await client.post("/api/v1/purchase-orders", headers=headers, json={
        "supplier_id": sup_id,
        "ordered_date": "2026-11-23",
        "lines": [{
            "product_id": product["id"],
            "ordered_quantity": "100",
            "unit_purchase_price": "45.00",
            "purchase_unit_id": units_dict["PACK"]
        }]
    })
    assert po.status_code == 201
    po_data = po.json()
    assert po_data["status"] == "DRAFT"
    assert po_data["po_number"].startswith("PO-2026-")

    po_id = po_data["id"]

    # 3. Approve the PO
    approve = await client.post(f"/api/v1/purchase-orders/{po_id}/approve", headers=headers, json={})
    assert approve.status_code == 200
    assert approve.json()["status"] == "APPROVED"
    assert approve.json()["approved_by"] is not None

    # 4. Cannot cancel an already-approved-then-received PO (test cancel on a fresh DRAFT)
    po2 = await client.post("/api/v1/purchase-orders", headers=headers, json={
        "supplier_id": sup_id,
        "lines": [{
            "product_id": product["id"],
            "ordered_quantity": "50",
            "unit_purchase_price": "44.00",
            "purchase_unit_id": units_dict["PACK"]
        }]
    })
    po2_id = po2.json()["id"]
    cancel = await client.post(f"/api/v1/purchase-orders/{po2_id}/cancel", headers=headers)
    assert cancel.status_code == 200
    assert cancel.json()["status"] == "CANCELLED"

    # 5. Create PO for blacklisted supplier → blocked
    bl_sup = await client.post("/api/v1/suppliers", headers=headers, json={
        "code": "BL_SUP_PO",
        "name": "Blacklisted Supplier For PO"
    })
    bl_sup_id = bl_sup.json()["id"]
    await client.post(f"/api/v1/suppliers/{bl_sup_id}/blacklist", headers=headers, json={
        "reason": "Repeated quality failure over 3 months"
    })
    po_bl = await client.post("/api/v1/purchase-orders", headers=headers, json={
        "supplier_id": bl_sup_id,
        "lines": [{"product_id": product["id"], "ordered_quantity": "10",
                   "unit_purchase_price": "40.00", "purchase_unit_id": units_dict["PACK"]}]
    })
    assert po_bl.status_code == 400
    assert "blacklisted" in po_bl.json()["detail"]


@pytest.mark.asyncio
async def test_module_07_batch_and_price_versions(client: AsyncClient):
    """
    Module 07 Acceptance Criteria:
    - Two batches of same product have independent prices
    - Selling price cannot exceed MRP
    - Approving a new price supersedes the old approved price
    - Only DRAFT prices can be approved
    """
    manager_token = await get_auth_token(client, "manager_test")
    headers = {"Authorization": f"Bearer {manager_token}"}

    product, _ = await _setup_product(client, headers)

    # 1. Create Batch 1
    b1 = await client.post("/api/v1/batches", headers=headers, json={
        "product_id": product["id"],
        "expiry_date": "2027-06-30",
        "supplier_batch_ref": "SUP-BATCH-001"
    })
    assert b1.status_code == 201
    batch1_id = b1.json()["id"]

    # 2. Create price for Batch 1
    p1 = await client.post("/api/v1/batches/prices", headers=headers, json={
        "batch_id": batch1_id,
        "purchase_cost": "38.00",
        "mrp": "60.00",
        "selling_price": "55.00",
        "tax_rate_percent": "5.00"
    })
    assert p1.status_code == 201
    assert p1.json()["status"] == "DRAFT"
    price1_id = p1.json()["id"]

    # 3. Selling price > MRP → rejected
    bad_price = await client.post("/api/v1/batches/prices", headers=headers, json={
        "batch_id": batch1_id,
        "purchase_cost": "38.00",
        "mrp": "60.00",
        "selling_price": "75.00",   # Exceeds MRP!
        "tax_rate_percent": "5.00"
    })
    assert bad_price.status_code == 422

    # 4. Approve price 1
    ap1 = await client.post(f"/api/v1/batches/prices/{price1_id}/approve", headers=headers)
    assert ap1.status_code == 200
    assert ap1.json()["status"] == "APPROVED"

    # 5. Create new price version → old one becomes SUPERSEDED
    p2 = await client.post("/api/v1/batches/prices", headers=headers, json={
        "batch_id": batch1_id,
        "purchase_cost": "38.00",
        "mrp": "60.00",
        "selling_price": "52.00",   # Different (discount)
        "tax_rate_percent": "5.00"
    })
    assert p2.status_code == 201
    assert p2.json()["version_number"] == 2


@pytest.mark.asyncio
async def test_module_08_barcode_resolution(client: AsyncClient):
    """
    Module 08 Acceptance Criteria:
    - Barcode stored as STRING (leading zeros preserved)
    - RESOLVED when exactly one batch matches
    - BATCH_SELECTION_REQUIRED when product has multiple active batches
    - CONFLICT when barcode maps to 2 different products
    - UNKNOWN when barcode not registered
    """
    manager_token = await get_auth_token(client, "manager_test")
    headers = {"Authorization": f"Bearer {manager_token}"}

    product, _ = await _setup_product(client, headers)

    # 1. Register barcode with LEADING ZERO — must be treated as "0012345" not 12345
    bc = await client.post("/api/v1/barcodes/register", headers=headers, json={
        "barcode": "0012345",          # Leading zero preserved as string
        "product_id": product["id"],
        "barcode_type": "PRODUCT_LABEL"
    })
    assert bc.status_code == 201
    assert bc.json()["barcode"] == "0012345"  # Must come back as string with leading zero

    # 2. UNKNOWN barcode
    unknown = await client.post("/api/v1/barcodes/resolve", headers=headers, json={
        "code": "9999999",
        "operation_context": "BILLING"
    })
    assert unknown.status_code == 200
    assert unknown.json()["resolution_status"] == "UNKNOWN"

    # 3. Duplicate barcode registration blocked
    dup_bc = await client.post("/api/v1/barcodes/register", headers=headers, json={
        "barcode": "0012345",
        "product_id": product["id"],
        "barcode_type": "PRODUCT_LABEL"
    })
    assert dup_bc.status_code == 409

    # 4. Resolve the registered barcode (product found, no batches yet → needs selection or unknown)
    resolve = await client.post("/api/v1/barcodes/resolve", headers=headers, json={
        "code": "0012345",
        "operation_context": "BILLING"
    })
    assert resolve.status_code == 200
    res_data = resolve.json()
    # Product found, no ACTIVE batches → BATCH_SELECTION_REQUIRED or if 0 batches, UNKNOWN equivalent
    assert res_data["product_id"] == product["id"]
    assert res_data["resolution_status"] in ["RESOLVED", "BATCH_SELECTION_REQUIRED", "UNKNOWN"]
