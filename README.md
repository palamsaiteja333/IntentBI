# IntentBI
**Conversational analytics with deterministic SQL**

A compact proof of concept for trustworthy procurement analytics. The language model interprets a question into a restricted JSON business request, while deterministic application code validates the request, chooses approved relationships, builds parameterized SQL with SQLAlchemy Core, and renders the retrieved data. The model has no SQL-generation or physical-join tool and never receives query results for rewriting.

> All database subjects, suppliers, orders, payments and test values are synthetic. The fixed reporting cutoff is January 15, 2027 (America/Toronto); amounts are USD.

## Why deterministic execution matters

A two-line order with three payment rows creates six combinations in a naïve join. Summing the duplicated rows gives incorrect results even if the SQL is syntactically valid. IntentBI sums each collection at the order grain first, then combines those totals and groups by supplier.

| Order | Approved line total | Posted payments | Outstanding |
|---|---:|---:|---:|
| PO-101 | $1,000 | $800 | $200 |
| PO-102 | $500 | $0 | $500 |
| **Total** | **$1,500** | **$800** | **$700** |

## Architecture

```mermaid
flowchart LR
 Q["Business question"] --> B["Claude / Bedrock"]
 B -->|"Restricted JSON"| V["Validate & resolve"]
 V -->|"Canonical QuerySpec"| P["Deterministic planner"]
 P --> C["SQLAlchemy compiler"]
 C -->|"Parameterized SELECT"| D["Read-only SQLite"]
 D -->|"Typed rows"| F["Deterministic answer"]
 F --> E["Answer & evidence"]
 Y["Versioned YAML catalog"] --> V
 Y --> P
```

The public catalog exposes approved business metrics, dimensions and filters; physical mappings and relationship rules remain inside the engine. Unknown or unsupported combinations fail closed. The presenter produces answers directly from typed result rows.

See [architecture](ARCHITECTURE.md), [database design](DATABASE_DESIGN.md), [semantic model](SEMANTIC_MODEL.md) and [query planner](QUERY_PLANNER.md).

## Quick start (offline, no AWS account)

Use Python 3.12 with a version of SQLite supporting STRICT tables.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-live-lock.txt
python -B scripts/seed_demo.py --check
python -m pytest -q -p no:cacheprovider
python -m scripts.offline_demo
```

The offline demonstration exercises the existing planner and compiler with known typed requests. It does not claim live language-model interpretation. The four snapshots are included and can be independently checked against `scripts/seed_demo.py`.

## Live interactive interface

Configure your own authorized AWS session using the standard AWS SDK credential chain, select a supported region/model and then run:

```bash
export AWS_REGION=us-east-2
export TIGER_BEDROCK_MODEL_ID=us.anthropic.claude-sonnet-4-6
# If using a named AWS CLI profile, set AWS_PROFILE to your own profile name.
python -m streamlit run app.py --server.address 127.0.0.1 --server.port 8501 --server.headless true --browser.gatherUsageStats false
```

Open http://localhost:8501. The visible UI uses live Bedrock; authorized requests may incur inference charges. Never add AWS credentials or hosted review codes to GitHub.

### Suggested questions

| Dataset | Ask | Expected behavior |
|---|---|---|
| Procurement finances | Where is Kiran from? | Recorded residence: San Ramon, California, US |
| Procurement finances | For orders approved in Q4 2026, show approved order value, payments to date and outstanding balance by supplier. | Summit Signal: $1,500 / $800 / $700 |
| Procurement finances | How much was paid during Q4 2026? | $500 (payment-date scope) |
| Procurement finances (updated payment) | Repeat the supplier financial question | $1,500 / $825 / $675 |
| Supplier & buyer rankings | Rank the top five suppliers by approved value of Engineering orders above $5,000 in Q4 2026. | Summit Signal and Harbor Circuit tie at $10,600 |
| Procurement finances | How much was paid specifically for cables in Q4 2026? | Explain that product-level allocation is unsupported |
| Procurement finances | Where does Alex live? | Disambiguate two matching synthetic employee records |

Expand **How this answer was generated** to see the actual business request, validated specification, plan, compiled SQL, bindings, and result rows.

- **Ask again:** fresh AI interpretation of the same question, followed by deterministic execution if valid.
- **Rerun validated query:** no new model inference; re-executes the validated business request.
- The comparison distinguishes validated intent, plan, SQL and bindings, and ordered results. Neither control returns a cached answer.

## Evaluation

- **81 automated tests and 19 subtests passed** locally at the public source snapshot; the staged source can be tested independently.
- The December 23/24 historical 50-case live regression reached 50/50 and 10/10 fresh repeatability tests. The earlier version reached 49/50; the safe refusal was investigated and corrected.
- A later focused live regression for the revised residence behavior passed 5/5, including four real model calls and one application-only refusal.

These are measured results on the defined synthetic fixture cases, not universal language-model accuracy or a production throughput benchmark. Historical evidence files preserve the prior implementations and expected behavior. See [evaluation results](eval/RESULTS.md).

## Project layout

| Path | Responsibility |
|---|---|
| `app.py` | Streamlit interface, evidence and repeat controls |
| `src/bedrock.py`, `src/coordinator.py` | Restricted intent boundary |
| `catalog/`, `src/catalog.py` | Versioned business definitions and approved mappings |
| `src/contracts.py`, `src/resolve.py` | Validation, name resolution and canonical specification |
| `src/planner.py`, `src/compiler.py` | Deterministic relationship planning and SQL compilation |
| `src/executor.py`, `src/service.py`, `src/presentation.py` | Read-only execution, orchestration and answer formatting |
| `data/`, `scripts/seed_demo.py` | Synthetic data snapshots and independent validation |
| `tests/`, `eval/` | Offline checks and dated live evaluation evidence |

## Limits

This prototype is deliberately narrow: read-only relational procurement analytics over a curated semantic catalog. It does not support arbitrary SQL, database writes, product-level payment allocation, arbitrary schemas or forecasting. New physical tables, joins and unsupported aggregation grains require reviewed changes to deterministic code as well as configuration. Interpretation of unforeseen wording can still fail; inspect the evidence and clarify when necessary. Production rollout would require enterprise authentication, authorization, auditing, warehouse integration and concurrency/scale testing.

Temporary deployment credentials, account-specific deployment files and the private review URL are intentionally not included.
