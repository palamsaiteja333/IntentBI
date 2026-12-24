"""Build and check synthetic SQLite snapshots offline. No application writes."""

import argparse
import json
import shutil
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory


SCHEMA = Path(__file__).with_name("schema.sql")
DEFAULT_DIR = SCHEMA.resolve().parents[1] / "data"
SCHEMA_VERSION = 1
AS_OF = "2027-01-15"

# IDs are stable across snapshots. B2 moved to Operations after placing orders.
EMPLOYEES = [
    ("B1", "Kiran", "Mehta", "Engineering", "San Ramon", "California", "US", 20),
    ("B2", "Dana", "Park", "Operations", "Portland", "Oregon", "US", 12),
    ("B3", "Alex", "Rivera", "Engineering", "San Diego", "California", "US", 6),
    ("B4", "Alex", "Chen", "Purchasing", "Columbus", "Ohio", "US", 9),
    ("B5", "Priya", "Rao", "Finance", "Austin", "Texas", "US", 11),
]
SUPPLIERS = [
    ("S1", "Summit Signal", "Oakland", "California", "US"),
    ("S2", "Juniper Wire", "Tacoma", "Washington", "US"),
    ("S3", "Fieldstone Components", "Phoenix", "Arizona", "US"),
    ("S4", "Harbor Circuit", "Boston", "Massachusetts", "US"),
]
PRODUCTS = [
    ("P1", "Shielded cable reel", "Cables"),
    ("P2", "Connector kit", "Connectors"),
]

# Each item is (order, line number, product, quantity, unit price in cents).
FINANCIAL = {
    "employees": EMPLOYEES,
    "suppliers": SUPPLIERS[:1],
    "products": PRODUCTS,
    "purchase_orders": [
        ("PO-101", "B1", "S1", "Engineering", "2026-09-29", "APPROVED", "2026-10-08"),
        ("PO-102", "B2", "S1", "Engineering", "2026-12-18", "APPROVED", "2026-12-21"),
    ],
    "purchase_order_items": [
        ("PO-101", 1, "P1", 3, 20_000),
        ("PO-101", 2, "P2", 4, 10_000),
        ("PO-102", 1, "P2", 5, 10_000),
    ],
    "payments": [
        ("TX-1", "PO-101", 20_000, "POSTED", "2026-10-15"),
        ("TX-2", "PO-101", 30_000, "POSTED", "2026-12-05"),
        ("TX-3", "PO-101", 30_000, "POSTED", "2027-01-05"),
    ],
}
EXTRA_PAYMENT = ("TX-4", "PO-102", 2_500, "POSTED", "2027-01-10")

# The ranking dataset is separate so its orders cannot alter the financial example.
RANKING = {
    "employees": EMPLOYEES,
    "suppliers": SUPPLIERS,
    "products": PRODUCTS,
    "purchase_orders": [
        ("PO-201", "B1", "S1", "Engineering", "2026-09-30", "APPROVED", "2026-10-01"),
        ("PO-202", "B2", "S1", "Engineering", "2026-10-12", "APPROVED", "2026-10-13"),
        ("PO-203", "B1", "S2", "Engineering", "2026-11-03", "APPROVED", "2026-11-05"),
        ("PO-204", "B1", "S2", "Engineering", "2026-11-06", "APPROVED", "2026-11-09"),
        ("PO-205", "B2", "S3", "Engineering", "2026-12-04", "APPROVED", "2026-12-08"),
        ("PO-206", "B2", "S4", "Engineering", "2026-12-30", "APPROVED", "2026-12-31"),
    ],
    "purchase_order_items": [
        ("PO-201", 1, "P1", 15, 20_000),
        ("PO-201", 2, "P2", 25, 10_000),
        ("PO-202", 1, "P2", 51, 10_000),
        ("PO-203", 1, "P1", 15, 20_000),
        ("PO-204", 1, "P1", 15, 20_000),
        ("PO-205", 1, "P2", 50, 10_000),
        ("PO-206", 1, "P1", 53, 20_000),
    ],
    "payments": [
        ("TX-5", "PO-201", 15_000, "PENDING", None),
        ("TX-6", "PO-202", 10_000, "FAILED", None),
        ("TX-7", "PO-206", 25_000, "POSTED", AS_OF),
    ],
}
# A small separate presentation snapshot: mixed statuses and departments, more
# buyers and dates. The two financial snapshots and ranking fixture stay intact.
DEMO = {
    **RANKING,
    "purchase_orders": RANKING["purchase_orders"] + [
        ("PO-207","B1","S3","Engineering","2026-10-10","REJECTED",None),
        ("PO-208","B1","S4","Engineering","2026-12-11","PENDING",None),
        ("PO-209","B1","S2","Engineering","2026-12-13","DRAFT",None),
        ("PO-210","B3","S1","Engineering","2026-12-05","APPROVED","2026-12-06"),
        ("PO-211","B4","S2","Purchasing","2026-11-12","APPROVED","2026-11-13"),
        ("PO-212","B2","S3","Operations","2027-01-04","APPROVED","2027-01-05"),
    ],
    "purchase_order_items": RANKING["purchase_order_items"] + [
        ("PO-207",1,"P1",20,20_000),("PO-208",1,"P2",45,10_000),
        ("PO-209",1,"P2",2,10_000),("PO-210",1,"P1",8,20_000),
        ("PO-210",2,"P2",5,10_000),("PO-211",1,"P2",15,10_000),
        ("PO-212",1,"P1",4,20_000),
    ],
    "payments": RANKING["payments"] + [
        ("TX-8","PO-210",50_000,"POSTED","2026-12-09"),
        ("TX-9","PO-210",50_000,"POSTED","2027-01-04"),
        ("TX-10","PO-211",25_000,"POSTED","2026-11-20"),
        ("TX-11","PO-212",10_000,"PENDING",None),
    ],
}

DATASETS = {
    "financial": FINANCIAL,
    "financial_plus_25": {**FINANCIAL, "payments": FINANCIAL["payments"] + [EXTRA_PAYMENT]},
    "ranking": RANKING,
    "demo": DEMO,
}


def validate(db):
    """Enforce snapshot rules that cannot be checked on an individual row."""
    if db.execute("PRAGMA user_version").fetchone() != (SCHEMA_VERSION,):
        raise ValueError("Unexpected schema version")
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("SQLite integrity check failed")
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("Missing parent record")
    missing = db.execute("""
        SELECT po_id FROM purchase_orders AS o
        WHERE NOT EXISTS (SELECT 1 FROM purchase_order_items WHERE po_id = o.po_id)
        LIMIT 1
    """).fetchone()
    if missing:
        raise ValueError(f"Order {missing[0]} has no items")
    invalid = db.execute("""
        SELECT p.payment_id FROM payments AS p
        JOIN purchase_orders AS o ON o.po_id = p.po_id
        WHERE o.approval_status <> 'APPROVED' OR p.posted_on < o.approved_on
        LIMIT 1
    """).fetchone()
    if invalid:
        raise ValueError(f"Payment {invalid[0]} requires a prior or same-day approval")


def populate(path, dataset):
    """Only this offline builder opens new databases in write mode."""
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("PRAGMA foreign_keys = ON")
        db.executescript(SCHEMA.read_text(encoding="utf-8"))
        # These table names come only from the fixed dictionaries above.
        for table, rows in dataset.items():
            params = ", ".join("?" for _ in rows[0])
            db.executemany(f"INSERT INTO {table} VALUES ({params})", rows)
        validate(db)


def manifest(datasets=None):
    datasets=DATASETS if datasets is None else datasets
    return {
        "schema_version": SCHEMA_VERSION,
        "synthetic": True,
        "currency": "USD",
        "reporting_date": AS_OF,
        "timezone": "America/Toronto",
        "datasets": {
            name: {"file": name + ".sqlite", "rows": {k: len(v) for k, v in data.items()}}
            for name, data in datasets.items()
        },
    }


def table_definitions(db):
    """Return the stored table definitions, including column names and constraints."""
    return dict(db.execute("SELECT name, sql FROM sqlite_schema WHERE type='table'"))


def verify(folder,datasets=None):
    """Verify the schema and all rows, keeping each published file read-only."""
    datasets=DATASETS if datasets is None else datasets
    if json.loads((folder / "manifest.json").read_text(encoding="utf-8")) != manifest(datasets):
        raise ValueError("Unexpected dataset manifest")
    # Parse the approved DDL once. A renamed field can leave SELECT * values unchanged.
    with closing(sqlite3.connect(":memory:")) as reference:
        reference.executescript(SCHEMA.read_text(encoding="utf-8"))
        expected_schema = table_definitions(reference)
    for name, tables in datasets.items():
        uri = (folder / (name + ".sqlite")).resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            if table_definitions(db) != expected_schema:
                raise ValueError(f"{name} differs from the approved schema")
            validate(db)
            for table, expected in tables.items():
                if Counter(db.execute(f"SELECT * FROM {table}")) != Counter(expected):
                    raise ValueError(f"{name} differs from the seed records in {table}")


def build(folder):
    """Publish a complete verified set. Preserve any previously populated directory."""
    if folder.exists() and any(folder.iterdir()):
        verify(folder)
        return
    folder.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=folder.parent) as tmp:
        stage = Path(tmp) / "data"
        stage.mkdir()
        populate(stage / "financial.sqlite", FINANCIAL)
        populate(stage / "ranking.sqlite", RANKING)
        populate(stage / "demo.sqlite", DEMO)
        changed = stage / "financial_plus_25.sqlite"
        shutil.copyfile(stage / "financial.sqlite", changed)
        with closing(sqlite3.connect(changed)) as db, db:
            db.execute("PRAGMA foreign_keys = ON")
            db.execute("INSERT INTO payments VALUES (?, ?, ?, ?, ?)", EXTRA_PAYMENT)
            validate(db)
        (stage / "manifest.json").write_text(
            json.dumps(manifest(), indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        verify(stage)
        stage.rename(folder)


def add_demo(folder):
    """Extend a verified original fixture directory; never rewrite its databases."""
    original={name:rows for name,rows in DATASETS.items() if name!="demo"}
    if (folder/"demo.sqlite").exists():
        verify(folder)
        return
    verify(folder,original)
    with TemporaryDirectory(dir=folder.parent) as tmp:
        stage=Path(tmp)
        populate(stage/"demo.sqlite",DEMO)
        (stage/"manifest.json").write_text(json.dumps(manifest(),indent=2,sort_keys=True)+"\n",encoding="utf-8")
        (stage/"demo.sqlite").rename(folder/"demo.sqlite")
        (stage/"manifest.json").replace(folder/"manifest.json")
    verify(folder)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_DIR)
    parser.add_argument("--check", action="store_true", help="Verify existing snapshots only")
    parser.add_argument("--add-demo",action="store_true",help="Add the new demo snapshot to the verified original fixtures")
    args = parser.parse_args()
    try:
        if args.check:
            verify(args.output_dir)
        elif args.add_demo:
            add_demo(args.output_dir)
        else:
            build(args.output_dir)
    except (OSError, sqlite3.Error, ValueError) as exc:
        parser.exit(1, f"Snapshot error: {exc}. Use a fresh --output-dir to rebuild.\n")
    print(f"Verified synthetic data | USD | {AS_OF} | {args.output_dir}")
    for name, info in manifest()["datasets"].items():
        counts = info["rows"]
        print(f"{name:20} {counts['purchase_orders']} orders, "
              f"{counts['purchase_order_items']} lines, {counts['payments']} payment records")


if __name__ == "__main__":
    main()
