# IntentBI | Procurement database design

**Step 5 · Locked · 23 December 2026**

The the requirements remain locked at v1.0. All monetary values, thresholds and examples use **US dollars (USD)**. Store monetary amounts as integer cents. The the development history tracks decisions. All people, orders and payments in the examples are synthetic. This is a design document. No database has been built.

## 1. What one row means

| Table | One row represents | Key |
|---|---|---|
| `employees` | One employee at the demo snapshot, whether or not they have bought anything. | `employee_id` |
| `suppliers` | One supplier that can receive many orders. | `supplier_id` |
| `purchase_orders` | One order placed by one buyer with one supplier for one department. | `po_id` |
| `purchase_order_items` | One numbered product line on one order at the agreed price. | `(po_id, line_no)` |
| `products` | One catalog product with one category in the demo snapshot. | `product_id` |
| `payments` | One distinct payment transaction against exactly one order. | `payment_id` |

**The critical rule** — An order can have both several lines and several payments. Each payment belongs to the order as a whole. Sum the lines per order and the posted payments per order separately before combining their totals. This keeps one row per qualifying order for supplier, buyer and department comparisons.

## 2. Relationships

Each arrow goes from parent to child. Its label gives the number of children per parent and the child's reference column. Each child requires exactly one parent along each incoming arrow.

```mermaid
flowchart TD
    E["Employees"] -->|"0..many via buyer_id"| O["Purchase orders"]
    S["Suppliers"] -->|"0..many via supplier_id"| O
    O -->|"1..many via po_id"| L["Order items"]
    O -->|"0..many via po_id"| P["Payments"]
    R["Products"] -->|"0..many via product_id"| L
```

An employee or supplier may exist without orders. A product may never have been purchased. Require at least one item on every order in the demo dataset. An unpaid order is valid. There is no direct relationship between a payment and a product or line item.

## 3. SQLite data dictionary

All columns are required except the two dates explicitly marked optional. Use nonblank, immutable text IDs and validate all references during dataset preparation. Names can repeat. Use IDs to group records and names to label them. Store calendar dates as valid zero-padded `YYYY-MM-DD` text. Use whole numbers for counts and cents.

### Employees

| Column | Type | Rule |
|---|---|---|
| `employee_id` | TEXT | Primary key. Use this to disambiguate employees. |
| `first_name`, `last_name` | TEXT each | Allow duplicate first and full names. |
| `department` | TEXT | Current department at the snapshot. |
| `current_city`, `current_region`, `current_country` | TEXT each | Current residence. Birthplace is outside the dataset. |
| `experience_years` | INTEGER | Nonnegative completed years of experience recorded in the snapshot. Company tenure is a separate concept. |

### Suppliers

| Column | Type | Rule |
|---|---|---|
| `supplier_id` | TEXT | Primary key. |
| `supplier_name` | TEXT | Display name. Confirm identity when multiple suppliers match. |
| `city`, `region`, `country` | TEXT each | Supplier's registered location. |

### Purchase orders

| Column | Type | Rule |
|---|---|---|
| `po_id` | TEXT | Primary key, such as PO-101. |
| `buyer_id` | TEXT | Foreign key to `employees.employee_id`. One employee places the order. |
| `supplier_id` | TEXT | Foreign key to `suppliers.supplier_id`. |
| `ordering_department` | TEXT | Department responsible when the order was placed. Preserve it after a buyer transfers. |
| `created_on` | TEXT | Creation date. |
| `approval_status` | TEXT | One of DRAFT, PENDING, APPROVED or REJECTED. Approval covers all lines. |
| `approved_on` | TEXT, optional | Present exactly when APPROVED. Must be on or after creation. |

Derive ordered value from the lines. Derive the paid amount and outstanding balance from posted transactions. Paying an order leaves its approval status unchanged. This snapshot supports dated approvals and payments, but has no history of reversals or prior workflow states.

### Purchase order items

| Column | Type | Rule |
|---|---|---|
| `po_id` | TEXT | Foreign key to `purchase_orders.po_id`. First part of the primary key. |
| `line_no` | INTEGER | Positive and unique within its order. Second part of the primary key. |
| `product_id` | TEXT | Foreign key to `products.product_id`. The same product may appear on different lines. |
| `quantity` | INTEGER | Positive whole units for this demo. |
| `unit_price_cents` | INTEGER | Nonnegative agreed unit price on this line. Historical prices stay with the order. |

Line value equals quantity times unit price in cents. Identical line amounts are valid. Do not deduplicate them.

### Products

| Column | Type | Rule |
|---|---|---|
| `product_id` | TEXT | Primary key and stable product identifier. |
| `product_name` | TEXT | Human-readable product label. |
| `category` | TEXT | One category per product, held fixed for the synthetic dataset. |

### Payments

| Column | Type | Rule |
|---|---|---|
| `payment_id` | TEXT | Primary key. Stable source transaction reference. Repeated amounts or dates are allowed. |
| `po_id` | TEXT | Foreign key to `purchase_orders.po_id`. Each payment belongs to one approved order. |
| `amount_cents` | INTEGER | Positive whole cents. |
| `payment_status` | TEXT | POSTED, PENDING or FAILED. Only POSTED affects the paid amount. |
| `posted_on` | TEXT, optional | Present exactly when POSTED. Must be on or after the order's approval. |

**Integrity checks** — Use table constraints for keys, references, allowed values, amount bounds and same-row date rules. During dataset preparation, also check the minimum one-line rule, payment eligibility and dates across tables. Reject orphan rows and repeated payment IDs. Keep the application's database access read-only.

## 4. How the questions reach the data

| Question | Required path and interpretation |
|---|---|
| Where does Kiran live? How many years of experience does Kiran have? | Look up the employee alone. With one synthetic match, return San Ramon, California and 20 recorded years. A person without orders must still appear. |
| Where is Alex based? | If two employees match, show the minimum distinguishing details, such as department and employee ID. Ask which one. An unknown name returns a clear no-match message. |
| Which suppliers received Kiran's orders? | Resolve the employee ID, find approved orders by buyer by default (or an explicit status scope), then list distinct supplier IDs with their labels. |
| Which products did we buy from a supplier? | Resolve the supplier, visit its approved orders, follow order lines and list distinct product IDs. |
| Who are the top five suppliers by value of Engineering orders above 5,000 approved in Q4 2026? | Filter by ordering department and approval date. Total each order's lines, keep orders strictly above 500,000 cents, then sum by supplier. Sort by value descending and supplier ID ascending. Payments play no role. |
| Show the same ranking by buyer. | Retain the qualifying orders. Group by buyer ID and use employee names for display. Break ties by buyer ID. |
| Show ordered, paid and outstanding amounts by supplier. | Use the order-level calculation in section 5. Group by supplier only after both amounts are available at one row per order. |

For the threshold test, an order with lines of 3,000 and 2,500 qualifies. Two separate orders of 3,000 each do not qualify, even for the same supplier. An order of exactly 5,000 also falls outside “above 5,000.” The two small orders below test financial integrity separately.

## 5. Walkthrough for A04 and A10

> For orders approved in Q4 2026, show approved value, payments to date and outstanding balance by supplier.

Use **15 January 2027** as a fixed, fictional reporting date. Both orders belong to one supplier. Amounts below are in USD. The approval window begins 1 October 2026 and ends just before 1 January 2027. “To date” includes posted payments through 15 January 2027, even if posted after the approval quarter.

| Order | Approved | Lines | Posted payments |
|---|---|---|---|
| PO-101 | 8 Oct 2026 | Cables 600 and connectors 400 | 200 on 15 Oct 2026, 300 on 5 Dec 2026 and a separate 300 on 5 Jan 2027 |
| PO-102 | 21 Dec 2026 | Connectors 500 | None |

**Why the obvious join fails.** For PO-101, two lines each match three payments. The resulting six rows count every line three times and every payment twice. The incorrect totals are 3,000 ordered and 1,600 paid for this order alone. Removing duplicate amounts would also lose a real payment of 300. Requiring a matching payment would drop PO-102.

**Correct calculation**

1. Select approved orders in the requested period. Keep each qualifying order ID once.
2. Total line values by order ID. Separately total posted payments by order ID through the reporting cutoff.
3. Attach those totals to the qualifying orders. Keep PO-102 and assign zero to its missing payment total.
4. Subtract paid from ordered, then group by supplier. Count orders and divide total ordered value by that count for the average.

| Expected result | Orders | Ordered | Paid | Outstanding | Average order |
|---|---:|---:|---:|---:|---:|
| PO-101 | 1 | 1,000 | 800 | 200 | 1,000 |
| PO-102 | 1 | 500 | 0 | 500 | 500 |
| **A04 · Supplier total** | **2** | **1,500** | **800** | **700** | **750** |
| A10 · Separate copy with 25 posted to PO-102 on 10 Jan 2027 | 2 | 1,500 | 825 | 675 | 750 |

**Date check.** “How much was paid during Q4?” returns 500 for this example. The additional payment of 300 was posted in January. “How much has been paid to date on orders approved in Q4?” returns 800 for A04. Show both the approval period and the payment cutoff in the interpretation.

### Category questions have three different answers

| Wording | Handling using A04 |
|---|---|
| What was the approved value of cables? | Sum matching lines only. The answer is 600. |
| What was the value of orders containing cables? | Select matching order IDs once, then count every line in those orders. PO-101 contributes 1,000. |
| How much was paid specifically for cables? | There is no payment allocation per line. Ask whether the user wants payments on entire orders containing cables, which would total 800. Only use that interpretation once confirmed. |

## 6. Agreed business defaults

| Topic | Decision |
|---|---|
| Money | Use USD throughout and store integer cents. Keep intermediate totals exact. Round the final average to two decimal places using half-up rounding. Exclude taxes, freight, refunds, partial line approvals and currency conversion from the fixture. |
| Missing and empty data | A qualifying order without posted payments has zero paid. For an empty order set, return count zero and “no matching orders” with no average. Preserve an overpayment as a negative balance and flag it. |
| Dates | Use Toronto business dates and calendar quarters. Use inclusive starts and exclusive ends for periods. Include the entire as-of day. Resolve relative dates against the displayed snapshot. Show creation, approval or posting date according to the question. |
| Department and status | Use the order's recorded department for historical orders. Use the employee's current department for people lookups. Count only approved orders for commitments and only posted transactions for payments. |
| Language | Ask whether “spend” means commitments or payments when unclear. Default ordinary employee “from” questions to current residence, explicitly label the result, and explain that birthplace/origin is unavailable when asked (checkpoint 044). |
| Category and ranking | Distinguish matching lines from whole orders containing those lines. Decline unsupported payment allocation. For top N, return at most N groups, sorting equal values by stable ID. |
| Test data | Begin with the small examples above, duplicate names, an empty match, threshold and tie cases, pending and failed payments and period boundaries. Larger synthetic data is optional after correctness checks. |

**Next step** — Define the semantic model and the agent’s allowed business vocabulary. This design contains no SQL, migrations or application code.
