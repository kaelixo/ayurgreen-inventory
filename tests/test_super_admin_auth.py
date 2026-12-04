import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.auth import UserCreate
from app.services.auth_service import create_user

@pytest.mark.asyncio
async def test_super_admin_login_page_and_protection(client: AsyncClient, db_session: AsyncSession):
    # 1. Unauthenticated requests to Super Admin routes redirect to /super-admin/login
    for path in ("/super-admin", "/admin/users", "/admin/users/create", "/admin/roles"):
        resp = await client.get(path, follow_redirects=False)
        assert resp.status_code == 302
        assert resp.headers["location"].startswith("/super-admin/login?next=")

    # 2. Login page renders cleanly on both aliases
    for login_path in ("/super-admin/login", "/admin/login"):
        login_page = await client.get(login_path)
        assert login_page.status_code == 200
        assert "Sign in as Super Admin" in login_page.text
        assert "/static/logo.png" in login_page.text

    # 3. Non-super-admin users are rejected with 403
    bad_role_resp = await client.post(
        "/api/v1/auth/super-admin/login",
        json={"username": "manager_test", "password": "Password123!"}
    )
    assert bad_role_resp.status_code == 403

    # 4. Wrong password fails with 401
    await create_user(
        db_session,
        UserCreate(
            username="superadmin_test",
            password="SuperSecret123!",
            full_name="Super Admin Test",
            email="superadmin_test@ayurgreen.com",
            role_names=["SUPER_ADMIN"]
        )
    )
    wrong_pw = await client.post(
        "/api/v1/auth/super-admin/login",
        json={"username": "superadmin_test", "password": "WrongPassword!"}
    )
    assert wrong_pw.status_code == 401

    # 5. Valid Super Admin login via email sets session cookie and unlocks protected pages
    ok_resp = await client.post(
        "/api/v1/auth/super-admin/login",
        json={"username": "superadmin_test@ayurgreen.com", "password": "SuperSecret123!", "remember_me": True}
    )
    assert ok_resp.status_code == 200
    assert "super_admin_token" in ok_resp.cookies
    assert ok_resp.json()["user"]["username"] == "superadmin_test"

    for path in ("/super-admin", "/admin/users", "/admin/users/create", "/admin/roles"):
        authed_page = await client.get(path, follow_redirects=False)
        assert authed_page.status_code == 200
        assert "/super-admin/logout" in authed_page.text

    # 6. Already logged-in user visiting /super-admin/login redirects to /super-admin (and rejects open redirects)
    already_authed = await client.get("/super-admin/login?next=//evil.com", follow_redirects=False)
    assert already_authed.status_code == 302
    assert already_authed.headers["location"] == "/super-admin"

    # 7. Logout clears cookie and re-locks Super Admin routes
    logout_resp = await client.get("/super-admin/logout", follow_redirects=False)
    assert logout_resp.status_code == 302
    assert logout_resp.headers["location"] == "/super-admin/login"

    after_logout = await client.get("/super-admin", follow_redirects=False)
    assert after_logout.status_code == 302
    assert after_logout.headers["location"].startswith("/super-admin/login")

@pytest.mark.asyncio
async def test_manager_dashboard_login_and_protection(client: AsyncClient, db_session: AsyncSession):
    # 1. Unauthenticated requests to Manager Dashboard and operations routes redirect to /login
    for path in ("/", "/dashboard", "/overview", "/products", "/billing", "/cash", "/reports"):
        resp = await client.get(path, follow_redirects=False)
        assert resp.status_code == 302
        assert resp.headers["location"].startswith("/login?next=")

    # 1b. Unauthenticated request to /assigned-staff redirects to Staff Workspace login
    guide_unauth = await client.get("/assigned-staff", follow_redirects=False)
    assert guide_unauth.status_code == 302
    assert guide_unauth.headers["location"].startswith("/assigned-staff/login?next=")

    guide_login_page = await client.get("/assigned-staff/login")
    assert guide_login_page.status_code == 200
    assert "Sign in to Staff Workspace" in guide_login_page.text

    # 2. Workspace login page renders cleanly on /login, /user/login, /staff/login, /manager/login
    for login_path in ("/login", "/user/login", "/staff/login", "/manager/login"):
        login_page = await client.get(login_path)
        assert login_page.status_code == 200
        assert "Sign in to Ayurgreen One Core" in login_page.text
        assert "/static/logo.png" in login_page.text

    # 3. Wrong password fails with 401
    wrong_pw = await client.post(
        "/api/v1/auth/portal/login",
        json={"username": "manager_test", "password": "WrongPassword!"}
    )
    assert wrong_pw.status_code == 401

    # 4. Valid Manager login sets manager_token cookie and unlocks full Manager Dashboard + operations routes
    ok_resp = await client.post(
        "/api/v1/auth/portal/login",
        json={"username": "manager_test", "password": "Password123!", "remember_me": False}
    )
    assert ok_resp.status_code == 200
    assert "manager_token" in ok_resp.cookies
    assert ok_resp.json()["user"]["username"] == "manager_test"

    dash = await client.get("/dashboard", follow_redirects=False)
    assert dash.status_code == 200
    assert "Today's collections" in dash.text
    assert "/logout" in dash.text

    for path in ("/", "/overview", "/products", "/cash", "/billing", "/purchase-orders", "/settings"):
        authed_page = await client.get(path, follow_redirects=False)
        assert authed_page.status_code == 200

    # 5. Already logged-in user visiting /login redirects to /dashboard (open redirects blocked)
    already_authed = await client.get("/login?next=//evil.com", follow_redirects=False)
    assert already_authed.status_code == 302
    assert already_authed.headers["location"] == "/dashboard"

    # 5b. Manager can access Cash Counter Daily Closing & Delivery Counter pages
    dc_resp = await client.get("/daily-closing")
    assert dc_resp.status_code == 200
    assert "Daily Closing" in dc_resp.text
    assert "Cash denomination count" in dc_resp.text
    assert "Submit Closing for Review" in dc_resp.text

    ev_resp = await client.get("/entry-visits")
    assert ev_resp.status_code == 200
    assert "Entry &amp; Visits" in ev_resp.text
    assert "Awaiting staff" in ev_resp.text
    assert "Returning driver?" in ev_resp.text

    ev_new_resp = await client.get("/entry-visits/new")
    assert ev_new_resp.status_code == 200
    assert "Record new arrival" in ev_new_resp.text
    assert "1. Driver identification" in ev_new_resp.text
    assert "Ready to confirm" in ev_new_resp.text

    ev_staff_resp = await client.get("/entry-visits/staff")
    assert ev_staff_resp.status_code == 200
    assert "Entry &amp; Visit staff" in ev_staff_resp.text
    assert "Assign &amp; notify" in ev_staff_resp.text

    ev_my_resp = await client.get("/entry-visits/my-visits")
    assert ev_my_resp.status_code == 200
    assert "My visits" in ev_my_resp.text
    assert "New group assigned" in ev_my_resp.text

    for guide_path, expected_text in (
        ("/assigned-staff", "My visits"),
        ("/assigned-staff/garden-tours", "Garden tour"),
        ("/assigned-staff/purchase-assistance", "Customer orders"),
        ("/assigned-staff/order-sent", "Order sent to billing"),
        ("/assigned-staff/my-orders", "My orders"),
        ("/assigned-staff/notifications", "Notifications"),
    ):
        g_resp = await client.get(guide_path)
        assert g_resp.status_code == 200
        assert expected_text in g_resp.text

    for del_path, expected_heading in (
        ("/delivery", "Delivery Overview"),
        ("/delivery/preparation", "Prepare Order"),
        ("/delivery/ready", "Ready for Collection"),
        ("/delivery/handover", "Verify Handover"),
        ("/delivery/handover/complete", "Handover Complete"),
        ("/delivery/completed", "Completed Orders"),
        ("/delivery/exceptions", "Delivery Exceptions"),
    ):
        del_resp = await client.get(del_path)
        assert del_resp.status_code == 200
        assert expected_heading in del_resp.text

    # 6. Manager cookie does NOT unlock /super-admin
    sa_resp = await client.get("/super-admin", follow_redirects=False)
    assert sa_resp.status_code == 302
    assert sa_resp.headers["location"].startswith("/super-admin/login")

    # 7. Logout clears cookie and re-locks Dashboard
    logout_resp = await client.get("/logout", follow_redirects=False)
    assert logout_resp.status_code == 302
    assert logout_resp.headers["location"] == "/login"

    after_logout = await client.get("/dashboard", follow_redirects=False)
    assert after_logout.status_code == 302
    assert after_logout.headers["location"].startswith("/login")

@pytest.mark.asyncio
async def test_staff_user_creation_login_and_role_permissions(client: AsyncClient, db_session: AsyncSession):
    # 1. Super Admin creates Billing staff user "sahmak" through the Admin API
    await create_user(
        db_session,
        UserCreate(
            username="superadmin_creator",
            password="SuperSecret123!",
            full_name="Super Admin Creator",
            role_names=["SUPER_ADMIN"]
        )
    )
    sa_login = await client.post(
        "/api/v1/auth/super-admin/login",
        json={"username": "superadmin_creator", "password": "SuperSecret123!"}
    )
    assert sa_login.status_code == 200

    create_resp = await client.post(
        "/api/v1/auth/admin/users",
        json={
            "username": "sahmak",
            "password": "SahmakPass123!",
            "full_name": "Sahmak",
            "email": "sahmak@ayurgreen.com",
            "role": "Billing staff",
            "is_active": True,
            "phone": "+91 98765 11111",
            "staff_ref": "EMP-0199"
        }
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["username"] == "sahmak"
    assert created["role"] == "Billing staff"
    assert created["role_code"] == "BILLING_STAFF"

    # 2. Sahmak logs in at /api/v1/auth/portal/login with her own credentials
    sahmak_login = await client.post(
        "/api/v1/auth/portal/login",
        json={"username": "sahmak", "password": "SahmakPass123!"}
    )
    assert sahmak_login.status_code == 200
    assert "manager_token" in sahmak_login.cookies

    # 3. On /dashboard, Sahmak sees only her Billing staff role & permitted sessions (no Inventory, no Cash, no permissions table)
    dash = await client.get("/dashboard")
    assert dash.status_code == 200
    assert "Welcome, Sahmak" in dash.text
    assert "Your Permitted Sessions" in dash.text
    assert "Your Role Permissions" not in dash.text
    assert 'href="/billing"' in dash.text
    assert 'href="/reports"' in dash.text
    assert 'href="/overview"' not in dash.text
    assert 'href="/products"' not in dash.text
    assert 'href="/cash"' not in dash.text
    assert 'href="/settings"' not in dash.text
    assert '<span>Inventory</span>' not in dash.text
    assert '<span>Driver Incentives</span>' not in dash.text
    assert "Today's collections" not in dash.text

    # 4. Sahmak can access her permitted dedicated Billing pages and Billing Reports
    billing_dash = await client.get("/billing/dashboard")
    assert billing_dash.status_code == 200
    assert "Billing Dashboard" in billing_dash.text
    assert 'id="pane-dashboard"' in billing_dash.text

    billing_page = await client.get("/billing")
    assert billing_page.status_code == 200
    assert "Billing Counter" in billing_page.text
    assert "Sahmak" in billing_page.text
    assert "Billing staff" in billing_page.text
    assert 'href="/billing/active-groups"' in billing_page.text
    assert 'href="/billing/held-bills"' in billing_page.text
    assert 'href="/billing/sent-to-cash"' in billing_page.text
    assert 'href="/billing/returns"' in billing_page.text
    assert 'href="/billing/daily-summary"' in billing_page.text

    active_groups_page = await client.get("/billing/active-groups")
    assert active_groups_page.status_code == 200
    assert "Active Groups" in active_groups_page.text
    assert "Open customer billing" in active_groups_page.text

    held_bills_page = await client.get("/billing/held-bills")
    assert held_bills_page.status_code == 200
    assert "Held Bills" in held_bills_page.text
    assert "Resume draft" in held_bills_page.text

    sent_cash_page = await client.get("/billing/sent-to-cash")
    assert sent_cash_page.status_code == 200
    assert "Sent to Cash" in sent_cash_page.text
    assert "View bill details" in sent_cash_page.text
    assert "Request item changes" in sent_cash_page.text

    returns_page = await client.get("/billing/returns")
    assert returns_page.status_code == 200
    assert "Returns" in returns_page.text
    assert "Return responsibilities" in returns_page.text
    assert "Prepare return request" in returns_page.text
    assert "View original bill" in returns_page.text

    daily_summary_page = await client.get("/billing/daily-summary")
    assert daily_summary_page.status_code == 200
    assert "Daily Billing Summary" in daily_summary_page.text
    assert "Daily Summary" in daily_summary_page.text
    assert "Billing activity today" in daily_summary_page.text
    assert "Payment and return context" in daily_summary_page.text

    billing_reports_page = await client.get("/billing/reports")
    assert billing_reports_page.status_code == 200
    assert "Available report views" in billing_reports_page.text
    assert "Generate PDF / CSV" in billing_reports_page.text
    assert 'href="/billing/reports"' in billing_reports_page.text

    report_export_page = await client.get("/billing/reports/export")
    assert report_export_page.status_code == 200
    assert "Report Export Ready" in report_export_page.text
    assert "Download PDF" in report_export_page.text
    assert "Download CSV" in report_export_page.text

    bill_history_page = await client.get("/billing/bill-history")
    assert bill_history_page.status_code == 200
    assert "Bill History" in bill_history_page.text
    assert "Trace the selected bill" in bill_history_page.text
    assert "Open revision history" in bill_history_page.text
    assert 'href="/billing/bill-history"' in bill_history_page.text

    bill_details_page = await client.get("/billing/bill-details?bill=BILL-008126")
    assert bill_details_page.status_code == 200
    assert "Bill Details &amp; Revision History" in bill_details_page.text
    assert "Customer and handoff" in bill_details_page.text

    return_new_page = await client.get("/billing/returns/new")
    assert return_new_page.status_code == 200
    assert "New Return Request" in return_new_page.text
    assert "Submit return request" in return_new_page.text

    return_submitted_page = await client.get("/billing/returns/submitted")
    assert return_submitted_page.status_code == 200
    assert "Return Request Submitted" in return_submitted_page.text
    assert "Back to return register" in return_submitted_page.text
    assert "Detailed billing report" in daily_summary_page.text
    assert "View bill history" in daily_summary_page.text

    reports_res = await client.get("/reports")
    assert reports_res.status_code == 200

    # 5. Server enforces 403 Access Restricted on Inventory and non-permitted modules
    for blocked_path in ("/overview", "/products", "/cash", "/pending-payments", "/paid-bills", "/daily-closing", "/delivery", "/delivery/preparation", "/delivery/exceptions", "/entry-visits", "/entry-visits/new", "/entry-visits/staff", "/entry-visits/my-visits", "/assigned-staff", "/assigned-staff/garden-tours", "/purchase-orders", "/stock-audit", "/settings"):
        blocked = await client.get(blocked_path, follow_redirects=False)
        assert blocked.status_code == 403
        assert "Access Restricted" in blocked.text
        assert "Billing staff" in blocked.text

    # 6. Sahmak cannot sign into Super Admin
    sa_denied = await client.post(
        "/api/v1/auth/super-admin/login",
        json={"username": "sahmak", "password": "SahmakPass123!"}
    )
    assert sa_denied.status_code == 403

    # 7. Deactivated account cannot log in
    deact = await client.patch(
        f"/api/v1/auth/admin/users/{created['id']}",
        json={"is_active": False}
    )
    assert deact.status_code == 200
    deact_login = await client.post(
        "/api/v1/auth/portal/login",
        json={"username": "sahmak", "password": "SahmakPass123!"}
    )
    assert deact_login.status_code == 403

@pytest.mark.asyncio
async def test_per_user_extra_session_override(client: AsyncClient, db_session: AsyncSession):
    # 1. Super Admin creates two Billing staff users: neha_extra and sahmak_plain
    await create_user(
        db_session,
        UserCreate(
            username="superadmin_override",
            password="SuperSecret123!",
            full_name="Super Admin Override",
            role_names=["SUPER_ADMIN"]
        )
    )
    sa_login = await client.post(
        "/api/v1/auth/super-admin/login",
        json={"username": "superadmin_override", "password": "SuperSecret123!"}
    )
    assert sa_login.status_code == 200

    neha_resp = await client.post(
        "/api/v1/auth/admin/users",
        json={
            "username": "neha_extra",
            "password": "NehaPass123!",
            "full_name": "Neha Extra",
            "role": "Billing staff",
            "is_active": True,
        }
    )
    assert neha_resp.status_code == 201
    neha_id = neha_resp.json()["id"]

    sahmak_resp = await client.post(
        "/api/v1/auth/admin/users",
        json={
            "username": "sahmak_plain",
            "password": "SahmakPass123!",
            "full_name": "Sahmak Plain",
            "role": "Billing staff",
            "is_active": True,
        }
    )
    assert sahmak_resp.status_code == 201

    # 2. Grant Inventory ONLY to neha_extra via PATCH /api/v1/auth/admin/users/{id}
    patch_resp = await client.patch(
        f"/api/v1/auth/admin/users/{neha_id}",
        json={"extra_modules": ["inventory"]}
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["extra_modules"] == ["inventory"]
    assert "Inventory" in patch_resp.json()["access"]

    # 3. Log in as neha_extra -> Inventory is visible and accessible, Cash/Purchases remain 403
    neha_login = await client.post(
        "/api/v1/auth/portal/login",
        json={"username": "neha_extra", "password": "NehaPass123!"}
    )
    assert neha_login.status_code == 200

    neha_dash = await client.get("/dashboard")
    assert neha_dash.status_code == 200
    assert 'href="/overview"' in neha_dash.text
    assert 'href="/billing"' in neha_dash.text
    assert 'href="/cash"' not in neha_dash.text

    assert (await client.get("/overview")).status_code == 200
    assert (await client.get("/products")).status_code == 200
    assert (await client.get("/billing")).status_code == 200
    assert (await client.get("/cash", follow_redirects=False)).status_code == 403
    assert (await client.get("/purchase-orders", follow_redirects=False)).status_code == 403

    # 4. Log in as sahmak_plain -> Inventory remains hidden and blocked with 403
    await client.get("/logout", follow_redirects=False)
    sahmak_login = await client.post(
        "/api/v1/auth/portal/login",
        json={"username": "sahmak_plain", "password": "SahmakPass123!"}
    )
    assert sahmak_login.status_code == 200

    sahmak_dash = await client.get("/dashboard")
    assert sahmak_dash.status_code == 200
    assert 'href="/overview"' not in sahmak_dash.text
    assert 'href="/billing"' in sahmak_dash.text
    assert (await client.get("/overview", follow_redirects=False)).status_code == 403
    assert (await client.get("/products", follow_redirects=False)).status_code == 403

    # 5. Super Admin can edit user details and delete a user (but cannot self-delete)
    await client.post(
        "/api/v1/auth/super-admin/login",
        json={"username": "superadmin_override", "password": "SuperSecret123!"}
    )
    users_page = await client.get("/admin/users")
    assert users_page.status_code == 200
    assert "openDeleteModal" in users_page.text
    assert "openUserModal" in users_page.text

    edit_resp = await client.patch(
        f"/api/v1/auth/admin/users/{neha_id}",
        json={"full_name": "Neha Updated", "email": "neha.updated@ayurgreen.com"}
    )
    assert edit_resp.status_code == 200
    assert edit_resp.json()["full_name"] == "Neha Updated"
    assert edit_resp.json()["email"] == "neha.updated@ayurgreen.com"

    sahmak_id = sahmak_resp.json()["id"]
    del_resp = await client.delete(f"/api/v1/auth/admin/users/{sahmak_id}")
    assert del_resp.status_code == 200
    assert del_resp.json()["status"] == "deleted"

    # Confirm deleted user is gone from list and self-delete is blocked
    users_list = (await client.get("/api/v1/auth/admin/users")).json()
    assert all(u["id"] != sahmak_id for u in users_list)
    self_id = next(u["id"] for u in users_list if u["username"] == "superadmin_override")
    self_del = await client.delete(f"/api/v1/auth/admin/users/{self_id}")
    assert self_del.status_code == 400
