# IntentBI | Deterministic query planner and SQL compiler

**Step 7 · Locked · 23 December 2026**

This design uses the the requirements, [six-table design](DATABASE_DESIGN.md) and [semantic contract](SEMANTIC_MODEL.md). See the the development history for the handoff. The plans and results below are worked examples. Implementation is scheduled for Step 9.

## 1. The rule that prevents double-counting

**Before combining order value and payments, each input must have at most one row per purchase order.** The planner tracks what identifies one row at every stage. It can combine two order-level totals safely because matching them on order ID cannot multiply either one.

The same rule explains why a question about product lines needs a different plan. “Value of cables” counts matching lines. “Value of orders containing cables” counts entire orders once. “Payments allocated to cables” has no defined calculation. The planner must preserve those distinctions.

## 2. Responsibilities

| Stage | Input | Output | Responsibility |
|---|---|---|---|
| Semantic validation, Step 6 | Constrained agent request | Canonical `QuerySpec` or a clarification or rejection | Resolve business meaning, entities, date roles, unit conversions and compatible measures. |
| Planner, Step 7 | Validated specification, pinned catalog and trusted access context | Ordered `QueryPlan` | Choose sources, relationship paths, filters, aggregation levels and result order. |
| Compiler, Step 7 | Checked plan, trusted schema objects and target dialect | Read-only statement, typed bindings and result instructions | Construct the statement from approved operations. Render the SQL preview from the same statement that will run. |
| Execution and display | Statement, bindings and result instructions | Rows, exact amounts, interpretation and trace | Apply access restrictions, execute read-only, handle missing data and format results. |

The agent's work ends at the business request. The planner has no prompt, model call or raw SQL input. If a plan cannot be justified using the catalog, execution stops with a reason. The database remains responsible for physical details such as index selection.

## 3. Planning algorithm

1. **Check the input.** Require a validated specification for the active catalog revision, snapshot and access scope. Reject stale references and incompatible combinations. Honor the fixed Toronto reporting date and USD cents.
2. **Expand the requested measures.** Follow the catalog's calculation dependencies in a stable order. Compute each shared dependency once. For instance, a balance requires both approved value and paid amount even if the user requests only the balance.
3. **Choose the base records.** A person lookup starts with employees. Order analysis starts with qualifying orders. Line analysis expands only the eligible orders into their matching lines. Each request uses the same planning rules, with different inputs.
4. **Find the required paths.** Collect sources for measures, filters, grouping keys, labels and access rules. Use the approved relationships in section 4. Leave unrelated tables out of the plan.
5. **Place each filter at the earliest correct stage.** Select orders by department, buyer, supplier, approval status and requested order dates. Apply product membership as an existence check. Evaluate an order threshold after totaling its complete lines. Filter payment dates and status inside the payment calculation.
6. **Prove the row counts are safe.** Track the key of every intermediate result. Require uniqueness on the joined side whenever the join must preserve a parent row. Reduce independent child collections to the intended key before combining them. Reject an unproved join.
7. **Build the output.** Group by stable identifiers, calculate final measures, attach labels from unique records, order deterministically and apply any limit. Preserve presentation order separately from the calculation plan.

### What the plan records

Each stage has a stable name, input stages, operation, output key, required columns, filter references and a short reason. A join also records its approved relationship, direction, cardinality and treatment of a missing match. A final check requires every requested field and filter to be accounted for. A discarded predicate or an extra disconnected source invalidates the plan.

The planner accepts three ways to establish that a match cannot duplicate a row. The target is unique on the complete join key, a prior grouping has reduced it to that key, or an existence test returns only a yes/no decision per parent. A foreign key on a child does not make that child unique per parent. For example, `payments.po_id` may repeat. The planner can prove that `payment_totals.po_id` is unique because the previous stage grouped on it.

## 4. Relationship selection

The approved six-table model has five relationships and one path between each connected pair. This makes path selection simple. The direction and effect of each traversal still matter.

| Relationship | Use | Rule that protects the result |
|---|---|---|
| Order → buyer | Group or label by employee | Use the buyer ID. An employee transfer must leave the order's recorded department intact. |
| Order → supplier | Group or label by supplier | Use the supplier ID. Equal names cannot merge different suppliers. |
| Order → lines | Whole-order totals, product membership or matching-line amounts | Choose one of three operations. Aggregate by order, test for a match, or deliberately work at one row per line. |
| Line → product | Category or product question | Each line maps to one product ID. Ignore the products table when no product detail is needed. |
| Order → payments | Posted payment totals | Restrict transactions first. Sum by order, then preserve orders with no qualifying payment. |

For a future model with multiple valid paths, require a relationship role in the trusted catalog. For example, “buyer” and “approver” could both refer to employees. If the role is unclear, ask which person is intended. If the catalog has no approved route, return `unsupported`. Path length alone cannot establish the business meaning.

### Choosing the correct level

| Request | What counts once | Plan |
|---|---|---|
| Employee facts | Employee ID | Resolve the candidate and read only the requested facts. Employees with no orders remain visible. |
| Suppliers for a buyer | Supplier ID | Collect distinct supplier IDs from the buyer's approved orders by default, or the explicitly requested status scope, then retrieve labels. |
| Products purchased from a supplier | Product ID | Find approved orders and their lines, take distinct product IDs and retrieve labels. |
| Order count | Order ID | Count the qualifying order set. A standalone count can include unapproved orders. When combined with approved measures, use the same approved set. |
| Value by category | Order ID and line number | Sum matching lines grouped by product category. Do not introduce payments. |
| Whole orders containing a category | Order ID | Use an existence test for matching lines, then sum every line of each selected order. |
| Payments by category | No allocation key exists | Explain the missing rule. Obtain confirmation before changing the request to payments on whole orders containing a category. |

If an order threshold and a line filter appear together, qualify orders by their complete values first, then aggregate the matching lines. Never count a full order repeatedly because several of its lines matched.

## 5. Worked plan A04 · Supplier balances

> For orders approved in Q4 2026, show approved value, payments to date and outstanding balance by supplier.

The Step 6 specification selects the three measures, groups by supplier and filters **approval** to Q4. Payments are measured through the fictional 15 January 2027 cutoff. All displayed amounts are USD.

```mermaid
flowchart TD
    O["Select qualifying orders"] --> L["Total each order's lines"]
    O --> P["Total posted payments per order"]
    O --> J["Keep one row per selected order"]
    L --> J
    P -->|"Keep unpaid orders"| J
    J --> G["Group by supplier ID"]
    G --> R["Attach supplier label and sort"]
```

| Stage | Output key | Expected intermediate result |
|---|---|---|
| `eligible_orders` | `po_id` | PO-101 and PO-102, both for one supplier. |
| `line_totals` | `po_id` | PO-101 has 600 + 400 = 1,000. PO-102 has 500. |
| `payment_totals` | `po_id` | PO-101 has 200 + 300 + 300 = 800. PO-102 has no payment row. |
| `per_order` | `po_id` | Attach each line total and left join each payment total. Only a missing payment becomes zero. The balances are 200 and 500. |
| `supplier_totals` | `supplier_id` | One supplier, two orders, **1,500 approved, 800 paid and 700 outstanding**. |

**Proof.** Both branches group by order ID, so each returns at most one row for each order. Each eligible order must have lines under the approved dataset rules. A missing line total indicates an integrity failure. A missing payment is valid. Joining the two reduced branches to the eligible orders therefore preserves both orders exactly once. A payment filter applied after the left join could drop the unpaid order. Keep it inside the payment branch.

**Counterexample.** Joining the two raw lines of PO-101 to its three payments yields six rows. That would report 3,000 ordered and 1,600 paid on PO-101 alone. Deduplicating payment amounts would instead produce 500 because two legitimate transactions are both 300. Transaction identity determines what counts once.

### Sample internal plan instruction

The application derives this instruction for the payment attachment. The agent cannot supply it. If the right input were the raw payments table, the uniqueness check would fail before compilation.

```json
{
  "stage": "per_order",
  "operation": "left_join",
  "left": "orders_with_line_totals",
  "right": "payment_totals",
  "relationship": "order_payments",
  "key": ["po_id"],
  "right_unique_by": ["po_id"],
  "missing": {"paid_cents": 0},
  "output_key": ["po_id"]
}
```

Here `orders_with_line_totals` is the first attachment within the per-order calculation. The planner derives uniqueness from the input stages and verifies it against the actual key. A declaration in the instruction by itself is insufficient.

### Which values the compiler binds

| Binding | Value | Applies to |
|---|---|---|
| `approval_state` | APPROVED | Orders |
| `approval_start` | 2026-10-01 | Inclusive approval date |
| `approval_end` | 2027-01-01 | Exclusive approval date |
| `payment_state` | POSTED | Payment branch |
| `payment_end` | 2027-01-16 | Exclusive posting date for the full reporting day |

There is no Q4 posting filter in A04. For “payments posted during Q4,” use the posting interval from 1 October 2026 inclusive to 1 January 2027 exclusive, remove the approval window and omit the line branch unless another filter needs it. The January payment falls outside the interval. Expected paid amount is **$500**. If both date roles are requested, keep each condition in its own scope.

**A10 data change.** A separate test copy adds a posted $25 payment to PO-102 before the cutoff. The request, plan and bindings should stay the same. The result becomes **$1,500 approved, $825 paid and $675 outstanding**. This exposes hardcoded answers and stale result reuse.

## 6. Worked plans A02 and A03 · Top five above a threshold

> Rank the top five suppliers by approved value of Engineering orders above $5,000 that were approved in Q4 2026.

1. Select approved orders for the recorded ordering department Engineering in the same Q4 approval window.
2. Total all lines once per order. Keep orders strictly above **500,000 cents**. Do this before combining orders from the same supplier.
3. Sum the remaining order values by supplier ID. Attach supplier names. Sort by total descending, then supplier ID ascending, and take up to five groups.
4. For A03, change the grouping, label and tie-break key to buyer. Eligibility and order totals stay fixed. Neither plan needs payments or a product lookup.

### Separate ranking example

All orders below meet the department and date conditions. Each listed order has its own ID. This sample is separate from A04.

| Supplier | Buyer | Orders and lines in USD | Amount included |
|---|---|---|---:|
| S1 | B1 | One order with lines of 3,000 and 2,500 | 5,500 |
| S1 | B2 | One order of 5,100 | 5,100 |
| S2 | B1 | Two separate orders of 3,000 each | 0 |
| S3 | B2 | One order of exactly 5,000 | 0 |
| S4 | B2 | One order of 10,600 | 10,600 |

**By supplier**, S1 and S4 tie at $10,600. S1 appears first by ID. S2 and S3 have no eligible orders and do not appear. **By buyer**, B2 has $15,700 and B1 has $5,500. Both reports sum to **$21,200** before any limit removes groups. A separate case with more than five eligible groups should test truncation at a tie.

## 7. How compilation works

The application builds the statement from the checked plan using SQLAlchemy Core expressions. For A04, use one read-only statement with named common table expressions (CTEs) for the intermediate results. The CTEs describe logical stages within that statement. The system can show these stages without executing a separate query for every step.

| Plan instruction | SQLAlchemy Core translation |
|---|---|
| Read a modeled source | Resolve approved IDs to registered table and column objects. Use an explicit projection and source. |
| Apply a condition | Map each allowed operator to a fixed expression builder and use typed `bindparam` values. For a category membership test, use a correlated `exists` on the order ID. |
| Produce a total | Build the allowed arithmetic and aggregate expressions, group by the declared key and label the result. Use `cte` for a named intermediate relation. |
| Combine branches | Build `join` or `outerjoin` with an explicit approved key predicate. Coalesce missing payment totals to zero. Reject an accidental extra source or Cartesian join. |
| Summarize and rank | Project the requested measures and grouping keys. Apply the selected metric direction, stable ID tie-breaks and final limit. |

**Inputs the compiler controls.** Schema objects, relationship predicates, operators, aggregate functions, aliases and sort directions come from the approved registry and finite planner operations. Bind names follow stable semantic roles. Text values remain parameters. Reject unrecognized options, free-form SQL, raw expressions and missing conditions. The execution boundary accepts only the constructed read-only statement and its bindings. It never executes the displayed SQL string.

**Money and ranking.** Carry integer cents through line multiplication, sums, minima, maxima and balances. Flag a negative balance as an overpayment. For averages, carry the total and count separately and round half up only when displaying USD. If ranking by average, compare exact ratios before limiting. For this small prototype, the application can rank the final grouped numerator/count pairs using exact arithmetic, with stable ID tie-breaks. This transfers more grouped rows, but avoids ranking on rounded values. An empty selection yields count zero and no average.

**Determinism.** Pin the catalog and compiler revisions, target dialect, resolved dates, snapshot and access scope. Sort unordered dependencies and predicates by stable IDs. Preserve meaningful group and sort order. Assign explicit labels and deterministic parameter names. Under the same context and canonical specification, compare the same plan, SQL text and bindings in driver order. Test language interpretation separately. With changed data, the same query may correctly yield a different answer.

## 8. Verification and demo

| Check | Evidence to collect when implemented |
|---|---|
| A01, A07 | A unique employee lookup has no order join. Multiple candidates trigger clarification. No matches return a clear response. |
| A02, A03 | Confirm the $21,200 control total and stable tie ordering. Reject the exact $5,000 order. Both plans omit payments. |
| A04, A10 | Check intermediate keys, the unpaid order, equal payment amounts, the January boundary and the updated results in the second data copy. |
| A05, A06 | Repeat ten times with answer caching off. Compare intent, canonical specification, plan, SQL, bindings and ordered rows separately. |
| A08, A09 | No analytical execution on ambiguous relationships, unavailable allocations, invalid identifiers, extra fields or unsafe operations. Verify read-only access independently. |
| A11 | Show the question, interpretation, relevant relationships, row meaning, plan, compiled statement, safe demo bindings and results. Explain why each included source is needed. |
| A12 | Register a metric such as the largest order using the existing maximum reducer. Confirm eligibility and grouping rules are reused without compiler edits. |

**Presenter's walkthrough** — Start with the two-line, three-payment order. Show the six incorrect combinations, then the two separate totals. Explain why an order without a payment must survive. Change the date role to show $800 versus $500. Finally change supplier to buyer in the ranking example and show the unchanged $21,200 control total.

**Agreed decision** — Use explicit relationship roles, stage-by-stage row keys and one compiler for all three request shapes. The next design step combines this with the user interface, model integration, execution boundary, evaluation and deployment path.

### Technical references

The design uses SQLAlchemy Core's [selects, joins and common table expressions](https://docs.sqlalchemy.org/en/20/core/selectable.html), [bound values](https://docs.sqlalchemy.org/en/20/core/sqlelement.html#sqlalchemy.sql.expression.bindparam) and [existence checks](https://docs.sqlalchemy.org/en/20/tutorial/data_select.html#exists-subqueries).
