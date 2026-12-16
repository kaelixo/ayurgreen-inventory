import pytest
import uuid
from decimal import Decimal
from datetime import date, timedelta
from httpx import AsyncClient
from tests.conftest import get_auth_token

async def _setup_stock(client, headers, initial_qty="100", unit_cost="35.00", expiry_date="2027-12-31"):
    """Helper to bootstrap category, product, supplier, batch, and post GRN for testing"""
    suffix = uuid.uuid4().hex[:6]
    c = await client.post("/api/v1/categories", headers=headers,
                          json={"code": f"SPICE_D_{suffix}", "display_name": f"Spices Gate D {suffix}"})
    cat_id = c.json()["id"]

    units = {u["code"]: u["id"] for u in (await client.get("/api/v1/units", headers=headers)).json()}

    p = await client.post("/api/v1/products", headers=headers, json={
        "sku": f"PROD-D-{suffix}",
        "name": f"Pepper Premium Gate D {suffix}",
        "category_id": cat_id,
        "pack_size": "100.00",
        "net_content_unit_id": units["G"],
        "stock_unit_id": units["PACK"],
    })
    product = p.json()["product"]

    s = await client.post("/api/v1/suppliers", headers=headers, json={
        "code": f"SUP_D_{suffix}",
        "name": f"Gate D Supplier {suffix}"
    })
    supplier = s.json()

    b = await client.post("/api/v1/batches", headers=headers, json={
        "product_id": product["id"],
        "expiry_date": expiry_date,
        "allow_past_expiry": True
    })
    batch = b.json()

    # Add and approve price
    pr = await client.post("/api/v1/batches/prices", headers=headers, json={
        "batch_id": batch["id"],
        "purchase_cost": unit_cost,
        "mrp": "60.00",
        "selling_price": "55.00"
    })
    price_id = pr.json()["id"]
    await client.post(f"/api/v1/batches/prices/{price_id}/approve", headers=headers)

    # Post GRN to establish opening stock
    grn = await client.post("/api/v1/receipts", headers=headers, json={
        "supplier_id": supplier["id"],
        "received_date": "2026-11-23",
        "lines": [{
            "product_id": product["id"],
            "batch_id": batch["id"],
            "received_quantity": initial_qty,
            "unit_cost": unit_cost,
            "labels_to_print": int(Decimal(initial_qty))
        }]
    })
    grn_id = grn.json()["id"]
    await client.post(f"/api/v1/receipts/{grn_id}/post", headers=headers)

    return product, supplier, batch


@pytest.mark.asyncio
async def test_module_12_stock_out_sales_paid_deduction(client: AsyncClient):
    """
    Module 12 Acceptance Criteria:
    - Unpaid bill deducts zero; paid bill deducts once; delivery order produces no second deduction.
    - Idempotency guarantees repeated callbacks do not double deduct.
    """
    manager_token = await get_auth_token(client, "manager_test")
    headers = {"Authorization": f"Bearer {manager_token}"}

    product, _, batch = await _setup_stock(client, headers, initial_qty="100")

    # 1. Unpaid sale event -> no deduction
    unpaid_res = await client.post("/api/v1/stock-controls/sales/events", headers=headers, json={
        "external_bill_id": "BILL-1001",
        "revision": 1,
        "line_id": "L1",
        "product_id": product["id"],
        "batch_id": batch["id"],
        "quantity": "10",
        "price_snapshot": "55.00",
        "is_paid": False
    })
    assert unpaid_res.status_code == 201
    assert unpaid_res.json()["status"] == "PENDING"

    # Verify stock remains 100
    bal_res = await client.get(f"/api/v1/stock/balances/{product['id']}", headers=headers)
    assert sum(Decimal(b["quantity"]) for b in bal_res.json()) == Decimal("100")

    # 2. Confirm paid status -> deducts 10 packs once
    paid_res = await client.post("/api/v1/stock-controls/sales/events", headers=headers, json={
        "external_bill_id": "BILL-1001",
        "revision": 1,
        "line_id": "L1",
        "product_id": product["id"],
        "batch_id": batch["id"],
        "quantity": "10",
        "price_snapshot": "55.00",
        "is_paid": True
    })
    assert paid_res.status_code == 201
    assert paid_res.json()["status"] == "POSTED"

    # Balance is now 90
    bal_after = await client.get(f"/api/v1/stock/balances/{product['id']}", headers=headers)
    assert sum(Decimal(b["quantity"]) for b in bal_after.json()) == Decimal("90")

    # 3. Repeated callback / delivery creation with same bill+line -> idempotent, no second deduction
    repeat_res = await client.post("/api/v1/stock-controls/sales/events", headers=headers, json={
        "external_bill_id": "BILL-1001",
        "revision": 1,
        "line_id": "L1",
        "product_id": product["id"],
        "batch_id": batch["id"],
        "quantity": "10",
        "price_snapshot": "55.00",
        "is_paid": True
    })
    assert repeat_res.status_code == 201
    # Balance remains 90!
    bal_repeat = await client.get(f"/api/v1/stock/balances/{product['id']}", headers=headers)
    assert sum(Decimal(b["quantity"]) for b in bal_repeat.json()) == Decimal("90")


@pytest.mark.asyncio
async def test_module_13_returns_writeoffs_and_condition_transfers(client: AsyncClient):
    """
    Module 13 Acceptance Criteria:
    - 4 accepted customer-return packs add 4.
    - 6 approved written-off packs subtract 6.
    - Condition transfer moves packs between buckets without changing total on-hand.
    """
    manager_token = await get_auth_token(client, "manager_test")
    headers = {"Authorization": f"Bearer {manager_token}"}

    # Start with 50 packs
    product, _, batch = await _setup_stock(client, headers, initial_qty="50")

    # 1. Customer Return: accept 4 packs (+4)
    cret = await client.post("/api/v1/stock-controls/returns-losses", headers=headers, json={
        "doc_type": "CUSTOMER_RETURN",
        "source_reference": "BILL-999",
        "reason": "Customer overbought, seal intact",
        "lines": [{
            "product_id": product["id"],
            "batch_id": batch["id"],
            "quantity": "4",
            "from_condition": "AVAILABLE"
        }]
    })
    cret_id = cret.json()["id"]
    await client.post(f"/api/v1/stock-controls/returns-losses/{cret_id}/post", headers=headers)

    # 50 + 4 = 54
    bal_cret = await client.get(f"/api/v1/stock/balances/{product['id']}", headers=headers)
    assert sum(Decimal(b["quantity"]) for b in bal_cret.json()) == Decimal("54")

    # 2. Write-off: 6 packs damaged (-6)
    woff = await client.post("/api/v1/stock-controls/returns-losses", headers=headers, json={
        "doc_type": "WRITE_OFF",
        "reason": "Water damage in carton",
        "lines": [{
            "product_id": product["id"],
            "batch_id": batch["id"],
            "quantity": "6",
            "from_condition": "AVAILABLE"
        }]
    })
    woff_id = woff.json()["id"]
    await client.post(f"/api/v1/stock-controls/returns-losses/{woff_id}/post", headers=headers)

    # 54 - 6 = 48
    bal_woff = await client.get(f"/api/v1/stock/balances/{product['id']}", headers=headers)
    assert sum(Decimal(b["quantity"]) for b in bal_woff.json()) == Decimal("48")

    # 3. Condition Transfer: move 10 packs from AVAILABLE to QUARANTINED (net change 0)
    cond = await client.post("/api/v1/stock-controls/returns-losses", headers=headers, json={
        "doc_type": "CONDITION_TRANSFER",
        "reason": "Suspected label defect, quarantine for check",
        "lines": [{
            "product_id": product["id"],
            "batch_id": batch["id"],
            "quantity": "10",
            "from_condition": "AVAILABLE",
            "to_condition": "QUARANTINED"
        }]
    })
    cond_id = cond.json()["id"]
    await client.post(f"/api/v1/stock-controls/returns-losses/{cond_id}/post", headers=headers)

    # Total physical on-hand is still 48 (38 AVAILABLE + 10 QUARANTINED)
    bal_cond = await client.get(f"/api/v1/stock/balances/{product['id']}", headers=headers)
    balances = bal_cond.json()
    assert sum(Decimal(b["quantity"]) for b in balances) == Decimal("48")
    avail = next(b for b in balances if b["condition"] == "AVAILABLE")
    quar = next(b for b in balances if b["condition"] == "QUARANTINED")
    assert Decimal(avail["quantity"]) == Decimal("38")
    assert Decimal(quar["quantity"]) == Decimal("10")


@pytest.mark.asyncio
async def test_module_14_physical_stock_audit_adjustment(client: AsyncClient):
    """
    Module 14 Acceptance Criteria:
    - System 124 and physical 122 show -2 pending.
    - Posting approved adjustment changes balance once to 122 without wiping history.
    """
    manager_token = await get_auth_token(client, "manager_test")
    headers = {"Authorization": f"Bearer {manager_token}"}

    # Start with 124 packs
    product, _, batch = await _setup_stock(client, headers, initial_qty="124")

    # 1. Create audit session (snapshots 124 packs)
    audit_res = await client.post("/api/v1/stock-controls/audits", headers=headers, json={
        "location": "MAIN_STORE",
        "product_ids": [product["id"]]
    })
    assert audit_res.status_code == 201
    audit_data = audit_res.json()
    audit_id = audit_data["id"]
    line_id = audit_data["lines"][0]["id"]
    assert Decimal(audit_data["lines"][0]["snapshot_quantity"]) == Decimal("124")

    # 2. Submit blind physical count: 122 packs counted
    counts_res = await client.post(f"/api/v1/stock-controls/audits/{audit_id}/counts", headers=headers, json=[{
        "line_id": line_id,
        "counted_quantity": "122",
        "notes": "2 packs missing on shelf"
    }])
    assert counts_res.status_code == 200
    line_updated = counts_res.json()["lines"][0]
    # Variance is -2 pending
    assert Decimal(line_updated["variance"]) == Decimal("-2")

    # Verify ledger balance is UNCHANGED until posted (still 124)
    bal_before = await client.get(f"/api/v1/stock/balances/{product['id']}", headers=headers)
    assert sum(Decimal(b["quantity"]) for b in bal_before.json()) == Decimal("124")

    # 3. Post approved audit adjustment
    post_res = await client.post(f"/api/v1/stock-controls/audits/{audit_id}/post", headers=headers)
    assert post_res.status_code == 200
    assert post_res.json()["status"] == "POSTED"

    # Ledger balance is now exactly 122
    bal_after = await client.get(f"/api/v1/stock/balances/{product['id']}", headers=headers)
    assert sum(Decimal(b["quantity"]) for b in bal_after.json()) == Decimal("122")


@pytest.mark.asyncio
async def test_module_15_batch_availability_and_expiry_block(client: AsyncClient):
    """
    Module 15 Acceptance Criteria:
    - Expired batch stays in physical on-hand reports but cannot be sold (saleable_available = 0).
    - Unexpired batch remains selectable and saleable.
    """
    manager_token = await get_auth_token(client, "manager_test")
    headers = {"Authorization": f"Bearer {manager_token}"}

    # 1. Product with unexpired batch (2027)
    prod_valid, _, batch_valid = await _setup_stock(client, headers, initial_qty="50", expiry_date="2027-12-31")
    avail_valid = await client.get(f"/api/v1/stock-controls/availability/{prod_valid['id']}", headers=headers)
    assert avail_valid.status_code == 200
    v_data = avail_valid.json()
    assert Decimal(v_data["total_physical_on_hand"]) == Decimal("50")
    assert Decimal(v_data["total_saleable_available"]) == Decimal("50")

    # 2. Product with expired batch (yesterday)
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    prod_exp, _, batch_exp = await _setup_stock(client, headers, initial_qty="30", expiry_date=yesterday)
    avail_exp = await client.get(f"/api/v1/stock-controls/availability/{prod_exp['id']}", headers=headers)
    assert avail_exp.status_code == 200
    e_data = avail_exp.json()
    # Physical on-hand retains the 30 packs
    assert Decimal(e_data["total_physical_on_hand"]) == Decimal("30")
    # Saleable available is strictly 0 (blocked from sale)
    assert Decimal(e_data["total_saleable_available"]) == Decimal("0")
    assert Decimal(e_data["total_expired"]) == Decimal("30")


@pytest.mark.asyncio
async def test_cash_bill_shared_between_billing_and_cashier(client, db_session):
    from app.schemas.auth import UserCreate
    from app.services.auth_service import create_user

    for username, role in (("billing_test", "BILLING_STAFF"), ("cash_test", "CASHIER")):
        await create_user(db_session, UserCreate(
            username=username, password="Password123!", full_name=username, role_names=[role]
        ))

    async def auth(username):
        return {"Authorization": f"Bearer {await get_auth_token(client, username)}"}

    manager = await auth("manager_test")
    billing = await auth("billing_test")
    cash = await auth("cash_test")
    product, _, _ = await _setup_stock(
        client, manager, initial_qty="10", expiry_date=(date.today() + timedelta(days=30)).isoformat()
    )
    queue = "/api/v1/cash-bills"
    bill_id = "BILL-" + uuid.uuid4().hex
    payload = {
        "id": bill_id, "customer": "Walk-in", "customerName": "Walk-in", "phone": "-",
        "items": [{"name": product["name"], "sku": product["sku"], "qty": 3, "unitPrice": "55.50"}],
    }
    payment = f"{queue}/{bill_id}/payment"
    balance_url = f"/api/v1/stock/balances/{product['id']}"

    async def balance():
        response = await client.get(balance_url, headers=manager)
        return sum(Decimal(row["quantity"]) for row in response.json())

    assert (await client.get(queue)).status_code == 401
    sent = await client.post(queue, headers=billing, json=payload)
    assert sent.status_code == 201, sent.text
    assert sent.json()["amount"] == "166.50"
    assert (await client.post(queue, headers=billing, json=payload)).status_code == 201
    pending = (await client.get(queue, headers=cash)).json()
    assert [(bill["id"], bill["status"]) for bill in pending] == [(bill_id, "Awaiting payment")]
    assert await balance() == 10
    assert (await client.post(payment, headers=billing, json={"method": "Cash"})).status_code == 403

    paid = await client.post(payment, headers=cash, json={"method": "Cash"})
    assert paid.status_code == 200, paid.text
    assert paid.json()["status"] == "Paid"
    assert paid.json()["alreadyPaid"] is False
    assert await balance() == 7
    retry = (await client.post(payment, headers=cash, json={"method": "Card"})).json()
    assert retry["alreadyPaid"] is True
    assert retry["paymentMethod"] == "Cash"
    assert retry["receiptNo"] == paid.json()["receiptNo"]
    assert await balance() == 7
    assert (await client.get(queue, headers=billing)).json()[0]["status"] == "Paid"

    # A multi-line bill that runs out of stock stays pending and rolls back earlier deductions.
    short_id = "BILL-" + uuid.uuid4().hex
    payload["id"] = short_id
    payload["items"].append({**payload["items"][0], "qty": 8})
    assert (await client.post(queue, headers=billing, json=payload)).status_code == 201
    failed = await client.post(f"{queue}/{short_id}/payment", headers=cash, json={"method": "Cash"})
    assert failed.status_code == 409, failed.text
    await db_session.rollback()  # The fixture shares a session. Production closes it per request.
    assert await balance() == 7
    assert next(bill for bill in (await client.get(queue, headers=cash)).json()
                if bill["id"] == short_id)["status"] == "Awaiting payment"
