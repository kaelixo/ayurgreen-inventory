from app.core.clock import local_today
import io
import re
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException, status
from pypdf import PdfReader
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit import AuditHistory
from app.models.batch import BarcodeMap, Batch, PriceVersion
from app.models.category import Category
from app.models.product import Product
from app.models.unit import UnitMaster
from app.services.duplicate_detector import normalize_text
from app.services.ledger_service import post_stock_movement


def _clean_decimal(val: Any, default: str = "0") -> Decimal:
    if val is None:
        return Decimal(default)
    s = str(val).strip()
    s = re.sub(r"[₹$,\s]", "", s)
    if not s:
        return Decimal(default)
    try:
        return Decimal(s)
    except InvalidOperation:
        return Decimal(default)


def _parse_pack_and_unit(raw: str) -> Tuple[Decimal, str]:
    s = (raw or "").strip()
    m = re.match(r"^(\d+(?:\.\d+)?)\s*([a-zA-Z]+)?$", s)
    if m:
        qty = _clean_decimal(m.group(1), "1")
        unit = (m.group(2) or "PACK").upper()
        return (qty if qty > 0 else Decimal("1"), unit)
    return Decimal("100"), "G"


def _parse_date_opt(raw: Any) -> Optional[date]:
    if not raw:
        return None
    s = str(raw).strip()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d", "%d %b %Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _split_row_cells(line: str) -> List[str]:
    if "|" in line:
        return [c.strip() for c in line.strip("|").split("|")]
    if "\t" in line:
        return [c.strip() for c in line.split("\t")]
    # Comma-separated only if there are at least 2 commas and not inside numbers
    if line.count(",") >= 2:
        return [c.strip() for c in line.split(",")]
    # Multi-space columns (2+ spaces)
    parts = [c.strip() for c in re.split(r"\s{2,}", line.strip()) if c.strip()]
    return parts


def _detect_column_map(headers: List[str]) -> Optional[Dict[str, int]]:
    col_map: Dict[str, int] = {}
    for idx, h in enumerate(headers):
        hl = re.sub(r"[^a-z0-9]+", " ", h.lower()).strip()
        if not hl:
            continue
        if any(k in hl for k in ("sku", "item code", "prod code", "product code")):
            col_map.setdefault("sku", idx)
        elif any(k in hl for k in ("product name", "item name", "name", "product", "description", "title")):
            col_map.setdefault("name", idx)
        elif any(k in hl for k in ("category", "cat", "group")):
            col_map.setdefault("category", idx)
        elif any(k in hl for k in ("pack", "size", "net weight", "weight", "volume")):
            col_map.setdefault("pack", idx)
        elif hl in ("unit", "uom", "stock unit"):
            col_map.setdefault("unit", idx)
        elif any(k in hl for k in ("barcode", "ean", "upc", "gtin", "scan code")):
            col_map.setdefault("barcode", idx)
        elif any(k in hl for k in ("stock", "qty", "quantity", "on hand", "opening", "balance")):
            col_map.setdefault("stock_qty", idx)
        elif any(k in hl for k in ("cost", "purchase", "buy price")):
            col_map.setdefault("purchase_cost", idx)
        elif "mrp" in hl:
            col_map.setdefault("mrp", idx)
        elif any(k in hl for k in ("selling", "sale price", "rate", "price")):
            col_map.setdefault("selling_price", idx)
        elif "batch" in hl:
            col_map.setdefault("batch_code", idx)
        elif "exp" in hl:
            col_map.setdefault("expiry_date", idx)
    if "name" in col_map or ("sku" in col_map and len(col_map) >= 2):
        return col_map
    return None


def _extract_kv_blocks(lines: List[str]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    current: Dict[str, Any] = {}
    kv_re = re.compile(
        r"^(sku|product\s*name|name|product|category|pack(?:\s*size)?|unit|barcode|ean|stock(?:\s*qty)?|qty|quantity|on\s*hand|purchase\s*cost|cost|mrp|selling\s*price|price|batch(?:\s*code)?|expiry(?:\s*date)?)\s*[:=-]\s*(.+)$",
        re.IGNORECASE,
    )
    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            if current.get("name"):
                rows.append(current)
                current = {}
            continue
        m = kv_re.match(line)
        if not m:
            continue
        k = re.sub(r"\s+", " ", m.group(1).lower())
        v = m.group(2).strip()
        if k in ("name", "product", "product name"):
            if current.get("name"):
                rows.append(current)
                current = {}
            current["name"] = v
        elif k == "sku":
            if current.get("sku") and current.get("name"):
                rows.append(current)
                current = {}
            current["sku"] = v
        elif k == "category":
            current["category"] = v
        elif k.startswith("pack"):
            ps, pu = _parse_pack_and_unit(v)
            current["pack_size"] = str(ps)
            current["unit"] = pu
        elif k == "unit":
            current["unit"] = v.upper()
        elif k in ("barcode", "ean"):
            current["barcode"] = v
        elif k in ("stock", "stock qty", "qty", "quantity", "on hand"):
            current["stock_qty"] = str(_clean_decimal(v, "0"))
        elif k in ("cost", "purchase cost"):
            current["purchase_cost"] = str(_clean_decimal(v, "0"))
        elif k == "mrp":
            current["mrp"] = str(_clean_decimal(v, "0"))
        elif k in ("price", "selling price"):
            current["selling_price"] = str(_clean_decimal(v, "0"))
        elif k.startswith("batch"):
            current["batch_code"] = v
        elif k.startswith("expiry"):
            current["expiry_date"] = v
    if current.get("name"):
        rows.append(current)
    return rows


def _make_sku(name: str, index: int) -> str:
    slug = re.sub(r"[^A-Z0-9]+", "", name.upper())[:6] or "ITEM"
    return f"AG-{slug}-{index:03d}"


async def parse_products_pdf(
    db: AsyncSession,
    pdf_bytes: bytes,
    filename: str,
) -> Dict[str, Any]:
    if not pdf_bytes:
        raise HTTPException(status_code=400, detail="Uploaded PDF file is empty.")

    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not read PDF file: {exc}")

    all_lines: List[str] = []
    for page in reader.pages:
        txt = page.extract_text() or ""
        for ln in txt.splitlines():
            if ln.strip():
                all_lines.append(ln.strip())

    parsed_rows: List[Dict[str, Any]] = []
    warnings: List[str] = []

    if not all_lines:
        warnings.append("No selectable text was found in this PDF (it may be a scanned image PDF).")
        return {
            "filename": filename,
            "pages": len(reader.pages),
            "raw_line_count": 0,
            "rows": [],
            "warnings": warnings,
        }

    # Try tabular parsing with header detection first
    col_map: Optional[Dict[str, int]] = None
    for line in all_lines:
        cells = _split_row_cells(line)
        if len(cells) >= 2 and col_map is None:
            detected = _detect_column_map(cells)
            if detected:
                col_map = detected
                continue

        if col_map and len(cells) >= 2:
            # Skip repeated page headers
            if _detect_column_map(cells):
                continue

            def cell(key: str) -> str:
                idx = col_map.get(key)
                if idx is None or idx >= len(cells):
                    return ""
                return cells[idx].strip()

            name = cell("name")
            sku = cell("sku")
            if not name and not sku:
                continue
            if not name:
                name = sku

            pack_raw = cell("pack")
            pack_size, parsed_unit = _parse_pack_and_unit(pack_raw) if pack_raw else (Decimal("100"), "G")
            unit = (cell("unit") or parsed_unit or "G").upper()
            barcode = re.sub(r"\s+", "", cell("barcode"))
            stock_qty = _clean_decimal(cell("stock_qty"), "0")
            purchase_cost = _clean_decimal(cell("purchase_cost"), "0")
            mrp = _clean_decimal(cell("mrp"), "0")
            selling_price = _clean_decimal(cell("selling_price"), "0")
            if mrp == 0 and selling_price > 0:
                mrp = selling_price
            if selling_price == 0 and mrp > 0:
                selling_price = mrp

            parsed_rows.append({
                "sku": sku.upper() if sku else _make_sku(name, len(parsed_rows) + 1),
                "name": name,
                "category": cell("category") or "General",
                "pack_size": float(pack_size),
                "unit": unit,
                "barcode": barcode,
                "stock_qty": float(stock_qty),
                "purchase_cost": float(purchase_cost),
                "mrp": float(mrp),
                "selling_price": float(selling_price),
                "batch_code": cell("batch_code"),
                "expiry_date": cell("expiry_date"),
            })

    # Fallback 1: Key-value blocks
    if not parsed_rows:
        kv_rows = _extract_kv_blocks(all_lines)
        for item in kv_rows:
            name = item.get("name", "").strip()
            if not name:
                continue
            mrp = _clean_decimal(item.get("mrp"), "0")
            selling = _clean_decimal(item.get("selling_price"), "0")
            if mrp == 0 and selling > 0:
                mrp = selling
            if selling == 0 and mrp > 0:
                selling = mrp
            parsed_rows.append({
                "sku": (item.get("sku") or _make_sku(name, len(parsed_rows) + 1)).upper(),
                "name": name,
                "category": item.get("category") or "General",
                "pack_size": float(_clean_decimal(item.get("pack_size"), "100")),
                "unit": (item.get("unit") or "G").upper(),
                "barcode": re.sub(r"\s+", "", item.get("barcode") or ""),
                "stock_qty": float(_clean_decimal(item.get("stock_qty"), "0")),
                "purchase_cost": float(_clean_decimal(item.get("purchase_cost"), "0")),
                "mrp": float(mrp),
                "selling_price": float(selling),
                "batch_code": item.get("batch_code") or "",
                "expiry_date": item.get("expiry_date") or "",
            })

    # Fallback 2: Delimited rows without a header (SKU | Name | Category | Pack | Barcode | Stock | Price)
    if not parsed_rows:
        for line in all_lines:
            cells = _split_row_cells(line)
            if len(cells) < 2:
                continue
            # Ignore obvious title/footer lines
            if len(cells) == 2 and all(len(c.split()) > 5 for c in cells):
                continue
            sku = cells[0].strip().upper() if re.match(r"^[A-Za-z0-9_-]{3,30}$", cells[0].strip()) else ""
            idx_offset = 1 if sku else 0
            name = cells[idx_offset] if idx_offset < len(cells) else ""
            if not name:
                continue
            category = cells[idx_offset + 1] if idx_offset + 1 < len(cells) else "General"
            pack_raw = cells[idx_offset + 2] if idx_offset + 2 < len(cells) else "100 g"
            pack_size, unit = _parse_pack_and_unit(pack_raw)
            barcode = re.sub(r"\s+", "", cells[idx_offset + 3]) if idx_offset + 3 < len(cells) else ""
            stock_qty = _clean_decimal(cells[idx_offset + 4], "0") if idx_offset + 4 < len(cells) else Decimal("0")
            selling_price = _clean_decimal(cells[idx_offset + 5], "0") if idx_offset + 5 < len(cells) else Decimal("0")
            parsed_rows.append({
                "sku": sku or _make_sku(name, len(parsed_rows) + 1),
                "name": name,
                "category": category or "General",
                "pack_size": float(pack_size),
                "unit": unit,
                "barcode": barcode,
                "stock_qty": float(stock_qty),
                "purchase_cost": 0.0,
                "mrp": float(selling_price),
                "selling_price": float(selling_price),
                "batch_code": "",
                "expiry_date": "",
            })

    if not parsed_rows:
        warnings.append(
            "Could not detect structured product rows. Use columns like: SKU | Product Name | Category | Pack | Barcode | Stock | Cost | Selling Price."
        )

    # Annotate existing SKUs / barcodes
    existing_products = (await db.execute(select(Product))).scalars().all()
    sku_map = {p.sku.upper(): p for p in existing_products}
    existing_barcodes = {
        b.barcode: b
        for b in (await db.execute(select(BarcodeMap).where(BarcodeMap.is_active == True))).scalars().all()
    }

    for r in parsed_rows:
        r["exists_in_db"] = r["sku"].upper() in sku_map
        r["barcode_exists"] = bool(r["barcode"] and r["barcode"] in existing_barcodes)

    return {
        "filename": filename,
        "pages": len(reader.pages),
        "raw_line_count": len(all_lines),
        "rows": parsed_rows,
        "warnings": warnings,
    }


async def commit_pdf_import(
    db: AsyncSession,
    rows: List[Dict[str, Any]],
    user_id: uuid.UUID,
) -> Dict[str, Any]:
    if not rows:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No rows provided to import.")

    units = (await db.execute(select(UnitMaster))).scalars().all()
    unit_by_code = {u.code.upper(): u for u in units}
    default_net_unit = unit_by_code.get("G") or unit_by_code.get("PACK") or (units[0] if units else None)
    default_stock_unit = unit_by_code.get("PACK") or unit_by_code.get("PCS") or default_net_unit
    if not default_net_unit or not default_stock_unit:
        raise HTTPException(status_code=500, detail="Unit master records are missing.")

    categories = (await db.execute(select(Category))).scalars().all()
    cat_by_code = {c.code.upper(): c for c in categories}
    cat_by_norm = {normalize_text(c.display_name): c for c in categories}

    created_products = 0
    updated_products = 0
    batches_created = 0
    barcodes_linked = 0
    stock_units_added = Decimal("0")
    errors: List[str] = []

    for idx, row in enumerate(rows, start=1):
        name = str(row.get("name") or "").strip()
        if not name:
            errors.append(f"Row {idx}: skipped (empty product name).")
            continue

        raw_sku = str(row.get("sku") or "").strip().upper()
        sku = raw_sku or _make_sku(name, idx)

        # Resolve or create Category
        cat_input = str(row.get("category") or "General").strip()
        cat = cat_by_code.get(cat_input.upper()) or cat_by_norm.get(normalize_text(cat_input))
        if not cat:
            cat_code = f"C{len(cat_by_code) + 1:02d}"
            while cat_code in cat_by_code:
                cat_code = f"C{uuid.uuid4().hex[:4].upper()}"
            cat = Category(
                code=cat_code,
                display_name=cat_input[:100],
                normalized_name=normalize_text(cat_input),
                is_active=True,
                created_by=user_id,
            )
            db.add(cat)
            await db.flush()
            cat_by_code[cat.code.upper()] = cat
            cat_by_norm[cat.normalized_name] = cat

        # Resolve Units
        unit_code = str(row.get("unit") or "G").strip().upper()
        unit_alias = {"GM": "G", "GRAM": "G", "GRAMS": "G", "KGS": "KG", "PC": "PCS", "PACKS": "PACK"}.get(unit_code, unit_code)
        net_unit = unit_by_code.get(unit_alias, default_net_unit)
        stock_unit = unit_by_code.get(unit_alias, default_stock_unit) if unit_alias in ("PACK", "CARTON", "PCS") else default_stock_unit

        pack_size = _clean_decimal(row.get("pack_size"), "100")
        if pack_size <= 0:
            pack_size = Decimal("100")

        prod = (await db.execute(select(Product).where(Product.sku == sku))).scalar_one_or_none()
        if prod:
            updated_products += 1
        else:
            prod = Product(
                sku=sku,
                name=name[:150],
                normalized_name=normalize_text(name[:150]),
                category_id=cat.id,
                pack_size=pack_size,
                net_content_unit_id=net_unit.id,
                stock_unit_id=stock_unit.id,
                is_active=True,
                is_batch_tracked=True,
                is_expiry_tracked=True,
                duplicate_review_status="APPROVED",
            )
            db.add(prod)
            await db.flush()
            created_products += 1

        stock_qty = _clean_decimal(row.get("stock_qty"), "0")
        purchase_cost = _clean_decimal(row.get("purchase_cost"), "0")
        mrp = _clean_decimal(row.get("mrp"), "0")
        selling_price = _clean_decimal(row.get("selling_price"), "0")
        if mrp == 0 and selling_price > 0:
            mrp = selling_price
        if selling_price == 0 and mrp > 0:
            selling_price = mrp

        batch: Optional[Batch] = None
        if stock_qty > 0 or selling_price > 0 or mrp > 0 or purchase_cost > 0 or row.get("batch_code"):
            raw_bcode = str(row.get("batch_code") or "").strip().upper()
            batch_code = raw_bcode or f"BATCH-IMP-{sku}-{uuid.uuid4().hex[:4].upper()}"
            existing_batch = (await db.execute(select(Batch).where(Batch.batch_code == batch_code))).scalar_one_or_none()
            if existing_batch:
                batch_code = f"{batch_code}-{uuid.uuid4().hex[:4].upper()}"

            batch = Batch(
                batch_code=batch_code[:50],
                product_id=prod.id,
                expiry_date=_parse_date_opt(row.get("expiry_date")),
                received_quantity=stock_qty if stock_qty > 0 else Decimal("0.0000"),
                status="ACTIVE",
                notes="Imported via Product Master PDF Import",
                created_by=user_id,
            )
            db.add(batch)
            await db.flush()
            batches_created += 1

            pver = PriceVersion(
                batch_id=batch.id,
                version_number=1,
                purchase_cost=purchase_cost,
                mrp=mrp,
                selling_price=selling_price,
                tax_rate_percent=Decimal("5.00"),
                tax_inclusive=True,
                status="APPROVED",
                approved_by=user_id,
                effective_from=local_today().isoformat(),
            )
            db.add(pver)
            await db.flush()

            if stock_qty > 0:
                await post_stock_movement(
                    db,
                    idempotency_key=f"PDF-IMP-{prod.id}-{batch.id}",
                    document_type="OPENING_BALANCE",
                    source_id=batch.id,
                    source_line_id=batch.id,
                    product_id=prod.id,
                    batch_id=batch.id,
                    condition="AVAILABLE",
                    location="MAIN_STORE",
                    quantity_delta=stock_qty,
                    unit_cost=purchase_cost if purchase_cost > 0 else selling_price,
                    user_id=user_id,
                )
                stock_units_added += stock_qty

        barcode_str = re.sub(r"\s+", "", str(row.get("barcode") or ""))
        if barcode_str:
            existing_bm = (
                await db.execute(
                    select(BarcodeMap).where(
                        BarcodeMap.barcode == barcode_str,
                        BarcodeMap.product_id == prod.id,
                        BarcodeMap.is_active == True,
                    )
                )
            ).scalar_one_or_none()
            if not existing_bm:
                bm = BarcodeMap(
                    barcode=barcode_str[:100],
                    product_id=prod.id,
                    batch_id=batch.id if batch else None,
                    barcode_type="PRODUCT_LABEL",
                    is_active=True,
                    created_by=user_id,
                )
                db.add(bm)
                barcodes_linked += 1

    db.add(
        AuditHistory(
            actor_id=user_id,
            action="BULK_IMPORT_PDF",
            entity_type="PRODUCT_MASTER",
            entity_id=uuid.uuid4(),
            after_state={
                "created_products": created_products,
                "updated_products": updated_products,
                "batches_created": batches_created,
                "barcodes_linked": barcodes_linked,
                "stock_units_added": float(stock_units_added),
            },
        )
    )
    await db.commit()

    return {
        "created_products": created_products,
        "updated_products": updated_products,
        "batches_created": batches_created,
        "barcodes_linked": barcodes_linked,
        "stock_units_added": float(stock_units_added),
        "errors": errors,
    }
