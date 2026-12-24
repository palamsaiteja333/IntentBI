# IntentBI | Semantic model and agent tool contract

**Step 6 · Locked · 23 December 2026**


## 1. What the user should be able to verify

> For orders approved in Q4 2026, show approved value, payments to date and outstanding balance by supplier.

The interface should explain its interpretation before showing the numbers.

> I selected orders approved from October 1 through December 31, 2026. I included posted payments through January 15, 2027, kept unpaid orders and grouped the amounts by supplier. All amounts are in USD.

The example supplier has **$1,500 approved, $800 paid and $700 outstanding**. A different question, “How much was paid during Q4 2026?”, gives **$500**. The $300 paid in January belongs to a Q4 order. The question determines which date to filter.

## 2. One catalog with two views

Maintain a single versioned YAML definition. Derive the agent's vocabulary from an explicit list of public properties. Keep physical mappings and calculation rules inside the application. This avoids maintaining separate, potentially inconsistent definitions in a prompt and in code.

| Information | Visible to the agent | Private to the application |
|---|---|---|
| Vocabulary | Business IDs, labels, descriptions, clear synonyms, valid combinations and units | Physical tables, column names, key mappings and relationships |
| Measures | What a metric means, available filters and permitted groupings | Calculation, source level, aggregation, required statuses, treatment of missing values |
| Dates | Creation, approval, posting, calendar periods and displayed snapshot date | Resolved start and end dates, cutoff enforcement and Toronto date rules |
| Execution | Tool arguments and safe result or clarification | Validated query specification, permissions, query plan, SQL, bindings and database connection |

```mermaid
flowchart TD
    C["Versioned business catalog"] --> V["Public terms and choices"]
    V --> A["Agent proposes a request"]
    A --> B{"Valid and unambiguous?"}
    C -->|"Private business rules"| B
    B -->|"Yes"| Q["Application creates QuerySpec"]
    B -->|"Unclear"| H["Ask one focused question"]
    B -->|"Unsupported or invalid"| X["Explain or reject"]
    Q --> P["Step 7 planner"]
```

### Example catalog excerpt

This excerpt shows how the application could define one measure and one relationship. Only the explicitly public metric properties are eligible for the agent catalog. The nested private properties describe operations from a fixed vocabulary.

```yaml
revision: procurement.v1
currency: USD
metrics:
  posted_payments:
    public:
      label: Posted payments
      aliases: [amount paid, payments made]
      unit: USD
      group_by: [supplier, buyer, department, order]
      date_filters: [created_in, approved_in, posted_in]
    private:
      source: payments
      row_key: payment_id
      field: amount_cents
      include: {payment_status: POSTED}
      event_date: posted_on
      reduce: sum
      per: po_id
      missing_payment_cents: 0
relationships:
  order_payments:
    parent_key: purchase_orders.po_id
    child_key: payments.po_id
    children_per_parent: zero_or_many
```

Each catalog revision must resolve all field references, metric dependencies and public IDs. Reject duplicate IDs, missing references, circular metric definitions, unknown operations and unapproved relationships. An ambiguous term such as “spend” belongs in the clarification rules. Never register it as a unique metric synonym.

## 3. Approved meanings the catalog must preserve

The IDs below identify the agreed business metrics. A **dimension** groups the output. A **measure** states what to calculate. The **grain** of a value is the level at which it counts once, such as one order, one line or one payment.

| Public metric ID | What the user means | Internal rule |
|---|---|---|
| `approved_order_value` | Total value of approved orders | For each approved order, sum quantity times unit price in cents across all lines. Sum the selected orders once each. |
| `approved_line_value` | Value of matching products or categories | Sum only the qualifying lines of approved orders. This is the line-level view of approved value. |
| `posted_payments` | Payments made | Count each posted transaction once through the cutoff, with an optional posting window. Equal amounts are legitimate. |
| `outstanding_balance` | Amount still owed | Approved value less all posted payments to the cutoff for the same orders. Preserve and flag negative balances. |
| `order_count` | Number of qualifying orders | Count distinct order IDs. A standalone count uses the requested status or all statuses. When combined with approved amounts it counts the same approved orders. |
| `average_order_value` | Mean approved order size | Divide the sum of complete approved order values by the distinct qualifying order count. Round only the displayed average, half up to cents. |
| `smallest_order_value`, `largest_order_value` | Smallest or largest approved order | Take the minimum or maximum after totaling each complete order. |

### Dimensions, lookups and relationships

| Business concept | Application mapping | Meaning or restriction |
|---|---|---|
| Employee | `employees` by `employee_id` | Match first or full name. Expose residence, recorded experience and current department. A person can have zero orders. |
| Supplier | `suppliers` by `supplier_id` | Match the supplier name and expose its registered location. Group by ID and display the label. |
| Order and buyer | `purchase_orders.po_id` and `purchase_orders.buyer_id` | One buyer per order. Resolve buyers against employee IDs. |
| Department | `purchase_orders.ordering_department` | Historical ordering department for analysis. Employee lookup uses `employees.department` for the current department. |
| Product and category | `products.product_id` and `products.category` | Group matching lines. A product has one category in this snapshot. |
| Order lines | `purchase_order_items` by `(po_id, line_no)` | Each line contributes once at its captured price. |
| Payment | `payments` by `payment_id` | Each transaction applies to an entire order. There is no per-product allocation rule. |

The private catalog declares exactly the five approved references. An order references one employee and one supplier. A line references one order and one product. A payment references one order. Each order requires at least one line and may have zero payments. The agent cannot add paths or supply relationships.

| Public meaning | Private source |
|---|---|
| Employee residence and experience | `employees.current_city`, `current_region`, `current_country` and `experience_years` |
| Supplier registered location | `suppliers.city`, `region` and `country` |
| Order creation, approval and status | `purchase_orders.created_on`, `approved_on` and `approval_status` |
| Value of one line | `purchase_order_items.quantity` multiplied by `unit_price_cents` |
| Payment value, posting date and status | `payments.amount_cents`, `posted_on` and `payment_status` |

## 4. One agent tool, three request shapes

The tool is `query_business_data`. The required `kind` selects exactly one shape. Each shape accepts only the keys listed below. The agent can ask a clarifying question or explain a limitation without calling the tool.

| Kind | Required arguments in addition to `kind` | Optional arguments |
|---|---|---|
| `lookup` | `entity` is employee or supplier. `name` is nonblank text. `attributes` is a nonempty list of permitted facts for that entity. | None |
| `list` | `field` is supplier or product. `filters` identifies a buyer for suppliers, or a supplier for products. | None |
| `analyze` | `metrics` is a nonempty list of public metric IDs. | `group_by`, `filters`, `sort`, `limit` |

Use strict types and reject unexpected properties at every level. Arrays have unique members. No shape accepts SQL, code, formulas, join keys, table names, arbitrary operators, version overrides or raw expressions. Treat text values only as data. The application supplies the model revision, snapshot, currency and access context.

### Lookup and list examples

```json
{
  "kind": "lookup",
  "entity": "employee",
  "name": "Kiran",
  "attributes": ["residence", "years_of_experience"]
}
```


```json
{
  "kind": "list",
  "field": "supplier",
  "filters": {"buyer": "Kiran"}
}
```


### Analysis fields

| Argument | Allowed form |
|---|---|
| `group_by` | Ordered list from `supplier`, `buyer`, `department`, `order`, `product`, `category`. Omit for a single total. Product and category breakdowns require `approved_line_value` alone. |
| `filters` | Object of distinct keys from the table below. All conditions must hold. Omission means no extra restrictions beyond the metric rules and snapshot. |
| `sort` | An object with `metric` equal to a selected metric and `direction` equal to `asc` or `desc`. Sort on exact values. Break ties by the stable grouping keys in ascending order. Without an explicit sort, use ascending group keys. |
| `limit` | Positive whole number for a ranked group result. Require a sort and at least one grouping field. Return at most that many groups. |

| Filter keys | Accepted values and scope |
|---|---|
| `buyer`, `supplier`, `department` | One nonblank business name each. Resolve identities before analysis. Department means the department on the order. |
| `status` | One of `draft`, `pending`, `approved`, `rejected` for order approval. Reject a status conflicting with an approved-only measure. Payment totals always use posted transactions. |
| `created_in`, `approved_in`, `posted_in` | A calendar year such as `2026` supplied as text, a quarter such as `2026-Q4`, `last_year`, or a pair of inclusive ISO dates in `from` and `through`. Resolve each against its own date role. |
| `order_value` | Object with `op` from `gt`, `gte`, `eq`, `lte`, `lt` and `usd` as an unsigned decimal string with up to two fractional digits. Compare the whole order before grouping. |
| `line_category`, `line_product` | Select matching lines for `approved_line_value` only. |
| `contains_category`, `contains_product` | Require an order to include at least one match, retaining the whole qualifying order. Use only for explicit whole-order questions. Do not combine with line filters. |

### Ranking example · A02 and A03

```json
{
  "kind": "analyze",
  "metrics": ["approved_order_value"],
  "group_by": ["supplier"],
  "filters": {
    "department": "Engineering",
    "approved_in": "2026-Q4",
    "order_value": {"op": "gt", "usd": "5000.00"}
  },
  "sort": {"metric": "approved_order_value", "direction": "desc"},
  "limit": 5
}
```

The application converts $5,000.00 to exactly 500,000 cents. One order with lines of $3,000 and $2,500 qualifies. Two separate $3,000 orders do not. To rank buyers instead, change only the grouping to `buyer`. Neither question needs a payment calculation.

## 5. From a question to a validated specification

### Agent request · A04

```json
{
  "kind": "analyze",
  "metrics": ["approved_order_value", "posted_payments", "outstanding_balance"],
  "group_by": ["supplier"],
  "filters": {"approved_in": "2026-Q4"}
}
```

### Application-owned QuerySpec · illustrative canonical form

```json
{
  "kind": "analyze",
  "revision": "procurement.v1",
  "snapshot": "2027-01-15",
  "currency": "USD",
  "metrics": ["approved_order_value", "outstanding_balance", "posted_payments"],
  "group_by": ["supplier"],
  "order_scope": {
    "status": "APPROVED",
    "approval_window": {"start": "2026-10-01", "end_exclusive": "2027-01-01"}
  },
  "payment_scope": {
    "status": "POSTED",
    "end_exclusive": "2027-01-16"
  },
  "sort": [{"key": "supplier", "direction": "asc"}]
}
```

Only trusted application code creates this object. The application verifies public IDs, normalizes filters, resolves entity references, applies status rules, converts USD to cents and expands dates. Canonicalize unordered selections and retain display order separately. Keep meaningful grouping and sort order. Use the validated specification and the same execution context for repeatability checks.

The metric definitions tell the planner that payment totals cannot multiply order lines, both $300 payments count and PO-102 remains in the answer with zero paid. The planner will choose the physical execution steps in Step 7.

### Change the meaning by changing one date role

```json
{
  "kind": "analyze",
  "metrics": ["posted_payments"],
  "filters": {"posted_in": "2026-Q4"}
}
```

Here the posting window ends before 1 January 2027. The order approval quarter is unrestricted. To isolate the difference in the demo, keep this request and replace just `posted_in` with `approved_in`. The expected payment total changes from $500 to $800.

## 6. Validation and result handling

Apply the following checks before passing an analytical request to the planner.

1. **Check structure.** Use strict Pydantic models for the three request shapes, including nested objects. Reject malformed or unknown fields. Never silently remove an invalid filter or reinterpret an unsupported metric.
2. **Check meaning.** Verify measures and dimensions against the catalog. Require approval for approved values, posted payments and balances. An approval window implies approved orders. An order count combined with financial measures must describe that same order set. Decline a mix of line measures and order or payment measures in v1.
3. **Check timing.** Use Toronto business dates. Reject impossible or reversed dates. Convert inclusive ranges to an exclusive next-day boundary. Apply the snapshot cutoff and disclose any partial reporting period. Treat a wholly future range as unsupported and explain the coverage limit. Allow `posted_in` only when the sole measure is `posted_payments`. It can be combined with an order approval window. For a balance or mixed report that also requests a payment period, ask whether the user wants payments during the period or a balance through the cutoff.
4. **Resolve names and scope.** Resolve unique names to stable IDs using controlled lookups. Preflight lookups may run through the same approved path. If there are multiple matches, ask which one before retrieving the requested facts. Retain the pending request and bind the chosen candidate. Do not let free text override the candidate list or access scope.
5. **Create the specification or stop.** The application may pass a validated specification to the planner, ask a question, or decline with a reason. Validate access at execution. Never fall back to model-written SQL.

### Expected outcomes for the same two orders

| User request | Intended interpretation | Expected response |
|---|---|---|
| What was the value of cables ordered? | `approved_line_value` with `line_category` equal to Cables | $600 for matching lines. |
| What was the value of orders containing cables? | `approved_order_value` with `contains_category` equal to Cables | $1,000 for all lines of PO-101. |
| How much was paid specifically for cables? | No allocation rule for a payment across lines | Explain that limitation. Offer payments on whole orders containing cables. Wait for confirmation. |
| Yes, show payments on those whole orders. | `posted_payments` with the confirmed `contains_category` filter | $800, explicitly labeled as payments on qualifying orders. |
| How much did we spend in Q4? | “Spend” has two possible meanings | Ask “Do you mean the value of orders approved in Q4 or payments posted in Q4?” |
| What is our projected revenue? | No revenue forecast measure | Explain that the catalog has no forecast data. |

### Tool response contract

| Outcome | Return to the user or agent |
|---|---|
| `ok` | Confirmed interpretation, labeled fields, typed values, units and effective dates. Render amounts deterministically from cents. The demo panel can show the plan and SQL separately. |
| `clarify` | One question and permitted choices. Examples include duplicate employees named Alex or an unspecified meaning of spend. |
| `no_match` | No matching person, supplier or other entity. Do not infer an identity. |
| `empty` | A valid filter matched no orders. Show count zero and no average. A real unpaid order instead contributes zero paid. |
| `unsupported` | Missing business rule, unavailable data or incompatible grouping. Explain the gap without inventing an answer. |
| `invalid` | Malformed input, unknown identifier or prohibited override. Stop before the analytical query. |
| `error` | Execution failed. Report the failure without returning misleading zeros, private connection details or a guessed number. |

**Limit of validation** — A well-formed request can still represent the wrong question. For example, the agent could select “orders containing cables” when the user asked about cable line value. Surface the interpretation, make correction easy and score this as an interpretation error. Reproducible SQL alone cannot detect it.

## 7. Review and later verification

| Acceptance checks | What to verify during implementation |
|---|---|
| A01, A07 | Unique, absent and duplicate employees, plus a buyer without orders. |
| A02, A03 | Order-level threshold, stable top five and regrouping by buyer without changing eligibility. |
| A04, A10 | Expect $1,500 ordered, $800 paid and $700 outstanding. The extra $25 in the separate copy gives $825 paid and $675 outstanding. |
| A05, A06 | Repeat with caching disabled. Compare the interpreted meaning, canonical specification, compiled SQL, bindings and returned values separately. |
| A08, A09 | Reject payment allocation by category, unavailable forecasts, unknown properties, raw SQL and attempted join overrides. |
| A11 | Show the plain-language interpretation first. Let reviewers inspect the structured request, approved specification and later execution details. |
| A12 | Add a catalog entry for the largest complete order using an existing maximum operation. Confirm the public choices update without editing the compiler. |

**Agreed decision** — Use one versioned catalog and one typed tool with three request shapes. Keep approval and posting dates separate. Distinguish line-level filtering from whole-order selection. Step 7 covers join selection, aggregation planning and SQL compilation.
