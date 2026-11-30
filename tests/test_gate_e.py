import pytest
import uuid
from decimal import Decimal
from httpx import AsyncClient
from tests.conftest import get_auth_token

async def _setup_products_for_migration(client, headers):
    suffix = uuid.uuid4().hex[:6]
    c = await client.post("/api/v1/categories", headers=headers,
                          json={"code": f"MIG_CAT_{suffix}", "display_name": f"Migration Cat {suffix}"})
    cat_id = c.json()["id"]

    units = {u["code"]: u["id"] for u in (await client.get("/api/v1/units", headers=headers)).json()}

    p1 = await client.post("/api/v1/products", headers=headers, json={
        "sku": f"MIG-CARD-80G-{suffix}",
        "name": f"Cardamom 80g {suffix}",
        "category_id": cat_id,
        "pack_size": "80.00",
        "net_content_unit_id": units["G"],
        "stock_unit_id": units["PACK"],
    })
    p2 = await client.post("/api/v1/products", headers=headers, json={
        "sku": f"MIG-PEPPER-100G-{suffix}",
        "name": f"Black Pepper 100g {suffix}",
        "category_id": cat_id,
        "pack_size": "100.00",
        "net_content_unit_id": units["G"],
        "stock_unit_id": units["PACK"],
    })
    return p1.json()["product"], p2.json()["product"]

@pytest.mark.asyncio
async def test_module_16_migration_lifecycle_and_acceptance(client: AsyncClient):
    """
    Module 16 Acceptance Criteria:
    - Re-uploading the same file does not duplicate accepted records or opening stock (409 blocked).
    - Unresolved launch SKUs block publication.
    - Verified opening stock publishes once after a dry run and manager approval.
    - Double publishing the same job is strictly blocked.
    """
    manager_token = await get_auth_token(client, "manager_test")
    headers = {"Authorization": f"Bearer {manager_token}"}

    prod1, prod2 = await _setup_products_for_migration(client, headers)

    # 1. Create a legacy staging dataset with 1 mapped row and 1 unmapped row
    payload = {
        "source_file_name": "legacy_winsys_stock_oct2026.csv",
        "rows": [
            {
                "legacy_item_id": "LEG_101",
                "legacy_item_name": "Old Cardamom 80g",
                "legacy_quantity": "500",
                "legacy_unit_cost": "35.00",
                "canonical_product_id": prod1["id"] # Pre-mapped
            },
            {
                "legacy_item_id": "LEG_102",
                "legacy_item_name": "Old Unresolved Pepper 100g",
                "legacy_quantity": "300",
                "legacy_unit_cost": "25.00",
                "canonical_product_id": None # Unmapped!
            }
        ]
    }

    upload_res = await client.post("/api/v1/migration/jobs", headers=headers, json=payload)
    assert upload_res.status_code == 201
    job = upload_res.json()
    job_id = job["id"]
    assert job["total_rows"] == 2
    assert job["valid_rows"] == 1
    assert job["invalid_rows"] == 1

    # 2. Test duplicate file upload block (Acceptance Criteria)
    dup_res = await client.post("/api/v1/migration/jobs", headers=headers, json=payload)
    assert dup_res.status_code == 409
    assert "already been imported" in dup_res.json()["detail"]

    # 3. Dry Run with unresolved item -> MUST block publication
    dry_run_1 = await client.post(f"/api/v1/migration/jobs/{job_id}/dry-run", headers=headers)
    assert dry_run_1.status_code == 200
    dry_data_1 = dry_run_1.json()
    assert dry_data_1["can_publish"] is False
    assert len(dry_data_1["blockers"]) > 0

    # Attempting to publish while blockers exist -> strictly rejected (400)
    pub_blocked = await client.post(f"/api/v1/migration/jobs/{job_id}/publish", headers=headers, json={
        "publication_id": "PUB-OCT-2026-FAIL"
    })
    assert pub_blocked.status_code == 400
    assert "clean dry run without blockers must pass" in pub_blocked.json()["detail"]

    # 4. Resolve the unmapped row by mapping it to prod2
    unmapped_row = next(r for r in job["rows"] if r["validation_status"] != "VALID")
    map_res = await client.post(
        f"/api/v1/migration/jobs/{job_id}/rows/{unmapped_row['id']}/map",
        headers=headers,
        json={
            "canonical_product_id": prod2["id"],
            "validated_quantity": "300",
            "validated_unit_cost": "25.00"
        }
    )
    assert map_res.status_code == 200
    assert map_res.json()["validation_status"] == "VALID"

    # 5. Re-run Dry Run -> All valid, can_publish is now True!
    dry_run_2 = await client.post(f"/api/v1/migration/jobs/{job_id}/dry-run", headers=headers)
    assert dry_run_2.status_code == 200
    dry_data_2 = dry_run_2.json()
    assert dry_data_2["can_publish"] is True
    assert dry_data_2["valid_rows"] == 2
    assert Decimal(dry_data_2["total_opening_quantity"]) == Decimal("800")
    # Valuation: 500*35 + 300*25 = 17500 + 7500 = 25000
    assert Decimal(dry_data_2["total_opening_valuation"]) == Decimal("25000")

    # 6. Publish Opening Stock to the Ledger
    pub_res = await client.post(f"/api/v1/migration/jobs/{job_id}/publish", headers=headers, json={
        "publication_id": "PUB-AYURGREEN-OPENING-2026",
        "reconciliation_notes": "Physical count matched with verified cutover opening inventory"
    })
    assert pub_res.status_code == 200
    pub_job = pub_res.json()
    assert pub_job["status"] == "PUBLISHED"
    assert pub_job["publication_id"] == "PUB-AYURGREEN-OPENING-2026"

    # 7. Verify stock ledger received opening balance movements
    bal1 = await client.get(f"/api/v1/stock/balances/{prod1['id']}", headers=headers)
    assert sum(Decimal(b["quantity"]) for b in bal1.json()) == Decimal("500")

    bal2 = await client.get(f"/api/v1/stock/balances/{prod2['id']}", headers=headers)
    assert sum(Decimal(b["quantity"]) for b in bal2.json()) == Decimal("300")

    # Check ledger history has OPENING_BALANCE movement
    mvts1 = await client.get(f"/api/v1/stock/movements/{prod1['id']}", headers=headers)
    assert len(mvts1.json()) == 1
    assert mvts1.json()[0]["document_type"] == "OPENING_BALANCE"

    # 8. Attempting to publish again MUST be strictly blocked
    double_pub = await client.post(f"/api/v1/migration/jobs/{job_id}/publish", headers=headers, json={
        "publication_id": "PUB-AYURGREEN-OPENING-2026-RETRY"
    })
    assert double_pub.status_code == 400
    assert "already published" in double_pub.json()["detail"]
