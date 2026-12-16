# Ayurgreen Spices & Herbals - Cloud Inventory Management System (FastAPI)

Complete implementation of the **Kaelixo Developer Handover Specification v1.0** across all 20 modules and all 7 implementation gates (Gate A through Gate G).

---

## 🎯 Implementation Overview (Gates A – G)

| Gate | Phase Name | Modules Included | Status | Exit Condition Verified |
| :--- | :--- | :--- | :---: | :--- |
| **Gate A** | **Foundation** | **01** Access & Roles<br>**02** Categories<br>**03** Units & Conversions<br>**04** Products & Duplicate Control | ✅ **PASSED** | Clean product variants created with canonical SKUs; whitespace/case duplicate identities blocked. |
| **Gate B** | **Purchasing** | **05** Suppliers<br>**06** Purchase Orders<br>**07** Batches & Prices<br>**08** Barcode Resolution | ✅ **PASSED** | Draft POs validate products/batches; barcode string resolution preserves leading zeros across 4 states. |
| **Gate C** | **Stock Integrity** | **09** Stock Ledger<br>**10** Stock In (GRN)<br>**11** Barcode Labels Outbox | ✅ **PASSED** | Immutable ledger movements, row-level locking (`FOR UPDATE`), atomic single-posting, decoupled outbox for labels. |
| **Gate D** | **Stock Controls** | **12** Stock Out & Sales<br>**13** Returns & Write-offs<br>**14** Physical Stock Audit<br>**15** Expiry & Availability | ✅ **PASSED** | Paid-sale webhook idempotency; returns/write-offs source-linked; delta audit adjustments; expiry blocks saleable stock. |
| **Gate E** | **Migration** | **16** Legacy Cleanup & Opening Stock | ✅ **PASSED** | SHA-256 duplicate file block; dry run validation; exactly one opening stock ledger publication. |
| **Gate F** | **Management** | **17** Purchase Reports<br>**18** Inventory Reports & Valuation<br>**19** Actionable Dashboard | ✅ **PASSED** | Authoritative reconciliation ($3500 + 480 + 4 - 224 - 6 = 3754$); FIFO cost layers; dynamic dashboard work queues. |
| **Gate G** | **Launch & Operations**| **20** Settings & Hardware Operations<br>• BOXP BPS120 Tested Profiles<br>• Disaster Recovery Drills | ✅ **PASSED** | Counter hardware profiles; 50×25mm label rendering; restore drill integrity checksum verified; ready for go-live. |

---

## 🚀 How to Run the Project

### 1. Start the FastAPI Development Server
```bash
cd ayurgreen_inventory
python run_dev.py
```
* **Interactive Swagger Documentation:** [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)
* **ReDoc API Reference:** [http://127.0.0.1:8000/redoc](http://127.0.0.1:8000/redoc)
* **Health Check:** [http://127.0.0.1:8000/health](http://127.0.0.1:8000/health)

### Seeded Accounts
On first start with an empty database, the app creates the `manager`, `superadmin` and staff accounts.
Each password comes from `SEED_PASSWORD_<USERNAME>` (for example `SEED_PASSWORD_MANAGER`) if set;
otherwise a random password is printed once in the server console. Change it after first login.
Existing accounts are never changed. See `.env.example` for all settings.

---

## 🧪 Running the Complete Acceptance Test Suite

Run all 22 end-to-end tests covering all 20 modules:

```bash
cd ayurgreen_inventory
pytest -v
```

### Test Suite Output
```text
tests/test_gate_a.py::test_module_01_access_roles_and_permissions PASSED [  4%]
tests/test_gate_a.py::test_module_02_category_flexibility_and_duplicate_block PASSED [  9%]
tests/test_gate_a.py::test_module_03_units_pack_conversions PASSED       [ 13%]
tests/test_gate_a.py::test_module_04_product_master_and_duplicate_control PASSED [ 18%]
tests/test_gate_b.py::test_module_05_supplier_create_and_blacklist PASSED [ 22%]
tests/test_gate_b.py::test_module_06_purchase_order_lifecycle PASSED     [ 27%]
tests/test_gate_b.py::test_module_07_batch_and_price_versions PASSED     [ 31%]
tests/test_gate_b.py::test_module_08_barcode_resolution PASSED           [ 36%]
tests/test_gate_c.py::test_module_09_ledger_idempotency_and_negative_stock_guard PASSED [ 40%]
tests/test_gate_c.py::test_module_10_grn_full_lifecycle PASSED           [ 45%]
tests/test_gate_c.py::test_module_11_label_outbox_queued_on_post PASSED  [ 50%]
tests/test_gate_d.py::test_module_12_stock_out_sales_paid_deduction PASSED [ 54%]
tests/test_gate_d.py::test_module_13_returns_writeoffs_and_condition_transfers PASSED [ 59%]
tests/test_gate_d.py::test_module_14_physical_stock_audit_adjustment PASSED [ 63%]
tests/test_gate_d.py::test_module_15_batch_availability_and_expiry_block PASSED [ 68%]
tests/test_gate_e.py::test_module_16_migration_lifecycle_and_acceptance PASSED [ 72%]
tests/test_gate_f.py::test_module_17_purchase_and_supplier_report PASSED [ 77%]
tests/test_gate_f.py::test_module_18_inventory_reconciliation_exact_formula PASSED [ 81%]
tests/test_gate_f.py::test_module_19_dashboard_kpis_and_work_queues PASSED [ 86%]
tests/test_gate_g.py::test_module_20_hardware_profiles_and_print_jobs PASSED [ 90%]
tests/test_gate_g.py::test_module_20_disaster_recovery_restore_drill PASSED [ 95%]
tests/test_gate_g.py::test_module_20_production_readiness_cutover_checklist PASSED [100%]

============================= 22 passed in 30.31s =============================
```
