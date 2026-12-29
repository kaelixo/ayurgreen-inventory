import logging
import os
import secrets
from urllib.parse import quote
from contextlib import asynccontextmanager
from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import engine, AsyncSessionLocal, get_db
from app.core.rbac import (
    EXTRA_SESSION_MODULES,
    get_primary_role_code,
    get_role_display_name,
    get_access_scope_label,
    can_access_path,
    get_permitted_sessions,
    get_role_home_url,
)
from app.models.base import Base
from app.models.auth import User, Role, UserProfile
from app.models.unit import UnitMaster
from app.api.dependencies import (
    SUPER_ADMIN_COOKIE_NAME,
    MANAGER_COOKIE_NAME,
    get_super_admin_from_cookie,
    get_manager_from_cookie,
)
from app.api.v1.router import api_router
from app.services.auth_service import seed_roles_and_permissions, create_user, get_role_matrix, get_user_extra_modules
from app.schemas.auth import UserCreate

logger = logging.getLogger("ayurgreen.seed")


def _seed_password(username: str) -> str:
    """Password for a seeded account: SEED_PASSWORD_<USERNAME> from the environment,
    otherwise a random one printed once to the server console."""
    env_value = os.environ.get(f"SEED_PASSWORD_{username.upper()}", "").strip()
    if env_value:
        return env_value
    generated = secrets.token_urlsafe(12)
    message = (
        f"Created seed account '{username}' with a one-time random password: {generated} "
        f"(set SEED_PASSWORD_{username.upper()} to choose it). Change it after first login."
    )
    logger.warning(message)
    print(message, flush=True)
    return generated


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 1. Initialize DB tables
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # Ensure default_selling_price exists on pre-existing products tables
        try:
            cols = (await conn.exec_driver_sql("PRAGMA table_info(products)")).fetchall()
            col_names = {row[1] for row in cols}
            if "default_selling_price" not in col_names:
                await conn.exec_driver_sql("ALTER TABLE products ADD COLUMN default_selling_price NUMERIC(12, 2)")
            if "default_purchase_cost" not in col_names:
                await conn.exec_driver_sql("ALTER TABLE products ADD COLUMN default_purchase_cost NUMERIC(12, 2)")
        except Exception:
            pass
        try:
            bs_cols = (await conn.exec_driver_sql("PRAGMA table_info(branch_settings)")).fetchall()
            bs_names = {row[1] for row in bs_cols}
            if "gst_rate_percent" not in bs_names:
                await conn.exec_driver_sql("ALTER TABLE branch_settings ADD COLUMN gst_rate_percent NUMERIC(5, 2) NOT NULL DEFAULT 5.00")
            if "gst_inclusive" not in bs_names:
                await conn.exec_driver_sql("ALTER TABLE branch_settings ADD COLUMN gst_inclusive BOOLEAN NOT NULL DEFAULT 1")
            if "gstin" not in bs_names:
                await conn.exec_driver_sql("ALTER TABLE branch_settings ADD COLUMN gstin VARCHAR(20) DEFAULT '32ACQFA5917N1ZY'")
        except Exception:
            pass

    # 2. Seed Roles, Permissions, and Default Launch Units
    async with AsyncSessionLocal() as session:
        await seed_roles_and_permissions(session)

        # Seed standard launch units
        units_seed = [
            ("PACK", "Pack", "COUNT", 0),
            ("CARTON", "Carton", "COUNT", 0),
            ("KG", "Kilogram", "WEIGHT", 3),
            ("G", "Gram", "WEIGHT", 2),
            ("ML", "Millilitre", "VOLUME", 2),
            ("L", "Litre", "VOLUME", 3),
            ("PCS", "Pieces", "COUNT", 0),
        ]
        for code, name, dim, prec in units_seed:
            existing = (await session.execute(select(UnitMaster).where(UnitMaster.code == code))).scalar_one_or_none()
            if not existing:
                session.add(UnitMaster(code=code, name=name, dimension=dim, precision=prec, is_active=True))
        await session.commit()

        # Seed default manager user if not exists
        admin_user = (await session.execute(select(User).where(User.username == "manager"))).scalar_one_or_none()
        if not admin_user:
            await create_user(
                session,
                UserCreate(
                    username="manager",
                    password=_seed_password("manager"),
                    full_name="Branch Manager",
                    email="manager@ayurgreen.com",
                    role_names=["MANAGER"],
                    branch="MAIN_BRANCH"
                )
            )

        # Seed default super admin user if not exists
        super_admin_user = (await session.execute(select(User).where(User.username == "superadmin"))).scalar_one_or_none()
        if not super_admin_user:
            await create_user(
                session,
                UserCreate(
                    username="superadmin",
                    password=_seed_password("superadmin"),
                    full_name="Super Admin",
                    email="superadmin@ayurgreen.com",
                    role_names=["SUPER_ADMIN"],
                    branch="MAIN_BRANCH"
                )
            )

        # Seed standard staff accounts idempotently if not present
        staff_seeds = [
            ("neha", "Neha Thomas", "neha.thomas@ayurgreen.com", "BILLING_STAFF", True, "+91 98765 43210", "EMP-0101"),
            ("arun", "Arun Kumar", "arun.kumar@ayurgreen.com", "CASHIER", True, "+91 98765 43211", "EMP-0102"),
            ("anjali", "Anjali Nair", "anjali.nair@ayurgreen.com", "GUIDE", True, "+91 98765 43212", "EMP-0103"),
            ("latha", "Latha Jose", "latha.jose@ayurgreen.com", "INVENTORY_MANAGER", True, "+91 98765 43213", "EMP-0104"),
            ("ahana", "Dr Ahana Salim", "ahana.salim@ayurgreen.com", "DOCTOR", True, "+91 98765 43214", "EMP-0105"),
            ("riya", "Riya Joseph", "riya.jose@ayurgreen.com", "ENTRY_STAFF", False, "+91 98765 43215", "EMP-0106"),
            ("anitha", "Anitha", "anitha.accounts@ayurgreen.com", "ACCOUNTS", True, "+91 98765 43216", "EMP-0107"),
        ]
        for uname, fname, email, rcode, active, phone, sref in staff_seeds:
            existing_staff = (await session.execute(select(User).where(User.username == uname))).scalar_one_or_none()
            if not existing_staff:
                created = await create_user(
                    session,
                    UserCreate(
                        username=uname,
                        password=_seed_password(uname),
                        full_name=fname,
                        email=email,
                        role_names=[rcode],
                        branch="MAIN_BRANCH",
                    )
                )
                if not active:
                    created.is_active = False
                session.add(UserProfile(user_id=created.id, phone=phone, staff_ref=sref))
                await session.commit()

    yield
    # Cleanup
    await engine.dispose()

app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    lifespan=lifespan,
    description="Backend API for Ayurgreen Spices & Herbals Inventory Management System",
    docs_url="/docs" if settings.api_docs_enabled else None,
    redoc_url="/redoc" if settings.api_docs_enabled else None,
    openapi_url="/openapi.json" if settings.api_docs_enabled else None,
)

# CORS: only the configured origins may call the API with cookies.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix=settings.API_V1_STR)

# Templates & Static Files
static_dir = os.path.join(os.path.dirname(__file__), "static")
templates_dir = os.path.join(os.path.dirname(__file__), "templates")
if os.path.exists(static_dir):
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

templates = Jinja2Templates(directory=templates_dir)

def _sanitize_next_url(next_url: str | None, fallback: str = "/super-admin") -> str:
    """Allow only safe relative redirect paths inside the application."""
    if not next_url or not next_url.startswith("/") or next_url.startswith("//"):
        return fallback
    return next_url

async def _render_protected_page(
    request: Request,
    db: AsyncSession,
    cookie_checker,
    login_path: str,
    template_name: str,
    active_tab: str,
    title: str,
    extra_context: dict | None = None,
):
    """Redirect unauthenticated visitors to login_path or render the requested page."""
    current_user = await cookie_checker(request, db)
    if not current_user:
        next_param = quote(request.url.path, safe="/")
        return RedirectResponse(url=f"{login_path}?next={next_param}", status_code=302)
    context = {
        "active_tab": active_tab,
        "title": title,
        "current_user": current_user,
        "extra_session_options": EXTRA_SESSION_MODULES,
    }
    if extra_context:
        context.update(extra_context)
    return templates.TemplateResponse(
        request=request,
        name=template_name,
        context=context,
    )

async def _render_manager_page(
    request: Request,
    db: AsyncSession,
    template_name: str,
    active_tab: str,
    title: str,
    extra_context: dict | None = None,
    login_path: str = "/login",
):
    """Ensure signed-in workspace session and enforce role-based access + per-user overrides."""
    current_user = await get_manager_from_cookie(request, db)
    if not current_user and login_path == "/login":
        current_user = await get_super_admin_from_cookie(request, db)
    if not current_user:
        next_param = quote(request.url.path, safe="/")
        return RedirectResponse(url=f"{login_path}?next={next_param}", status_code=302)

    role_code = get_primary_role_code(current_user)
    role_label = get_role_display_name(role_code)
    matrix_rows = await get_role_matrix(db, role_code)
    extra_modules = await get_user_extra_modules(db, current_user.id)
    permitted_sessions = get_permitted_sessions(role_code, matrix_rows, extra_modules)
    access_scope = get_access_scope_label(role_code, extra_modules)

    if not can_access_path(role_code, matrix_rows, request.url.path, extra_modules):
        return templates.TemplateResponse(
            request=request,
            name="access_denied.html",
            status_code=403,
            context={
                "title": "Access Restricted - Ayurgreen One Core",
                "current_user": current_user,
                "user_role_code": role_code,
                "user_role_label": role_label,
                "user_access_scope": access_scope,
                "requested_path": request.url.path,
                "permitted_sessions": permitted_sessions,
                "role_matrix": matrix_rows,
            }
        )

    context = {
        "active_tab": active_tab,
        "title": title,
        "current_user": current_user,
        "user_role_code": role_code,
        "user_role_label": role_label,
        "user_access_scope": access_scope,
        "role_matrix": matrix_rows,
        "permitted_sessions": permitted_sessions,
        "can_access": lambda path: can_access_path(role_code, matrix_rows, path, extra_modules),
        "is_manager_or_admin": role_code in ("MANAGER", "SUPER_ADMIN"),
        "user_home_url": get_role_home_url(role_code, matrix_rows, extra_modules),
        "logout_url": "/logout",
    }
    if extra_context:
        context.update(extra_context)

    return templates.TemplateResponse(
        request=request,
        name=template_name,
        context=context,
    )

async def _render_super_admin_page(
    request: Request,
    db: AsyncSession,
    template_name: str,
    active_tab: str,
    title: str,
    extra_context: dict | None = None,
):
    return await _render_protected_page(
        request, db, get_super_admin_from_cookie, "/super-admin/login", template_name, active_tab, title, extra_context
    )

PORTAL_CONFIGS = {
    "manager": {
        "title": "Workspace Login - Ayurgreen One Core",
        "eyebrow": "Ayurgreen One Core · User Sign In",
        "badge_label": "Store & Staff Workspace",
        "badge_icon": "fa-store",
        "panel_title": "Role-Based Store Operations",
        "panel_subtitle": "Sign in with your staff or manager credentials. Your workspace and permissions adjust automatically to your assigned role.",
        "feature_1_icon": "fa-user-check",
        "feature_1_title": "Personalized Session Access",
        "feature_1_desc": "See only the counters, modules, and reports assigned to your role",
        "feature_2_icon": "fa-shield-halved",
        "feature_2_title": "Live Permission Visibility",
        "feature_2_desc": "Inspect your exact view, create, approve, and export permissions",
        "form_heading": "Sign in to Ayurgreen One Core",
        "form_subheading": "Enter your username or email and password to open your permitted workspace.",
        "username_placeholder": "username or email (e.g. manager, sahmak)",
        "submit_label": "Sign in to Workspace",
        "login_endpoint": "/api/v1/auth/portal/login",
        "default_next": "/dashboard",
        "alt_portal_href": "/super-admin/login",
        "alt_portal_label": "Super Admin Console",
    },
    "super_admin": {
        "title": "Super Admin Login - Ayurgreen Spices & Herbals",
        "eyebrow": "Management / Authentication",
        "badge_label": "Super Admin Console",
        "badge_icon": "fa-shield-halved",
        "panel_title": "Access Control & Operations Governance",
        "panel_subtitle": "Restricted console for provisioning staff accounts, assigning role scopes, and managing store-wide permissions.",
        "feature_1_icon": "fa-users-gear",
        "feature_1_title": "Staff User Management",
        "feature_1_desc": "Create, activate, or suspend accounts",
        "feature_2_icon": "fa-key",
        "feature_2_title": "Roles & Permissions Matrix",
        "feature_2_desc": "Granular view, approve, and post controls",
        "form_heading": "Sign in as Super Admin",
        "form_subheading": "Enter your Super Admin username or email and password to continue.",
        "username_placeholder": "superadmin",
        "submit_label": "Sign in to Super Admin",
        "login_endpoint": "/api/v1/auth/super-admin/login",
        "default_next": "/super-admin",
        "alt_portal_href": "/login",
        "alt_portal_label": "User & Manager Login",
    },
    "assigned_staff": {
        "title": "Staff Workspace Login - Ayurgreen Spices & Herbals",
        "eyebrow": "Ayurgreen One Core · Staff Sign In",
        "badge_label": "Assigned Staff & Guides",
        "badge_icon": "fa-person-chalkboard",
        "panel_title": "Garden Tours & Purchase Assistance",
        "panel_subtitle": "Sign in with your assigned staff or guide credentials to view group assignments, run garden tours, and assist customers.",
        "feature_1_icon": "fa-leaf",
        "feature_1_title": "Live Group Assignments",
        "feature_1_desc": "Receive Entry Desk visit alerts and passenger counts",
        "feature_2_icon": "fa-cart-shopping",
        "feature_2_title": "Linked Purchase Assistance",
        "feature_2_desc": "Keep every customer basket linked to its driver and visit",
        "form_heading": "Sign in to Staff Workspace",
        "form_subheading": "Enter your staff username or email and password to open My Visits.",
        "username_placeholder": "username or email (e.g. anjali, latha)",
        "submit_label": "Sign in to Staff Workspace",
        "login_endpoint": "/api/v1/auth/portal/login",
        "default_next": "/assigned-staff",
        "alt_portal_href": "/login",
        "alt_portal_label": "Main Workspace Login",
    },
}

@app.get("/login", include_in_schema=False)
@app.get("/user/login", include_in_schema=False)
@app.get("/staff/login", include_in_schema=False)
@app.get("/manager/login", include_in_schema=False)
async def serve_manager_login(
    request: Request,
    next: str | None = None,
    db: AsyncSession = Depends(get_db)
):
    safe_next = _sanitize_next_url(next, "/dashboard")
    if await get_manager_from_cookie(request, db):
        return RedirectResponse(url=safe_next, status_code=302)
    portal = PORTAL_CONFIGS["manager"]
    return templates.TemplateResponse(
        request=request,
        name="portal_login.html",
        context={"title": portal["title"], "portal": portal, "next_url": safe_next}
    )

@app.get("/assigned-staff/login", include_in_schema=False)
@app.get("/guides/login", include_in_schema=False)
async def serve_assigned_staff_login(
    request: Request,
    next: str | None = None,
    db: AsyncSession = Depends(get_db)
):
    safe_next = _sanitize_next_url(next, "/assigned-staff")
    if await get_manager_from_cookie(request, db):
        return RedirectResponse(url=safe_next, status_code=302)
    portal = PORTAL_CONFIGS["assigned_staff"]
    return templates.TemplateResponse(
        request=request,
        name="portal_login.html",
        context={"title": portal["title"], "portal": portal, "next_url": safe_next}
    )

@app.get("/assigned-staff/logout", include_in_schema=False)
async def serve_assigned_staff_logout():
    response = RedirectResponse(url="/assigned-staff/login", status_code=302)
    response.delete_cookie(key=MANAGER_COOKIE_NAME, path="/")
    return response

@app.get("/logout", include_in_schema=False)
@app.get("/manager/logout", include_in_schema=False)
@app.get("/billing/logout", include_in_schema=False)
@app.get("/cash/logout", include_in_schema=False)
async def serve_manager_logout():
    response = RedirectResponse(url="/login", status_code=302)
    response.delete_cookie(key=MANAGER_COOKIE_NAME, path="/")
    response.delete_cookie(key=SUPER_ADMIN_COOKIE_NAME, path="/")
    return response

@app.get("/", include_in_schema=False)
@app.get("/dashboard", include_in_schema=False)
async def serve_main_dashboard(request: Request, db: AsyncSession = Depends(get_db)):
    current_user = await get_manager_from_cookie(request, db)
    if current_user and get_primary_role_code(current_user) == "SHAREHOLDER":
        return RedirectResponse(url="/shareholder", status_code=302)
    return await _render_manager_page(request, db, "main_dashboard.html", "dashboard", "Dashboard - Ayurgreen One Core")

@app.get("/overview", include_in_schema=False)
@app.get("/inventory", include_in_schema=False)
async def serve_overview(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(request, db, "overview.html", "overview", "Inventory Control Centre - Ayurgreen Spices & Herbals")

@app.get("/billing/dashboard", include_in_schema=False)
async def serve_billing_dashboard(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(
        request,
        db,
        "billing_dashboard.html",
        "billing-dashboard",
        "Billing Dashboard - Ayurgreen Spices & Herbals",
    )

@app.get("/billing", include_in_schema=False)
@app.get("/billing-counter", include_in_schema=False)
async def serve_billing_counter(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(
        request,
        db,
        "billing_counter.html",
        "billing",
        "Billing Counter - Ayurgreen Spices & Herbals",
    )

@app.get("/billing/active-groups", include_in_schema=False)
async def serve_billing_active_groups(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(
        request,
        db,
        "billing_active_groups.html",
        "billing-active-groups",
        "Active Groups - Billing Counter - Ayurgreen Spices & Herbals",
    )

@app.get("/billing/held-bills", include_in_schema=False)
async def serve_billing_held_bills(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(
        request,
        db,
        "billing_held_bills.html",
        "billing-held-bills",
        "Held Bills - Billing Counter - Ayurgreen Spices & Herbals",
    )

@app.get("/billing/sent-to-cash", include_in_schema=False)
async def serve_billing_sent_to_cash(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(
        request,
        db,
        "billing_sent_to_cash.html",
        "billing-sent-to-cash",
        "Sent to Cash - Billing Counter - Ayurgreen Spices & Herbals",
    )

@app.get("/billing/returns", include_in_schema=False)
async def serve_billing_returns(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(
        request,
        db,
        "billing_returns.html",
        "billing-returns",
        "Returns - Billing Counter - Ayurgreen Spices & Herbals",
    )

@app.get("/billing/returns/new", include_in_schema=False)
async def serve_billing_return_new(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(
        request,
        db,
        "billing_return_new.html",
        "billing-returns",
        "New Return Request - Billing Counter - Ayurgreen Spices & Herbals",
    )

@app.get("/billing/returns/submitted", include_in_schema=False)
async def serve_billing_return_submitted(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(
        request,
        db,
        "billing_return_submitted.html",
        "billing-returns",
        "Return Request Submitted - Billing Counter - Ayurgreen Spices & Herbals",
    )

@app.get("/billing/daily-summary", include_in_schema=False)
async def serve_billing_daily_summary(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(
        request,
        db,
        "billing_daily_summary.html",
        "billing-daily-summary",
        "Daily Summary - Billing Counter - Ayurgreen Spices & Herbals",
    )

@app.get("/billing/reports", include_in_schema=False)
async def serve_billing_reports(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(
        request,
        db,
        "billing_reports.html",
        "billing-reports",
        "Reports - Billing Counter - Ayurgreen Spices & Herbals",
    )

@app.get("/billing/reports/export", include_in_schema=False)
async def serve_billing_report_export(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(
        request,
        db,
        "billing_report_export.html",
        "billing-reports",
        "Report Export Ready - Billing Counter - Ayurgreen Spices & Herbals",
    )

@app.get("/billing/bill-history", include_in_schema=False)
async def serve_billing_bill_history(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(
        request,
        db,
        "billing_bill_history.html",
        "billing-bill-history",
        "Bill History - Billing Counter - Ayurgreen Spices & Herbals",
    )

@app.get("/billing/bill-details", include_in_schema=False)
async def serve_billing_bill_details(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(
        request,
        db,
        "billing_bill_details.html",
        "billing-bill-history",
        "Bill Details & Revision History - Billing Counter - Ayurgreen Spices & Herbals",
    )

@app.get("/cash", include_in_schema=False)
@app.get("/cash-counter", include_in_schema=False)
async def serve_cash_counter(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(request, db, "cash_counter.html", "cash-desk", "Cash Counter - Ayurgreen Spices & Herbals")

@app.get("/pending-payments", include_in_schema=False)
async def serve_pending_payments(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(request, db, "pending_payments.html", "pending-payments", "Pending Payments - Ayurgreen Spices & Herbals")

@app.get("/paid-bills", include_in_schema=False)
async def serve_paid_bills(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(request, db, "paid_bills.html", "paid-bills", "Paid Bills - Ayurgreen Spices & Herbals")

@app.get("/receipts", include_in_schema=False)
async def serve_receipts(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(request, db, "receipts.html", "receipts", "Receipts - Ayurgreen Spices & Herbals")

@app.get("/refund-requests", include_in_schema=False)
async def serve_refund_requests(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(request, db, "refund_requests.html", "refund-requests", "Refund Requests - Ayurgreen Spices & Herbals")

@app.get("/daily-closing", include_in_schema=False)
async def serve_daily_closing(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(request, db, "daily_closing.html", "daily-closing", "Daily Closing - Ayurgreen Spices & Herbals")

@app.get("/entry-visits", include_in_schema=False)
async def serve_entry_visits(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(
        request,
        db,
        "entry_visits.html",
        "entry-visits",
        "Entry & Visits - Ayurgreen Spices & Herbals",
    )

@app.get("/entry-visits/new", include_in_schema=False)
async def serve_entry_visit_new(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(
        request,
        db,
        "entry_visit_new.html",
        "entry-visits-new",
        "Record New Arrival - Entry & Visits - Ayurgreen Spices & Herbals",
    )

@app.get("/entry-visits/staff", include_in_schema=False)
async def serve_entry_staff(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(
        request,
        db,
        "entry_staff.html",
        "entry-visits-staff",
        "Entry & Visit Staff - Entry Desk E01 - Ayurgreen Spices & Herbals",
        extra_context={"initial_view": "overview"},
    )

@app.get("/entry-visits/my-visits", include_in_schema=False)
async def serve_entry_my_visits(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(
        request,
        db,
        "entry_staff.html",
        "entry-visits-my-visits",
        "My Visits - Assigned Staff Workspace - Ayurgreen Spices & Herbals",
        extra_context={"initial_view": "workspace"},
    )

@app.get("/assigned-staff", include_in_schema=False)
async def serve_guide_my_visits(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(
        request,
        db,
        "guide_my_visits.html",
        "guide-my-visits",
        "My Visits - Staff Workspace - Ayurgreen Spices & Herbals",
        login_path="/assigned-staff/login",
    )

@app.get("/assigned-staff/garden-tours", include_in_schema=False)
async def serve_guide_garden_tour(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(
        request,
        db,
        "guide_garden_tour.html",
        "guide-garden-tours",
        "Garden Tour - Staff Workspace - Ayurgreen Spices & Herbals",
        login_path="/assigned-staff/login",
    )

@app.get("/assigned-staff/purchase-assistance", include_in_schema=False)
async def serve_guide_purchase_assistance(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(
        request,
        db,
        "guide_purchase_assistance.html",
        "guide-purchase-assistance",
        "Purchase Assistance - Staff Workspace - Ayurgreen Spices & Herbals",
        login_path="/assigned-staff/login",
    )

@app.get("/assigned-staff/order-sent", include_in_schema=False)
async def serve_guide_order_sent(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(
        request,
        db,
        "guide_order_sent.html",
        "guide-my-orders",
        "Order Sent to Billing - Staff Workspace - Ayurgreen Spices & Herbals",
        login_path="/assigned-staff/login",
    )

@app.get("/assigned-staff/my-orders", include_in_schema=False)
async def serve_guide_my_orders(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(
        request,
        db,
        "guide_sections.html",
        "guide-my-orders",
        "My Orders - Staff Workspace - Ayurgreen Spices & Herbals",
        extra_context={"section_mode": "orders"},
        login_path="/assigned-staff/login",
    )

@app.get("/assigned-staff/notifications", include_in_schema=False)
async def serve_guide_notifications(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(
        request,
        db,
        "guide_sections.html",
        "guide-notifications",
        "Notifications - Staff Workspace - Ayurgreen Spices & Herbals",
        extra_context={"section_mode": "notifications"},
        login_path="/assigned-staff/login",
    )

@app.get("/delivery", include_in_schema=False)
@app.get("/delivery/overview", include_in_schema=False)
async def serve_delivery_overview(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(
        request,
        db,
        "delivery_overview.html",
        "delivery-overview",
        "Delivery Overview - Delivery Counter D01 - Ayurgreen Spices & Herbals",
    )

@app.get("/delivery/preparation", include_in_schema=False)
async def serve_delivery_preparation(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(
        request,
        db,
        "delivery_preparation.html",
        "delivery-preparation",
        "Prepare Order - Delivery Counter D01 - Ayurgreen Spices & Herbals",
    )

@app.get("/delivery/ready", include_in_schema=False)
async def serve_delivery_ready(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(
        request,
        db,
        "delivery_ready.html",
        "delivery-ready",
        "Ready for Collection - Delivery Counter D01 - Ayurgreen Spices & Herbals",
    )

@app.get("/delivery/handover", include_in_schema=False)
async def serve_delivery_handover(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(
        request,
        db,
        "delivery_handover.html",
        "delivery-handover",
        "Verify Handover - Delivery Counter D01 - Ayurgreen Spices & Herbals",
    )

@app.get("/delivery/handover/complete", include_in_schema=False)
async def serve_delivery_handover_complete(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(
        request,
        db,
        "delivery_handover_complete.html",
        "delivery-completed",
        "Handover Complete - Delivery Counter D01 - Ayurgreen Spices & Herbals",
    )

@app.get("/delivery/completed", include_in_schema=False)
async def serve_delivery_completed(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(
        request,
        db,
        "delivery_completed.html",
        "delivery-completed",
        "Completed Orders - Delivery Counter D01 - Ayurgreen Spices & Herbals",
    )

@app.get("/delivery/exceptions", include_in_schema=False)
async def serve_delivery_exceptions(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(
        request,
        db,
        "delivery_exceptions.html",
        "delivery-exceptions",
        "Delivery Exceptions - Delivery Counter D01 - Ayurgreen Spices & Herbals",
    )

@app.get("/super-admin/login", include_in_schema=False)
@app.get("/admin/login", include_in_schema=False)
async def serve_super_admin_login(
    request: Request,
    next: str | None = None,
    db: AsyncSession = Depends(get_db)
):
    safe_next = _sanitize_next_url(next, "/super-admin")
    if await get_super_admin_from_cookie(request, db):
        return RedirectResponse(url=safe_next, status_code=302)
    portal = PORTAL_CONFIGS["super_admin"]
    return templates.TemplateResponse(
        request=request,
        name="portal_login.html",
        context={"title": portal["title"], "portal": portal, "next_url": safe_next}
    )

@app.get("/super-admin/logout", include_in_schema=False)
@app.get("/admin/logout", include_in_schema=False)
async def serve_super_admin_logout():
    response = RedirectResponse(url="/super-admin/login", status_code=302)
    response.delete_cookie(key=SUPER_ADMIN_COOKIE_NAME, path="/")
    response.delete_cookie(key=MANAGER_COOKIE_NAME, path="/")
    return response

@app.get("/super-admin", include_in_schema=False)
@app.get("/super-admin/dashboard", include_in_schema=False)
@app.get("/owner-dashboard", include_in_schema=False)
async def serve_super_admin_owner_dashboard(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_super_admin_page(
        request,
        db,
        "owner_dashboard.html",
        "super-admin-dashboard",
        "Owner Dashboard - Ayurgreen Spices & Herbals"
    )

@app.get("/admin/users", include_in_schema=False)
@app.get("/super-admin/users", include_in_schema=False)
async def serve_super_admin_users(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_super_admin_page(
        request,
        db,
        "super_admin_users.html",
        "super-admin-users",
        "User Management - Super Admin - Ayurgreen Spices & Herbals"
    )

@app.get("/super-admin/modules", include_in_schema=False)
async def serve_super_admin_modules(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_super_admin_page(
        request,
        db,
        "super_admin_modules.html",
        "super-admin-modules",
        "All Modules - Super Admin - Ayurgreen Spices & Herbals"
    )

@app.get("/super-admin/stock-valuation", include_in_schema=False)
@app.get("/stock-valuation", include_in_schema=False)
async def serve_super_admin_stock_valuation(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_super_admin_page(
        request,
        db,
        "stock_valuation.html",
        "super-admin-dashboard",
        "Stock Value at Cost - Ayurgreen Spices & Herbals"
    )

@app.get("/super-admin/settings", include_in_schema=False)
async def serve_super_admin_settings(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_super_admin_page(
        request,
        db,
        "super_admin_settings.html",
        "super-admin-settings",
        "GST & Settings - Super Admin - Ayurgreen Spices & Herbals"
    )

@app.get("/super-admin/shareholders", include_in_schema=False)
async def serve_super_admin_shareholders(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_super_admin_page(
        request,
        db,
        "super_admin_shareholders.html",
        "super-admin-shareholders",
        "Shareholders Management - Super Admin - Ayurgreen Spices & Herbals"
    )

@app.get("/shareholder", include_in_schema=False)
@app.get("/shareholder/dashboard", include_in_schema=False)
async def serve_shareholder_dashboard(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(
        request,
        db,
        "shareholder_dashboard.html",
        "shareholder-dashboard",
        "Shareholder Dashboard - Ayurgreen Spices & Herbals"
    )

@app.get("/admin/users/create", include_in_schema=False)
@app.get("/super-admin/create-user", include_in_schema=False)
async def serve_super_admin_create_user(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_super_admin_page(
        request,
        db,
        "super_admin_create_user.html",
        "super-admin-create-user",
        "Create User - Super Admin - Ayurgreen Spices & Herbals"
    )

@app.get("/admin/roles", include_in_schema=False)
@app.get("/super-admin/roles", include_in_schema=False)
@app.get("/super-admin/permissions", include_in_schema=False)
async def serve_super_admin_roles(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_super_admin_page(
        request,
        db,
        "super_admin_permissions.html",
        "super-admin-roles",
        "Roles & Permissions - Super Admin - Ayurgreen Spices & Herbals"
    )

@app.get("/super-admin/entry-visits", include_in_schema=False)
async def serve_super_admin_entry_visits():
    return RedirectResponse(url="/entry-visits", status_code=302)

@app.get("/super-admin/entry-visits/new", include_in_schema=False)
async def serve_super_admin_entry_visit_new():
    return RedirectResponse(url="/entry-visits/new", status_code=302)

@app.get("/products", include_in_schema=False)
async def serve_products(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(request, db, "products.html", "products", "Products - Ayurgreen Spices & Herbals")

@app.get("/suppliers", include_in_schema=False)
async def serve_suppliers(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(request, db, "suppliers.html", "suppliers", "Suppliers - Ayurgreen Spices & Herbals")

@app.get("/purchase-orders", include_in_schema=False)
async def serve_purchase_orders(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(request, db, "purchase_orders.html", "purchase-orders", "Purchase Orders - Ayurgreen Spices & Herbals")

@app.get("/stock-in", include_in_schema=False)
async def serve_stock_in(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(request, db, "stock_in.html", "stock-in", "Stock In - Ayurgreen Spices & Herbals")

@app.get("/stock-out", include_in_schema=False)
async def serve_stock_out(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(request, db, "stock_out.html", "stock-out", "Stock Out & Sales Connection - Ayurgreen Spices & Herbals")

@app.get("/stock-ledger", include_in_schema=False)
async def serve_stock_ledger(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(request, db, "stock_ledger.html", "stock-ledger", "Stock Movement Ledger - Ayurgreen Spices & Herbals")

@app.get("/barcode-labels", include_in_schema=False)
async def serve_barcode_labels(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(request, db, "barcode_labels.html", "barcode-labels", "Barcode Labels & Printing - Ayurgreen Spices & Herbals")

@app.get("/batches-expiry", include_in_schema=False)
async def serve_batches_expiry(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(request, db, "batches_expiry.html", "batches-expiry", "Batches & Expiry - Ayurgreen Spices & Herbals")

@app.get("/returns-damage", include_in_schema=False)
async def serve_returns_damage(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(request, db, "returns_damage.html", "returns-damage", "Returns, Damage & Write-offs - Ayurgreen Spices & Herbals")

@app.get("/stock-audit", include_in_schema=False)
async def serve_stock_audit(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(request, db, "stock_audit.html", "stock-audit", "Physical Stock Audit - Ayurgreen Spices & Herbals")

@app.get("/data-cleanup", include_in_schema=False)
async def serve_data_cleanup(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(request, db, "data_cleanup.html", "data-cleanup", "Data Cleanup & Opening Migration - Ayurgreen Spices & Herbals")

@app.get("/reports", include_in_schema=False)
async def serve_reports(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(request, db, "reports.html", "reports", "Inventory & Purchase Reports - Ayurgreen Spices & Herbals")

@app.get("/accounts", include_in_schema=False)
@app.get("/driver-incentives", include_in_schema=False)
@app.get("/super-admin/driver-incentives", include_in_schema=False)
async def serve_accounts_overview(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(request, db, "accounts_overview.html", "overview", "Driver Incentives · Accounts - Ayurgreen Spices & Herbals")

@app.get("/accounts/ledger", include_in_schema=False)
async def serve_accounts_ledger(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(request, db, "accounts_ledger.html", "ledger", "Driver Ledger · Accounts - Ayurgreen Spices & Herbals")

@app.get("/accounts/payouts", include_in_schema=False)
async def serve_accounts_payouts(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(request, db, "accounts_payouts.html", "payouts", "Payouts · Accounts - Ayurgreen Spices & Herbals")

@app.get("/accounts/history", include_in_schema=False)
async def serve_accounts_history(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(request, db, "accounts_history.html", "history", "Payout History · Accounts - Ayurgreen Spices & Herbals")

@app.get("/accounts/holds", include_in_schema=False)
async def serve_accounts_holds(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(request, db, "accounts_holds.html", "holds", "Adjustments & Holds · Accounts - Ayurgreen Spices & Herbals")

@app.get("/accounts/rules", include_in_schema=False)
async def serve_accounts_rules(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(request, db, "accounts_rules.html", "rules", "Incentive Rules · Accounts - Ayurgreen Spices & Herbals")

@app.get("/my-incentives", include_in_schema=False)
@app.get("/entry-visits/my-incentives", include_in_schema=False)
@app.get("/assigned-staff/my-incentives", include_in_schema=False)
@app.get("/billing/my-incentives", include_in_schema=False)
@app.get("/cash/my-incentives", include_in_schema=False)
@app.get("/delivery/my-incentives", include_in_schema=False)
async def serve_my_incentives(request: Request, db: AsyncSession = Depends(get_db)):
    user = await get_manager_from_cookie(request, db)
    if not user:
        return RedirectResponse(url="/login", status_code=302)
    path = request.url.path
    back_map = {
        "/entry-visits/my-incentives": ("/entry-visits", "Entry & Visits"),
        "/assigned-staff/my-incentives": ("/assigned-staff", "Assigned Staff"),
        "/billing/my-incentives": ("/billing", "Billing Counter"),
        "/cash/my-incentives": ("/cash", "Cash Counter"),
        "/delivery/my-incentives": ("/delivery", "Delivery Counter"),
    }
    back_url, ws_label = back_map.get(path, ("/dashboard", "Dashboard"))
    return await _render_manager_page(
        request,
        db,
        "my_incentives.html",
        "my-incentives",
        "My Incentives - Ayurgreen Spices & Herbals",
        extra_context={"back_url": back_url, "workspace_label": ws_label},
    )

@app.get("/settings", include_in_schema=False)
async def serve_settings(request: Request, db: AsyncSession = Depends(get_db)):
    return await _render_manager_page(request, db, "settings.html", "settings", "Inventory Settings - Ayurgreen Spices & Herbals")

@app.get("/health", tags=["Health"])
async def health_check():
    return {
        "status": "HEALTHY",
        "service": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "timezone": settings.TIMEZONE
    }
