import pytest
from decimal import Decimal
from httpx import AsyncClient
from tests.conftest import get_auth_token

@pytest.mark.asyncio
async def test_module_01_access_roles_and_permissions(client: AsyncClient):
    """
    Module 01 Acceptance Criteria:
    - A Billing Reader cannot create or edit products or prices.
    - Staff has creation permissions within scope.
    - Manager has full approval permissions.
    """
    reader_token = await get_auth_token(client, "reader_test")
    manager_token = await get_auth_token(client, "manager_test")
    staff_token = await get_auth_token(client, "staff_test")

    # 1. Billing Reader attempts to create a category -> Forbidden (403)
    resp = await client.post(
        "/api/v1/categories",
        headers={"Authorization": f"Bearer {reader_token}"},
        json={"code": "HERBS", "display_name": "Herbs"}
    )
    assert resp.status_code == 403, f"Expected 403 Forbidden for Billing Reader, got {resp.status_code}"

    # 2. Manager creates category -> Success (201)
    resp_mgr = await client.post(
        "/api/v1/categories",
        headers={"Authorization": f"Bearer {manager_token}"},
        json={"code": "HERBS", "display_name": "Herbal Extracts"}
    )
    assert resp_mgr.status_code == 201
    cat_id = resp_mgr.json()["id"]

    # 3. Billing Reader can view category -> Success (200)
    resp_view = await client.get(
        "/api/v1/categories",
        headers={"Authorization": f"Bearer {reader_token}"}
    )
    assert resp_view.status_code == 200

@pytest.mark.asyncio
async def test_module_02_category_flexibility_and_duplicate_block(client: AsyncClient):
    """
    Module 02 Acceptance Criteria:
    - Creating a fifth category updates displayed total from four to five without code change.
    - Spices and whitespace/case variations cannot create two active identities.
    """
    manager_token = await get_auth_token(client, "manager_test")
    headers = {"Authorization": f"Bearer {manager_token}"}

    # Create 4 initial categories (like Figma sample)
    initial_cats = [
        ("CAT_WHOLE", "Whole Spices"),
        ("CAT_POWDER", "Powdered Spices"),
        ("CAT_OILS", "Essential Oils"),
        ("CAT_TEAS", "Herbal Teas"),
    ]
    for code, name in initial_cats:
        r = await client.post("/api/v1/categories", headers=headers, json={"code": code, "display_name": name})
        assert r.status_code == 201

    # Verify total is 4
    list_res = await client.get("/api/v1/categories", headers=headers)
    assert list_res.status_code == 200
    assert list_res.json()["total_count"] == 4

    # Create 5th category -> Updates displayed total from 4 to 5 dynamically
    r5 = await client.post(
        "/api/v1/categories",
        headers=headers,
        json={"code": "CAT_AYUR", "display_name": "Ayurvedic Formulations"}
    )
    assert r5.status_code == 201

    list_res5 = await client.get("/api/v1/categories", headers=headers)
    assert list_res5.json()["total_count"] == 5

    # Duplicate check: Try creating "spices" then "  Spices  "
    r_spices = await client.post(
        "/api/v1/categories",
        headers=headers,
        json={"code": "SPICES_RAW", "display_name": "Spices"}
    )
    assert r_spices.status_code == 201

    # Attempt to create duplicate with whitespace and different casing
    r_dup = await client.post(
        "/api/v1/categories",
        headers=headers,
        json={"code": "SPICES_DUP", "display_name": "  sPiCeS   "}
    )
    assert r_dup.status_code == 409
    assert "already exists" in r_dup.json()["detail"]

@pytest.mark.asyncio
async def test_module_03_units_pack_conversions(client: AsyncClient):
    """
    Module 03 Acceptance Criteria:
    - 3 cartons with 24 packs each produce exactly 72 stock packs.
    - Fractional pack quantities are rejected.
    - Decimal precision for weight is preserved.
    """
    manager_token = await get_auth_token(client, "manager_test")
    headers = {"Authorization": f"Bearer {manager_token}"}

    # 1. Test calculation: 3 cartons * 24 packs/carton = 72 packs
    calc_resp = await client.post(
        "/api/v1/units/calculate-conversion",
        headers=headers,
        json={
            "entered_quantity": "3.00",
            "conversion_factor": "24.00",
            "stock_unit_precision": 0
        }
    )
    assert calc_resp.status_code == 200
    assert Decimal(calc_resp.json()["resulting_base_stock_quantity"]) == Decimal("72")

    # 2. Test fractional pack rejection (e.g. 2.5 cartons with 25 packs/carton = 62.5 packs -> rejected)
    calc_fail = await client.post(
        "/api/v1/units/calculate-conversion",
        headers=headers,
        json={
            "entered_quantity": "2.5",
            "conversion_factor": "25",
            "stock_unit_precision": 0
        }
    )
    assert calc_fail.status_code == 422
    assert "fractional base stock packs" in calc_fail.json()["detail"]

@pytest.mark.asyncio
async def test_module_04_product_master_and_duplicate_control(client: AsyncClient):
    """
    Module 04 Acceptance Criteria:
    - Concurrent / repeated requests cannot create the same SKU.
    - Cardamom 80 g and Cardamom 100 g are separate SKUs.
    - Duplicate review warnings are raised for similar items.
    """
    manager_token = await get_auth_token(client, "manager_test")
    headers = {"Authorization": f"Bearer {manager_token}"}

    # 1. Get units and category
    cats_resp = await client.get("/api/v1/categories", headers=headers)
    if cats_resp.json()["total_count"] == 0:
        c_res = await client.post(
            "/api/v1/categories",
            headers=headers,
            json={"code": "CAT_SPICES", "display_name": "Premium Spices"}
        )
        cat_id = c_res.json()["id"]
    else:
        cat_id = cats_resp.json()["items"][0]["id"]

    units_resp = await client.get("/api/v1/units", headers=headers)
    units_dict = {u["code"]: u["id"] for u in units_resp.json()}
    pack_unit_id = units_dict["PACK"]
    g_unit_id = units_dict["G"]

    # 2. Create "Cardamom 80 g"
    p1_resp = await client.post(
        "/api/v1/products",
        headers=headers,
        json={
            "sku": "CARD-80G",
            "name": "Green Cardamom 80g",
            "brand": "Ayurgreen",
            "category_id": cat_id,
            "pack_size": "80.00",
            "net_content_unit_id": g_unit_id,
            "stock_unit_id": pack_unit_id,
            "tax_code": "GST_5"
        }
    )
    assert p1_resp.status_code == 201
    assert p1_resp.json()["product"]["sku"] == "CARD-80G"
    assert len(p1_resp.json()["potential_duplicates"]) == 0

    # 3. Create "Cardamom 100 g" (separate SKU, different pack size, warns but succeeds)
    p2_resp = await client.post(
        "/api/v1/products",
        headers=headers,
        json={
            "sku": "CARD-100G",
            "name": "Green Cardamom 100g",
            "brand": "Ayurgreen",
            "category_id": cat_id,
            "pack_size": "100.00",
            "net_content_unit_id": g_unit_id,
            "stock_unit_id": pack_unit_id,
            "tax_code": "GST_5"
        }
    )
    assert p2_resp.status_code == 201
    assert p2_resp.json()["product"]["sku"] == "CARD-100G"
    # Should flag similar existing product "Green Cardamom 80g"
    assert len(p2_resp.json()["potential_duplicates"]) >= 1
    dup_cand = p2_resp.json()["potential_duplicates"][0]
    assert dup_cand["sku"] == "CARD-80G"
    assert "Different pack size" in dup_cand["reason"]

    # 4. Attempt to create exact duplicate SKU -> strictly blocked (409)
    p_dup_sku = await client.post(
        "/api/v1/products",
        headers=headers,
        json={
            "sku": "CARD-80G", # Duplicate!
            "name": "Cardamom 80g Special",
            "category_id": cat_id,
            "pack_size": "80.00",
            "net_content_unit_id": g_unit_id,
            "stock_unit_id": pack_unit_id
        }
    )
    assert p_dup_sku.status_code == 409
    assert "already exists" in p_dup_sku.json()["detail"]

    # 5. Legacy Mapping: Cannot approve without canonical SKU
    leg_resp = await client.post(
        "/api/v1/products/legacy-mappings",
        headers=headers,
        json={
            "source_system": "Winsys",
            "legacy_item_id": "LEG_9981",
            "legacy_name": "Old Cardamom 80 GM"
        }
    )
    assert leg_resp.status_code == 201
    mapping_id = leg_resp.json()["id"]

    # Try approving without canonical_product_id -> 400
    rev_fail = await client.patch(
        f"/api/v1/products/legacy-mappings/{mapping_id}/review",
        headers=headers,
        json={"status": "APPROVED"}
    )
    assert rev_fail.status_code == 400

    # Approve with canonical product assigned
    rev_ok = await client.patch(
        f"/api/v1/products/legacy-mappings/{mapping_id}/review",
        headers=headers,
        json={
            "status": "APPROVED",
            "canonical_product_id": p1_resp.json()["product"]["id"],
            "evidence": "Matched product name and 80g pack"
        }
    )
    assert rev_ok.status_code == 200
    assert rev_ok.json()["status"] == "APPROVED"
