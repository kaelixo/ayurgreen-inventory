from typing import Dict, List, Any, Optional

# Canonical role code <-> UI display label mapping
ROLE_CODE_TO_LABEL: Dict[str, str] = {
    "SUPER_ADMIN": "Super Admin",
    "MANAGER": "Manager",
    "INVENTORY_MANAGER": "Inventory manager",
    "BILLING_STAFF": "Billing staff",
    "CASHIER": "Cashier",
    "DELIVERY_STAFF": "Delivery staff",
    "ENTRY_STAFF": "Entry staff",
    "GUIDE": "Guide",
    "DOCTOR": "Doctor",
    "ACCOUNTS": "Accounts",
    "SHAREHOLDER": "Shareholder",
    "PURCHASE_MANAGER": "Purchase manager",
    "INVENTORY_STAFF": "Inventory staff",
    "BILLING_READER": "Billing reader",
}

LABEL_TO_ROLE_CODE: Dict[str, str] = {
    label.lower(): code for code, label in ROLE_CODE_TO_LABEL.items()
}
for _code in ROLE_CODE_TO_LABEL:
    LABEL_TO_ROLE_CODE[_code.lower()] = _code

ACCESS_SCOPE_MAP: Dict[str, str] = {
    "BILLING_STAFF": "Billing counter",
    "BILLING_READER": "Billing view",
    "CASHIER": "Cash counter",
    "GUIDE": "Assigned visits",
    "INVENTORY_MANAGER": "Stock & purchasing",
    "INVENTORY_STAFF": "Stock operations",
    "PURCHASE_MANAGER": "Purchases & suppliers",
    "DOCTOR": "Own referrals / ledger",
    "ENTRY_STAFF": "Entry & visits",
    "DELIVERY_STAFF": "Delivery & dispatch",
    "ACCOUNTS": "Payouts & ledger",
    "SHAREHOLDER": "Share & income",
    "MANAGER": "Full management",
    "SUPER_ADMIN": "Full access",
}

EXTRA_SESSION_MODULES: List[Dict[str, str]] = [
    {"key": "inventory", "label": "Inventory", "desc": "Overview, products, batches, stock ledger & barcodes"},
    {"key": "purchases", "label": "Purchases & suppliers", "desc": "Suppliers, purchase orders & stock in"},
    {"key": "stock_adjustments", "label": "Stock adjustments", "desc": "Returns, damage, stock audit & data cleanup"},
    {"key": "billing", "label": "Billing counter", "desc": "Billing dashboard & live billing counter"},
    {"key": "cash", "label": "Cash counter", "desc": "Cash desk, pending payments, paid bills, receipts & refunds"},
    {"key": "delivery", "label": "Delivery & dispatch", "desc": "Stock out & order handover"},
    {"key": "incentives", "label": "Incentives", "desc": "Driver, guide & doctor incentives"},
    {"key": "reports", "label": "Reports", "desc": "Department & operational reports"},
    {"key": "settings", "label": "Store settings", "desc": "Store & system configuration"},
]

EXTRA_MODULE_KEY_SET = {m["key"] for m in EXTRA_SESSION_MODULES}
EXTRA_MODULE_LABELS: Dict[str, str] = {m["key"]: m["label"] for m in EXTRA_SESSION_MODULES}

DEFAULT_ROLE_MATRICES: Dict[str, List[Dict[str, str]]] = {
    "INVENTORY_MANAGER": [
        {"module": "Inventory", "view": "Allowed", "createEdit": "Allowed", "approve": "Not allowed", "export": "Allowed"},
        {"module": "Purchases & suppliers", "view": "Allowed", "createEdit": "Allowed", "approve": "Not allowed", "export": "Allowed"},
        {"module": "Stock adjustments", "view": "Allowed", "createEdit": "Request only", "approve": "Not allowed", "export": "Allowed"},
        {"module": "Billing & cash", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Driver / guide / doctor incentives", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Users & permissions", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Reports", "view": "Inventory only", "createEdit": "Not applicable", "approve": "Not applicable", "export": "Inventory only"},
    ],
    "BILLING_STAFF": [
        {"module": "Inventory", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Purchases & suppliers", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Stock adjustments", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Billing & cash", "view": "Allowed", "createEdit": "Allowed", "approve": "Not allowed", "export": "Allowed"},
        {"module": "Driver / guide / doctor incentives", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Users & permissions", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Reports", "view": "Billing only", "createEdit": "Not applicable", "approve": "Not applicable", "export": "Billing only"},
    ],
    "CASHIER": [
        {"module": "Inventory", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Purchases & suppliers", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Stock adjustments", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Billing & cash", "view": "Allowed", "createEdit": "Allowed", "approve": "Allowed", "export": "Allowed"},
        {"module": "Driver / guide / doctor incentives", "view": "Allowed", "createEdit": "Allowed", "approve": "Not allowed", "export": "Allowed"},
        {"module": "Users & permissions", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Reports", "view": "Counter only", "createEdit": "Not applicable", "approve": "Not applicable", "export": "Counter only"},
    ],
    "GUIDE": [
        {"module": "Inventory", "view": "Allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Purchases & suppliers", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Stock adjustments", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Billing & cash", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Driver / guide / doctor incentives", "view": "Own visits", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Users & permissions", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Reports", "view": "Assigned visits", "createEdit": "Not applicable", "approve": "Not applicable", "export": "Not allowed"},
    ],
    "DOCTOR": [
        {"module": "Inventory", "view": "Allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Purchases & suppliers", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Stock adjustments", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Billing & cash", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Driver / guide / doctor incentives", "view": "Own referrals", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Allowed"},
        {"module": "Users & permissions", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Reports", "view": "Own ledger", "createEdit": "Not applicable", "approve": "Not applicable", "export": "Allowed"},
    ],
    "ENTRY_STAFF": [
        {"module": "Inventory", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Purchases & suppliers", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Stock adjustments", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Billing & cash", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Driver / guide / doctor incentives", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Users & permissions", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Reports", "view": "Entry & visits", "createEdit": "Allowed", "approve": "Not allowed", "export": "Allowed"},
    ],
    "DELIVERY_STAFF": [
        {"module": "Inventory", "view": "Allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Purchases & suppliers", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Stock adjustments", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Billing & cash", "view": "View only", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Driver / guide / doctor incentives", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Users & permissions", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Reports", "view": "Dispatch only", "createEdit": "Allowed", "approve": "Not allowed", "export": "Allowed"},
    ],
    "ACCOUNTS": [
        {"module": "Inventory", "view": "Allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Allowed"},
        {"module": "Purchases & suppliers", "view": "Allowed", "createEdit": "Allowed", "approve": "Allowed", "export": "Allowed"},
        {"module": "Stock adjustments", "view": "Allowed", "createEdit": "Not allowed", "approve": "Allowed", "export": "Allowed"},
        {"module": "Billing & cash", "view": "Allowed", "createEdit": "Not allowed", "approve": "Allowed", "export": "Allowed"},
        {"module": "Driver / guide / doctor incentives", "view": "Allowed", "createEdit": "Allowed", "approve": "Allowed", "export": "Allowed"},
        {"module": "Users & permissions", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Reports", "view": "Full financials", "createEdit": "Not applicable", "approve": "Allowed", "export": "Allowed"},
    ],
    "MANAGER": [
        {"module": "Inventory", "view": "Allowed", "createEdit": "Allowed", "approve": "Allowed", "export": "Allowed"},
        {"module": "Purchases & suppliers", "view": "Allowed", "createEdit": "Allowed", "approve": "Allowed", "export": "Allowed"},
        {"module": "Stock adjustments", "view": "Allowed", "createEdit": "Allowed", "approve": "Allowed", "export": "Allowed"},
        {"module": "Billing & cash", "view": "Allowed", "createEdit": "Allowed", "approve": "Allowed", "export": "Allowed"},
        {"module": "Driver / guide / doctor incentives", "view": "Allowed", "createEdit": "Allowed", "approve": "Allowed", "export": "Allowed"},
        {"module": "Users & permissions", "view": "Allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Allowed"},
        {"module": "Reports", "view": "Full store", "createEdit": "Not applicable", "approve": "Allowed", "export": "Allowed"},
    ],
    "SUPER_ADMIN": [
        {"module": "Inventory", "view": "Allowed", "createEdit": "Allowed", "approve": "Allowed", "export": "Allowed"},
        {"module": "Purchases & suppliers", "view": "Allowed", "createEdit": "Allowed", "approve": "Allowed", "export": "Allowed"},
        {"module": "Stock adjustments", "view": "Allowed", "createEdit": "Allowed", "approve": "Allowed", "export": "Allowed"},
        {"module": "Billing & cash", "view": "Allowed", "createEdit": "Allowed", "approve": "Allowed", "export": "Allowed"},
        {"module": "Driver / guide / doctor incentives", "view": "Allowed", "createEdit": "Allowed", "approve": "Allowed", "export": "Allowed"},
        {"module": "Users & permissions", "view": "Allowed", "createEdit": "Allowed", "approve": "Allowed", "export": "Allowed"},
        {"module": "Reports", "view": "Full store", "createEdit": "Allowed", "approve": "Allowed", "export": "Allowed"},
    ],
    "PURCHASE_MANAGER": [
        {"module": "Inventory", "view": "Allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Purchases & suppliers", "view": "Allowed", "createEdit": "Allowed", "approve": "Allowed", "export": "Allowed"},
        {"module": "Stock adjustments", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Billing & cash", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Driver / guide / doctor incentives", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Users & permissions", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Reports", "view": "Purchases only", "createEdit": "Not applicable", "approve": "Not applicable", "export": "Purchases only"},
    ],
    "INVENTORY_STAFF": [
        {"module": "Inventory", "view": "Allowed", "createEdit": "Allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Purchases & suppliers", "view": "Allowed", "createEdit": "Allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Stock adjustments", "view": "Allowed", "createEdit": "Request only", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Billing & cash", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Driver / guide / doctor incentives", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Users & permissions", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Reports", "view": "Not allowed", "createEdit": "Not applicable", "approve": "Not applicable", "export": "Not allowed"},
    ],
    "BILLING_READER": [
        {"module": "Inventory", "view": "Allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Purchases & suppliers", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Stock adjustments", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Billing & cash", "view": "View only", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Driver / guide / doctor incentives", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Users & permissions", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Reports", "view": "Billing only", "createEdit": "Not applicable", "approve": "Not applicable", "export": "Not allowed"},
    ],
    "SHAREHOLDER": [
        {"module": "Inventory", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Purchases & suppliers", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Stock adjustments", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Billing", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Cash counter", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Delivery", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Incentives & accounts", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Users & roles", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
        {"module": "Reports", "view": "Not allowed", "createEdit": "Not allowed", "approve": "Not allowed", "export": "Not allowed"},
    ],
}


def normalize_role_code(role_name_or_label: str) -> str:
    """Normalize a display label ('Billing staff') or code ('BILLING_STAFF') to canonical code."""
    key = (role_name_or_label or "").strip().lower()
    if key in LABEL_TO_ROLE_CODE:
        return LABEL_TO_ROLE_CODE[key]
    return role_name_or_label.strip().upper().replace(" ", "_")


def get_role_display_name(role_code: str) -> str:
    """Return human-readable label for a role code."""
    code = normalize_role_code(role_code)
    return ROLE_CODE_TO_LABEL.get(code, role_code.replace("_", " ").title())


def get_access_scope_label(role_code: str, extra_modules: Optional[List[str]] = None) -> str:
    """Return short access-scope subtitle shown in user management."""
    code = normalize_role_code(role_code)
    base = ACCESS_SCOPE_MAP.get(code, "Standard access")
    extras = [EXTRA_MODULE_LABELS[k] for k in (extra_modules or []) if k in EXTRA_MODULE_LABELS]
    if not extras:
        return base
    return f"{base} + {', '.join(extras)}"


def get_primary_role_code(user: Any) -> str:
    """Return the highest-priority role code assigned to a user."""
    roles = [normalize_role_code(r.name) for r in (getattr(user, "roles", None) or [])]
    priority = [
        "SUPER_ADMIN",
        "MANAGER",
        "ACCOUNTS",
        "INVENTORY_MANAGER",
        "PURCHASE_MANAGER",
        "CASHIER",
        "BILLING_STAFF",
        "INVENTORY_STAFF",
        "DELIVERY_STAFF",
        "ENTRY_STAFF",
        "GUIDE",
        "DOCTOR",
        "SHAREHOLDER",
        "BILLING_READER",
    ]
    for code in priority:
        if code in roles:
            return code
    return roles[0] if roles else "BILLING_READER"


def _is_permitted_value(val: Optional[str]) -> bool:
    return bool(val) and val not in ("Not allowed", "Not applicable")


def _module_row(matrix_rows: List[Dict[str, str]], module_name: str) -> Dict[str, str]:
    for row in matrix_rows:
        if row.get("module") == module_name:
            return row
    return {}


BILLING_PATHS = {
    "/billing",
    "/billing-counter",
    "/billing/dashboard",
    "/billing/active-groups",
    "/billing/held-bills",
    "/billing/sent-to-cash",
    "/billing/returns",
    "/billing/returns/new",
    "/billing/returns/submitted",
    "/billing/daily-summary",
    "/billing/reports",
    "/billing/reports/export",
    "/billing/bill-history",
    "/billing/bill-details",
}

DELIVERY_PATHS = {
    "/delivery",
    "/delivery/overview",
    "/delivery/preparation",
    "/delivery/ready",
    "/delivery/handover",
    "/delivery/handover/complete",
    "/delivery/completed",
    "/delivery/exceptions",
}

def _path_extra_module_key(clean_path: str) -> Optional[str]:
    """Map a workspace route path to its per-user extra session module key."""
    if clean_path in BILLING_PATHS:
        return "billing"
    if clean_path in ("/cash", "/cash-counter", "/pending-payments", "/paid-bills", "/receipts", "/refund-requests", "/daily-closing"):
        return "cash"
    if clean_path in ("/overview", "/inventory", "/products", "/batches-expiry", "/stock-ledger", "/barcode-labels"):
        return "inventory"
    if clean_path in ("/suppliers", "/purchase-orders", "/stock-in"):
        return "purchases"
    if clean_path in ("/returns-damage", "/stock-audit", "/data-cleanup"):
        return "stock_adjustments"
    if clean_path == "/stock-out" or clean_path in DELIVERY_PATHS:
        return "delivery"
    if clean_path == "/reports":
        return "reports"
    if clean_path == "/settings":
        return "settings"
    if clean_path == "/driver-incentives" or clean_path == "/accounts" or clean_path.startswith("/accounts/"):
        return "incentives"
    return None


def can_access_path(
    role_code: str,
    matrix_rows: List[Dict[str, str]],
    path: str,
    extra_modules: Optional[List[str]] = None,
) -> bool:
    """Determine whether a role + permission matrix + per-user extra modules grants access to a route."""
    code = normalize_role_code(role_code)
    if code in ("SUPER_ADMIN", "MANAGER"):
        return True

    clean = path.split("?")[0].rstrip("/") or "/"
    if clean in ("/", "/dashboard"):
        return True

    # Check per-user extra session overrides before falling back to role matrix
    extra_key = _path_extra_module_key(clean)
    if extra_key and extra_modules and extra_key in extra_modules:
        return True

    inv = _module_row(matrix_rows, "Inventory")
    pur = _module_row(matrix_rows, "Purchases & suppliers")
    adj = _module_row(matrix_rows, "Stock adjustments")
    bil = _module_row(matrix_rows, "Billing & cash")
    inc = _module_row(matrix_rows, "Driver / guide / doctor incentives")
    usr = _module_row(matrix_rows, "Users & permissions")
    rep = _module_row(matrix_rows, "Reports")

    # Super Admin routes
    if clean.startswith("/super-admin") or clean.startswith("/admin"):
        return _is_permitted_value(usr.get("view"))

    # Billing Counter & Billing Dashboard (Billing staff, Cashier with billing view, Manager, Super Admin)
    if clean in BILLING_PATHS:
        if code == "CASHIER":
            return _is_permitted_value(bil.get("view"))
        return _is_permitted_value(bil.get("view")) and code in ("BILLING_STAFF", "BILLING_READER", "ACCOUNTS")

    # Cash Counter, Pending Payments, Paid Bills, Receipts, Refund Requests, Daily Closing
    if clean in ("/cash", "/cash-counter", "/pending-payments", "/paid-bills", "/receipts", "/refund-requests", "/daily-closing"):
        if code in ("BILLING_STAFF", "BILLING_READER", "DELIVERY_STAFF"):
            return _is_permitted_value(bil.get("approve"))
        return _is_permitted_value(bil.get("view"))

    # Inventory View Pages
    if clean in ("/overview", "/inventory", "/products", "/batches-expiry", "/stock-ledger", "/barcode-labels"):
        return _is_permitted_value(inv.get("view"))

    # Purchases & Suppliers
    if clean in ("/suppliers", "/purchase-orders", "/stock-in"):
        return _is_permitted_value(pur.get("view"))

    # Stock Adjustments & Audit
    if clean in ("/returns-damage", "/stock-audit", "/data-cleanup"):
        return _is_permitted_value(adj.get("view"))

    # Delivery / Dispatch & Delivery Counter D01
    if clean in DELIVERY_PATHS:
        if code == "DELIVERY_STAFF":
            return True
        return _is_permitted_value(inv.get("createEdit")) and _is_permitted_value(adj.get("view"))

    if clean == "/stock-out":
        if code == "DELIVERY_STAFF":
            return True
        return _is_permitted_value(inv.get("createEdit")) or _is_permitted_value(adj.get("view"))

    # Reports
    if clean == "/reports":
        return _is_permitted_value(rep.get("view"))

    # Settings
    if clean == "/settings":
        return _is_permitted_value(usr.get("view"))

    # Virtual dashboard sidebar sections
    if clean in ("/entry-visits", "/entry-visits/new", "/entry-visits/staff", "/entry-visits/my-visits"):
        return code == "ENTRY_STAFF"
    if clean in ("/assigned-staff", "/assigned-staff/garden-tours", "/assigned-staff/purchase-assistance", "/assigned-staff/order-sent", "/assigned-staff/my-orders", "/assigned-staff/notifications"):
        return code == "GUIDE"
    if clean == "/driver-incentives" or clean == "/accounts" or clean.startswith("/accounts/"):
        return inc.get("view") == "Allowed"
    if clean == "/my-incentives" or clean.endswith("/my-incentives"):
        return True
    if clean == "/shareholder" or clean.startswith("/shareholder/"):
        return code in ("SHAREHOLDER", "SUPER_ADMIN")

    return False


def get_permitted_sessions(
    role_code: str,
    matrix_rows: List[Dict[str, str]],
    extra_modules: Optional[List[str]] = None,
) -> List[Dict[str, str]]:
    """Return quick-launch cards for the sessions accessible to the current user."""
    sessions: List[Dict[str, str]] = []
    candidates = [
        ("/entry-visits", "Entry & Visits", "Welcome arriving groups, link drivers & assign staff", "fa-user-plus"),
        ("/assigned-staff", "Assigned Staff & Guides", "Manage assigned group tours, purchase assistance & orders", "fa-person-chalkboard"),
        ("/billing/dashboard", "Billing Dashboard", "Track counter KPIs, ready orders, held bills & cash queue", "fa-chart-pie"),
        ("/billing", "Billing Counter", "Create bills, scan barcodes & send to cash", "fa-cart-shopping"),
        ("/cash", "Cash Counter", "Settle pending bills, receipts & daily closing", "fa-cash-register"),
        ("/pending-payments", "Pending Payments", "Review bills awaiting cash/UPI/card payment", "fa-clock"),
        ("/paid-bills", "Paid Bills & Payouts", "Inspect completed bills and incentives", "fa-circle-check"),
        ("/accounts", "Accounts & Driver Incentives", "Review earned incentives, driver ledger & payouts", "fa-wallet"),
        ("/my-incentives", "My Incentives", "View your role incentive rate, earned credits & payouts", "fa-award"),
        ("/overview", "Inventory Control Centre", "Browse stock overview & product catalogue", "fa-boxes-stacked"),
        ("/products", "Products & Pricing", "View product master, SKUs and active prices", "fa-tags"),
        ("/purchase-orders", "Purchases & Suppliers", "Manage purchase orders and vendor intake", "fa-file-invoice"),
        ("/delivery", "Delivery Counter", "Prepare paid orders, verify items & confirm customer handover", "fa-box-open"),
        ("/stock-out", "Delivery & Dispatch", "Hand over and dispatch confirmed orders", "fa-truck-fast"),
        ("/reports", "Role Reports", "View reports scoped to your department", "fa-chart-column"),
        ("/super-admin", "Super Admin Console", "Manage staff accounts and role permissions", "fa-shield-halved"),
    ]
    for path, title, desc, icon in candidates:
        if can_access_path(role_code, matrix_rows, path, extra_modules):
            sessions.append({"href": path, "title": title, "desc": desc, "icon": icon})
    return sessions


def get_role_home_url(
    role_code: str,
    matrix_rows: List[Dict[str, str]],
    extra_modules: Optional[List[str]] = None,
) -> str:
    """Return the primary permitted home URL for the signed-in role."""
    code = normalize_role_code(role_code)
    preferred = {
        "SUPER_ADMIN": "/super-admin",
        "MANAGER": "/dashboard",
        "ACCOUNTS": "/accounts",
        "SHAREHOLDER": "/shareholder",
        "ENTRY_STAFF": "/entry-visits",
        "GUIDE": "/assigned-staff",
        "BILLING_STAFF": "/billing",
        "CASHIER": "/cash",
        "DELIVERY_STAFF": "/delivery",
        "INVENTORY_MANAGER": "/overview",
    }
    target = preferred.get(code, "/dashboard")
    if can_access_path(code, matrix_rows, target, extra_modules):
        return target
    sessions = get_permitted_sessions(code, matrix_rows, extra_modules)
    if sessions:
        return sessions[0]["href"]
    return "/dashboard"
