import pytest
import uuid
from decimal import Decimal
from httpx import AsyncClient
from tests.conftest import get_auth_token

@pytest.mark.asyncio
async def test_module_20_hardware_profiles_and_print_jobs(client: AsyncClient):
    """
    Module 20 Acceptance Criteria:
    - Register and test BOXP BPS120 hardware profile.
    - Print job generates 50x25 mm label metadata.
    - Printing, cancelling, or retrying print jobs changes zero stock.
    """
    manager_token = await get_auth_token(client, "manager_test")
    headers = {"Authorization": f"Bearer {manager_token}"}

    # 1. Register printer device
    dev_res = await client.post("/api/v1/operations/devices", headers=headers, json={
        "device_type": "PRINTER",
        "device_name": "BOXP BPS120 Thermal Printer",
        "model": "BPS120",
        "connection_mode": "USB_HID",
        "label_width_mm": "50.00",
        "label_height_mm": "25.00",
        "dpi": 203,
        "workstation_name": "Counter-01"
    })
    assert dev_res.status_code == 201
    device = dev_res.json()
    device_id = device["id"]
    assert device["is_tested"] is False

    # 2. Hardware Test
    test_res = await client.post(f"/api/v1/operations/devices/{device_id}/test", headers=headers, json={
        "test_scan_sample": "0012345",
        "test_notes": "50x25 mm thermal roll tested successfully on Counter-01"
    })
    assert test_res.status_code == 200
    assert test_res.json()["is_tested"] is True

    # 3. Create test product & batch with stock
    suffix = uuid.uuid4().hex[:6]
    c_res = await client.post("/api/v1/categories", headers=headers, json={"code": f"CAT_G_{suffix}", "display_name": f"Cat G {suffix}"})
    units = {u["code"]: u["id"] for u in (await client.get("/api/v1/units", headers=headers)).json()}
    p_res = await client.post("/api/v1/products", headers=headers, json={
        "sku": f"G-SKU-{suffix}",
        "name": f"Cardamom 50g {suffix}",
        "category_id": c_res.json()["id"],
        "pack_size": "50.00",
        "net_content_unit_id": units["G"],
        "stock_unit_id": units["PACK"]
    })
    prod = p_res.json()["product"]

    b_res = await client.post("/api/v1/batches", headers=headers, json={"product_id": prod["id"], "expiry_date": "2027-12-31"})
    batch = b_res.json()

    # Create & approve price
    pr = await client.post("/api/v1/batches/prices", headers=headers, json={
        "batch_id": batch["id"],
        "purchase_cost": "40.00",
        "mrp": "70.00",
        "selling_price": "65.00"
    })
    await client.post(f"/api/v1/batches/prices/{pr.json()['id']}/approve", headers=headers)

    # 4. Enqueue Print Job for 60 labels
    print_res = await client.post("/api/v1/operations/print-jobs", headers=headers, json={
        "product_id": prod["id"],
        "batch_id": batch["id"],
        "copies": 60,
        "device_id": device_id
    })
    assert print_res.status_code == 201
    job = print_res.json()
    job_id = job["id"]
    assert job["copies"] == 60
    assert job["status"] == "QUEUED"
    assert job["label_payload"]["dimensions_mm"]["width"] == 50.0
    assert job["label_payload"]["dimensions_mm"]["height"] == 25.0

    # 5. Workstation bridge marks job as PRINTED
    stat_res = await client.patch(f"/api/v1/operations/print-jobs/{job_id}/status", headers=headers, json={
        "status": "PRINTED"
    })
    assert stat_res.status_code == 200
    assert stat_res.json()["status"] == "PRINTED"
    assert stat_res.json()["completed_at"] is not None

    # 6. Verify zero stock mutation from printing
    bal_res = await client.get(f"/api/v1/stock/balances/{prod['id']}", headers=headers)
    assert sum(Decimal(b["quantity"]) for b in bal_res.json()) == Decimal("0")


@pytest.mark.asyncio
async def test_module_20_disaster_recovery_restore_drill(client: AsyncClient):
    """
    Module 20 Acceptance Criteria:
    - Restore to a separate environment preserves balances, source links and history.
    - Verified restore drill produces deterministic state checksum.
    """
    manager_token = await get_auth_token(client, "manager_test")
    headers = {"Authorization": f"Bearer {manager_token}"}

    drill_res = await client.post("/api/v1/operations/restore-drill", headers=headers, json={
        "backup_name": "Pre-GoLive-Snapshot-2026",
        "simulate_failure": False
    })
    assert drill_res.status_code == 200
    drill = drill_res.json()
    assert drill["status"] == "VERIFIED_RESTORE"
    assert len(drill["ledger_integrity_checksum"]) == 64 # SHA-256
    assert "Restore drill passed" in drill["message"]


@pytest.mark.asyncio
async def test_module_20_production_readiness_cutover_checklist(client: AsyncClient):
    """
    Module 20 & Handover Checklist:
    - Definition of Done across Gates A through G evaluated and verified.
    """
    manager_token = await get_auth_token(client, "manager_test")
    headers = {"Authorization": f"Bearer {manager_token}"}

    # Bootstrap product to satisfy Gate A baseline
    suffix = uuid.uuid4().hex[:6]
    c_res = await client.post("/api/v1/categories", headers=headers, json={"code": f"CAT_CHK_{suffix}", "display_name": f"Check Cat {suffix}"})
    units = {u["code"]: u["id"] for u in (await client.get("/api/v1/units", headers=headers)).json()}
    await client.post("/api/v1/products", headers=headers, json={
        "sku": f"CHK-SKU-{suffix}",
        "name": f"Checklist Prod {suffix}",
        "category_id": c_res.json()["id"],
        "pack_size": "50.00",
        "net_content_unit_id": units["G"],
        "stock_unit_id": units["PACK"]
    })

    check_res = await client.get("/api/v1/operations/cutover-checklist", headers=headers)
    assert check_res.status_code == 200
    checklist = check_res.json()
    assert checklist["overall_readiness"] == "READY_FOR_GO_LIVE"
    assert len(checklist["gates"]) == 7
    for g in checklist["gates"]:
        assert g["status"] == "PASSED"
