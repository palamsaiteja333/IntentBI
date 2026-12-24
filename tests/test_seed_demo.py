"""Check the synthetic records independently of the future query engine.

Read each collection separately and compute the expected totals in Python.
No compiler functions, fixture constants or precomputed answers are imported.
"""

import json
import sqlite3
import subprocess
import sys
import unittest
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "seed_demo.py"
SNAPSHOTS = ("financial", "financial_plus_25", "ranking", "demo")
TABLES = {
    "employees", "suppliers", "products", "purchase_orders",
    "purchase_order_items", "payments",
}


def read_only(path):
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)


def line_totals(db):
    totals = defaultdict(int)
    for po, quantity, cents in db.execute(
        "SELECT po_id, quantity, unit_price_cents FROM purchase_order_items"
    ):
        totals[po] += quantity * cents
    return dict(totals)


def records(db):
    # The six names are fixed by the design. No user input enters this helper.
    return {name: Counter(db.execute(f"SELECT * FROM {name}")) for name in TABLES}


class SeedDemoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.folder = Path(tmp.name) / "demo data #1"
        cls.seed(cls.folder)

    @staticmethod
    def seed(folder, *flags):
        result = subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "--output-dir", str(folder), *flags],
            cwd=folder.parent, capture_output=True, text=True, timeout=20,
        )
        if result.returncode:
            raise AssertionError(result.stderr or result.stdout)

    def open_snapshot(self, name):
        db = read_only(self.folder / (name + ".sqlite"))
        self.addCleanup(db.close)
        return db

    def test_financial_two_distinct_equal_payments_and_an_unpaid_order(self):
        db = self.open_snapshot("financial")
        orders = list(db.execute(
            "SELECT po_id, supplier_id, approved_on FROM purchase_orders "
            "WHERE approval_status='APPROVED' ORDER BY po_id"
        ))
        self.assertEqual([(po, day) for po, _, day in orders],
                         [("PO-101", "2026-10-08"), ("PO-102", "2026-12-21")])
        self.assertEqual(len({supplier for _, supplier, _ in orders}), 1)
        lines = line_totals(db)
        self.assertEqual(lines, {"PO-101": 100_000, "PO-102": 50_000})
        events = list(db.execute(
            "SELECT payment_id, po_id, amount_cents, posted_on FROM payments "
            "WHERE payment_status='POSTED' ORDER BY posted_on"
        ))
        self.assertEqual(len({key for key, *_ in events}), 3)
        self.assertEqual([row[1:] for row in events], [
            ("PO-101", 20_000, "2026-10-15"),
            ("PO-101", 30_000, "2026-12-05"),
            ("PO-101", 30_000, "2027-01-05"),
        ])
        paid = Counter()
        for _, po, cents, day in events:
            if day <= "2027-01-15":
                paid[po] += cents
        self.assertEqual([paid[po] for po, _, _ in orders], [80_000, 0])
        total = sum(lines.values())
        balance = sum(lines[po] - paid[po] for po, _, _ in orders)
        self.assertEqual((total, sum(paid.values()), balance, total // len(orders)),
                         (150_000, 80_000, 70_000, 75_000))
        q4 = sum(cents for _, _, cents, day in events if "2026-10-01" <= day < "2027-01-01")
        self.assertEqual(q4, 50_000)

    def test_changed_copy_only_adds_the_25_dollar_payment(self):
        base = records(self.open_snapshot("financial"))
        changed = records(self.open_snapshot("financial_plus_25"))
        for table in TABLES - {"payments"}:
            self.assertEqual(base[table], changed[table])
        self.assertFalse(base["payments"] - changed["payments"])
        extra = list((changed["payments"] - base["payments"]).elements())
        self.assertEqual(len(extra), 1)
        self.assertEqual(extra[0][1:], ("PO-102", 2_500, "POSTED", "2027-01-10"))
        paid = sum(row[2] for row in changed["payments"].elements() if row[3] == "POSTED")
        self.assertEqual((paid, 150_000 - paid), (82_500, 67_500))

    def test_categories_distinguish_matching_lines_from_complete_orders(self):
        db = self.open_snapshot("financial")
        categories = dict(db.execute("SELECT product_id, category FROM products"))
        matching = Counter()
        for po, product, qty, price in db.execute(
            "SELECT po_id, product_id, quantity, unit_price_cents FROM purchase_order_items"
        ):
            if categories[product] == "Cables":
                matching[po] += qty * price
        self.assertEqual(dict(matching), {"PO-101": 60_000})
        self.assertEqual(sum(v for k, v in line_totals(db).items() if k in matching), 100_000)

    def test_unique_ambiguous_absent_and_nonbuyer_lookups(self):
        for name in SNAPSHOTS:
            db = self.open_snapshot(name)
            people = list(db.execute(
                "SELECT employee_id, first_name, department, current_city, "
                "current_region, experience_years FROM employees"
            ))
            self.assertEqual([row[3:] for row in people if row[1] == "Kiran"],
                             [("San Ramon", "California", 20)])
            alex = [r for r in people if r[1] == "Alex"]
            self.assertEqual(len(alex), 2)
            self.assertEqual(len({r[2] for r in alex}), 2)
            self.assertFalse(any(r[1] == "Nobody" for r in people))
            buyers = {r[0] for r in db.execute("SELECT buyer_id FROM purchase_orders")}
            self.assertTrue(any(r[0] not in buyers for r in people))

    def test_threshold_before_regrouping_and_stable_tie(self):
        db = self.open_snapshot("ranking")
        totals = line_totals(db)
        self.assertEqual(sorted(totals.values()), [300_000, 300_000, 500_000,
                                                   510_000, 550_000, 1_060_000])
        by_supplier, by_buyer = Counter(), Counter()
        for po, buyer, supplier, dept, status, day in db.execute(
            "SELECT po_id, buyer_id, supplier_id, ordering_department, "
            "approval_status, approved_on FROM purchase_orders"
        ):
            if (status == "APPROVED" and dept == "Engineering"
                    and "2026-10-01" <= day < "2027-01-01" and totals[po] > 500_000):
                by_supplier[supplier] += totals[po]
                by_buyer[buyer] += totals[po]
        ranked = sorted(by_supplier.items(), key=lambda pair: (-pair[1], pair[0]))
        self.assertEqual(ranked, [("S1", 1_060_000), ("S4", 1_060_000)])
        self.assertEqual(dict(by_buyer), {"B2": 1_570_000, "B1": 550_000})
        self.assertEqual(sum(by_buyer.values()), 2_120_000)

    def test_boundaries_and_nonposted_events_are_exercisable(self):
        db = self.open_snapshot("ranking")
        dates = {r[0] for r in db.execute("SELECT approved_on FROM purchase_orders")}
        self.assertTrue({"2026-10-01", "2026-12-31"} <= dates)
        states = set(db.execute("SELECT payment_status, posted_on FROM payments"))
        self.assertTrue({("FAILED", None), ("PENDING", None),
                         ("POSTED", "2027-01-15")} <= states)

    def test_schema_reference_integrity_and_valid_dates(self):
        for name in SNAPSHOTS:
            db = self.open_snapshot(name)
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",))
            self.assertEqual(list(db.execute("PRAGMA foreign_key_check")), [])
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
            self.assertEqual(tables, TABLES)
            edges = {(t, r[3], r[2], r[4]) for t in TABLES
                     for r in db.execute(f"PRAGMA foreign_key_list({t})")}
            self.assertEqual(edges, {
                ("purchase_orders", "buyer_id", "employees", "employee_id"),
                ("purchase_orders", "supplier_id", "suppliers", "supplier_id"),
                ("purchase_order_items", "po_id", "purchase_orders", "po_id"),
                ("purchase_order_items", "product_id", "products", "product_id"),
                ("payments", "po_id", "purchase_orders", "po_id"),
            })
            orders = dict(db.execute("SELECT po_id, approved_on FROM purchase_orders"))
            self.assertEqual(set(orders), set(line_totals(db)))
            for created, approved, status in db.execute("SELECT created_on, approved_on, approval_status FROM purchase_orders"):
                date.fromisoformat(created)
                self.assertEqual(approved is not None, status=="APPROVED")
                if approved is not None:self.assertLessEqual(date.fromisoformat(created), date.fromisoformat(approved))
            for po, cents, posted in db.execute("SELECT po_id, amount_cents, posted_on FROM payments"):
                self.assertIs(type(cents), int)
                if posted:
                    self.assertLessEqual(date.fromisoformat(orders[po]), date.fromisoformat(posted))

    def test_read_only_connections_reject_real_writes(self):
        for name in SNAPSHOTS:
            db = self.open_snapshot(name)
            self.assertGreater(db.execute("SELECT COUNT(*) FROM payments").fetchone()[0], 0)
            with self.assertRaisesRegex(sqlite3.OperationalError, "readonly"):
                db.execute("DELETE FROM payments")

    def writable_copy(self):
        copy = sqlite3.connect(":memory:")
        self.addCleanup(copy.close)
        self.open_snapshot("financial").backup(copy)
        copy.execute("PRAGMA foreign_keys = ON")
        return copy

    def test_bad_rows_are_rejected_by_table_constraints(self):
        db = self.writable_copy()
        for invalid in [
            "UPDATE payments SET amount_cents=0",
            "UPDATE payments SET amount_cents=3.14",
            "UPDATE payments SET payment_status='UNKNOWN'",
            "UPDATE payments SET payment_status='PENDING'",
            "UPDATE payments SET posted_on=NULL",
            "UPDATE payments SET posted_on='2026-02-29'",
            "UPDATE payments SET po_id='ORPHAN'",
            "INSERT INTO payments SELECT * FROM payments LIMIT 1",
            "UPDATE purchase_orders SET created_on='2026-9-2'",
            "UPDATE purchase_orders SET approved_on='2025-01-01'",
            "UPDATE purchase_orders SET approval_status='PENDING'",
            "UPDATE purchase_order_items SET quantity=0",
            "UPDATE purchase_order_items SET unit_price_cents=-1",
            "INSERT INTO purchase_order_items SELECT * FROM purchase_order_items LIMIT 1",
            "UPDATE employees SET experience_years=-1",
            "INSERT INTO products VALUES ('   ', 'Invalid', 'Connectors')",
        ]:
            with self.subTest(change=invalid), self.assertRaises(sqlite3.IntegrityError):
                db.execute(invalid)

    def test_preparation_rejects_invalid_cross_table_states(self):
        from scripts.seed_demo import validate
        for change in [
            "DELETE FROM purchase_order_items WHERE po_id='PO-102'",
            "UPDATE payments SET posted_on='2026-10-07'",
            "UPDATE purchase_orders SET approval_status='PENDING', approved_on=NULL "
            "WHERE po_id='PO-101'",
        ]:
            with self.subTest(change=change):
                db = self.writable_copy()
                db.execute(change)
                with self.assertRaises(ValueError):
                    validate(db)

    def test_independent_rebuild_and_recheck_are_reproducible(self):
        other = self.folder.parent / "rebuilt"
        self.seed(other)
        self.seed(other, "--check")
        self.seed(other)
        manifest = json.loads((other / "manifest.json").read_text())
        self.assertEqual(manifest["currency"], "USD")
        self.assertEqual(manifest["reporting_date"], "2027-01-15")
        self.assertEqual(set(manifest["datasets"]), set(SNAPSHOTS))
        self.assertEqual((other / "manifest.json").read_bytes(),
                         (self.folder / "manifest.json").read_bytes())
        for name in SNAPSHOTS:
            self.assertEqual(manifest["datasets"][name]["file"], name + ".sqlite")
            with closing(read_only(other / (name + ".sqlite"))) as copy:
                self.assertEqual(records(copy), records(self.open_snapshot(name)))

    def test_drift_detected_without_overwriting_local_data(self):
        other = self.folder.parent / "changed"
        self.seed(other)
        path = other / "financial.sqlite"
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("UPDATE payments SET amount_cents=amount_cents+1")
        before = path.read_bytes()
        for options in [("--check",), ()]:
            result = subprocess.run(
                [sys.executable, "-B", str(SCRIPT), "--output-dir", str(other), *options],
                capture_output=True, text=True, timeout=20,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(path.read_bytes(), before)

    def test_check_detects_a_renamed_field_even_when_the_rows_are_identical(self):
        from scripts.seed_demo import verify
        other = self.folder.parent / "renamed"
        self.seed(other)
        with closing(sqlite3.connect(other / "financial.sqlite")) as db, db:
            db.execute("ALTER TABLE employees RENAME COLUMN current_city TO home_city")
        with self.assertRaisesRegex(ValueError, "schema"):
            verify(other)
