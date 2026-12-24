-- Offline schema for the synthetic snapshots. All money is stored in USD cents.
PRAGMA user_version = 1;

CREATE TABLE employees (
    employee_id     TEXT PRIMARY KEY CHECK (trim(employee_id) <> ''),
    first_name      TEXT NOT NULL,
    last_name       TEXT NOT NULL,
    department      TEXT NOT NULL,
    current_city    TEXT NOT NULL,
    current_region  TEXT NOT NULL,
    current_country TEXT NOT NULL,
    experience_years INTEGER NOT NULL CHECK (experience_years >= 0)
) STRICT;

CREATE TABLE suppliers (
    supplier_id   TEXT PRIMARY KEY CHECK (trim(supplier_id) <> ''),
    supplier_name TEXT NOT NULL,
    city          TEXT NOT NULL,
    region        TEXT NOT NULL,
    country       TEXT NOT NULL
) STRICT;

CREATE TABLE products (
    product_id   TEXT PRIMARY KEY CHECK (trim(product_id) <> ''),
    product_name TEXT NOT NULL,
    category     TEXT NOT NULL
) STRICT;

-- Normalize through the calendar before comparing. IS also rejects invalid dates
-- that become NULL instead of letting an unknown CHECK result pass.
CREATE TABLE purchase_orders (
    po_id               TEXT PRIMARY KEY CHECK (trim(po_id) <> ''),
    buyer_id            TEXT NOT NULL REFERENCES employees(employee_id),
    supplier_id         TEXT NOT NULL REFERENCES suppliers(supplier_id),
    ordering_department TEXT NOT NULL,
    created_on          TEXT NOT NULL,
    approval_status     TEXT NOT NULL
        CHECK (approval_status IN ('DRAFT', 'PENDING', 'APPROVED', 'REJECTED')),
    approved_on         TEXT,
    CHECK (created_on >= '0001-01-01' AND date(created_on, '+0 days') IS created_on),
    CHECK ((approval_status = 'APPROVED') = (approved_on IS NOT NULL)),
    CHECK (approved_on IS NULL OR (
        date(approved_on, '+0 days') IS approved_on AND approved_on >= created_on
    ))
) STRICT;

CREATE TABLE purchase_order_items (
    po_id            TEXT NOT NULL REFERENCES purchase_orders(po_id),
    line_no          INTEGER NOT NULL CHECK (line_no > 0),
    product_id       TEXT NOT NULL REFERENCES products(product_id),
    quantity         INTEGER NOT NULL CHECK (quantity > 0),
    unit_price_cents INTEGER NOT NULL CHECK (unit_price_cents >= 0),
    PRIMARY KEY (po_id, line_no)
) STRICT;

CREATE TABLE payments (
    payment_id     TEXT PRIMARY KEY CHECK (trim(payment_id) <> ''),
    po_id          TEXT NOT NULL REFERENCES purchase_orders(po_id),
    amount_cents   INTEGER NOT NULL CHECK (amount_cents > 0),
    payment_status TEXT NOT NULL CHECK (payment_status IN ('POSTED', 'PENDING', 'FAILED')),
    posted_on      TEXT,
    CHECK ((payment_status = 'POSTED') = (posted_on IS NOT NULL)),
    CHECK (posted_on IS NULL OR (
        posted_on >= '0001-01-01' AND date(posted_on, '+0 days') IS posted_on
    ))
) STRICT;
