# IntentBI | Conversational procurement analytics

**Design and implementation overview**

**Agreed architecture.** Run one local Python application with a Streamlit interface, a client-side Amazon Bedrock tool and a read-only SQLite database. Claude interprets a question. The application validates that interpretation, decides how to retrieve the data and formats the answer directly from the result. The only remote dependency for a normal question is model inference.

This architecture note describes the design, implementation boundaries and expected behavior. See [evaluation](eval/RESULTS.md) for dated measured evidence.

## 1. System boundary

The demo has one user, synthetic procurement data and a fixed reporting date of **15 January 2027**. All money is in **USD**. The application stores amounts in integer cents and interprets dates in Toronto business time.

```mermaid
flowchart TD
    U["Streamlit question and controls"] --> R["Request coordinator"]
    Y["Versioned YAML catalog"] -->|"Public business vocabulary"| R
    R -->|"New question and tool definition"| B["Claude on Amazon Bedrock"]
    B -->|"Proposed arguments or clarification"| V["Validate and resolve"]
    R -->|"Rerun saved intent"| V
    Y -->|"Private mappings and rules"| V
    V -->|"Needs clarification or unsupported"| U
    V -->|"Canonical QuerySpec"| P["Deterministic planner"]
    Y -->|"Declared relationships"| P
    P -->|"Checked QueryPlan"| C["SQLAlchemy Core compiler"]
    C -->|"Statement and typed bindings"| X["Read-only executor"]
    X --> D[("SQLite snapshot")]
    D -->|"Rows"| F["Format answer and evidence"]
    F --> U
```

| Boundary | What crosses it | What stays behind |
|---|---|---|
| Browser to application | Question, candidate choice or a request to rerun a previous turn | Server-owned identity, active snapshot, validated specifications and connections |
| Application to Bedrock | User question, allowed business vocabulary, tool definition, reporting context and any necessary confirmed business terms | Database schema, private metric formulas, SQL, binding values, database rows and credentials |
| Application to SQLite | Only a compiler-built read statement and separately bound values | Chat instructions, model responses and editable SQL text |
| Application to demo screen | Answer, human-readable interpretation and an optional technical trace for synthetic data | Secrets, private model reasoning and unfiltered provider errors |

Names or amounts typed into the question can appear in the model input. Use synthetic prompts throughout the demo. Keep the local process responsible for execution. A second model call to rewrite numerical results would add latency and a second opportunity to change a correct answer.

## 2. A single request from start to finish

### Startup

Load the pinned catalog and validate its IDs, relationships, metric dependencies and mappings against the expected schema. Build the agent's public catalog from an allowlist. Check the database identity and reporting date, open the database read-only and show the active mode. A missing snapshot or incompatible catalog disables execution. A separate development command will prepare and validate synthetic data before the demo.

### A04 · Supplier balances

> For orders approved in Q4 2026, show approved order value, payments to date and outstanding balance by supplier.

| Stage | Expected behavior | Evidence on screen |
|---|---|---|
| 1. Submit | Create a turn ID and capture the active data, catalog and access context. | Original question, snapshot date and USD |
| 2. Interpret | Submit the question and the public `query_business_data` tool through Bedrock Converse. Accept one candidate `analyze` request. | Requested measures, supplier grouping and `approved_in = 2026-Q4` |
| 3. Resolve | Strictly validate arguments, permissions and metric compatibility. Expand the calendar window and reporting cutoff. Construct the canonical `QuerySpec`. | Approved Oct 1–Dec 31, 2026. Payments included through Jan 15, 2027. |
| 4. Plan | Select eligible orders. Total lines per order. Separately sum posted payments per order. Preserve orders without payments. Group by supplier ID. | Two branches, each unique by order ID, and a left join for payments |
| 5. Compile | Build one statement with named intermediate results and typed parameters. | SQL preview from the execution statement, with demo bindings shown separately |
| 6. Execute | Read the two-order fixture. Derive approved, paid and outstanding amounts in cents. | 150,000 approved, 80,000 paid and 70,000 outstanding in cents |
| 7. Present | Format typed results with deterministic templates and return the interpretation, table and trace together. | **$1,500 approved · $800 paid · $700 outstanding** |

The order window ends before 1 January 2027. The payment cutoff ends before 16 January 2027. Changing the question to “How much was paid during Q4?” moves the date restriction to the posting date and removes the order approval window. The January payment drops out and the expected answer becomes **$500**.

The application can display planned keys and operations without executing extra SQL. It must only label row counts as observed when it actually measured them. The six-row mistake in the two-line, three-payment example is a worked comparison, never an additional unsafe query run against the live database.

## 3. Bedrock and conversation control

Use a small adapter around the non-streaming Converse API with client-side tool use. Configure the region and a tool-capable Claude model or inference profile outside the source code. Verify access and model support in Step 9. Do not assume that tool forcing is available.

- **One new question** normally produces one model request. Supply a single tool with the agreed `lookup`, `list` and `analyze` argument shapes. The application owns the tool implementation.
- **One valid tool request** enters Pydantic validation. Accept only the configured tool name. Reject extra keys, unexpected tool calls, incomplete output or multiple competing requests. Do not run a partial request.
- **When Claude returns no tool call**, allow a recognized reason to select an application-owned clarification or limitation message. Free-form model prose never becomes a database answer. An unrecognized response prompts a rephrase.
- **A resolved question** ends with local rendering. Do not send result rows or SQL back to Claude. Treat each fresh question as a new inference request. For a follow-up such as “group that by buyer,” include only the previous approved business choices necessary to interpret it and revalidate the new request.
- **An ambiguous identity** may require one preliminary lookup through the same compiler and executor. With two employees named Alex, return limited distinguishing labels and server-owned choices. Bind the selected candidate to its pending turn and validate it again. Only then retrieve the requested facts. A choice from a different turn or data snapshot is invalid.

**A valid tool call can still be wrong.** Check known ambiguous phrases against the original question before execution. If the user asks “How much did we spend in Q4?” without specifying commitments or payments, offer two explicit choices even if the model picked a plausible metric. In this fixture, approved orders give $1,500 and payments posted in Q4 give $500. Preserve the choice with the pending turn and rebuild the specification. Checkpoint 044 also normalizes a standalone “Where is X from?” to a current-residence question before interpretation, without a second model call. Explicit birthplace/origin is unavailable; duplicate identities still follow the existing selection flow. These targeted checks cannot catch every misunderstanding, so keep the interpretation visible and evaluate it independently.

### Request state

```mermaid
flowchart TD
    S["Question submitted"] --> V["Interpret and validate"]
    V -->|"Ambiguous"| A["Await selection"]
    A -->|"Valid selection"| C["Recheck scope and intent"]
    A -->|"Cancel or stale turn"| X["Clear pending request"]
    V -->|"Supported"| C
    C -->|"Valid"| R["Plan, compile and read"]
    V -->|"Unsupported or invalid"| N["Explain and stop"]
    C -->|"Invalidated"| N
    R -->|"Rows or empty set"| D["Show outcome and trace"]
    R -->|"Failure"| E["Show error for this turn"]
```

Keep the active turn, pending choices and last successful specification in server-side session state. A screen refresh or a widget rerun must never submit a previous question automatically. If session state is lost, start a clean session. Each deliberate new submission gets a new attempt ID. Display every outcome next to its own question.

## 4. User experience

Use one screen with a prominent question field and answer. Put a short interpretation directly above the result and keep the evidence expandable.

| Screen area | Content |
|---|---|
| Header | Centered **IntentBI** and Conversational Analytics with Deterministic SQL. Live Bedrock is the only visible mode; financial answers retain currency/date context. Offline verification remains CLI and tests. |
| Question | Editable English question, optional examples, submit and reset. Example buttons populate the input only. |
| Interpretation | Business measures, grouping, date role, cutoff and applied filters. A correction starts a new turn. |
| Answer | A fact, a table or an explicit clarification. Format money consistently, preserve zero paid amounts and flag negative outstanding balances. |
| Evidence | Separate views for the submitted arguments, canonical specification, join plan, SQL and safe bindings, result rows and elapsed time. |

### Two repeatability controls

| Action | Model | Planner, compiler and database | What it demonstrates |
|---|---|---|---|
| **Ask again** | Fresh interpretation of the same original question with the same starting context | Run again if the request validates | Whether the model selects the same meaning across attempts |
| **Rerun validated query** | No model call | Load the server-held specification, recheck context and permissions, rebuild the plan and statement, then read again | Whether the engine reproduces the statement, bindings and result under fixed conditions |

Neither action serves a cached answer. A validated specification can still represent the wrong question. Show **meaning**, **plan**, **statement and bindings**, and **ordered results** as separate comparisons. Exclude timestamps, latency and request IDs from equality checks. If the context changes, invalidate the old turn and require a fresh request.

For A10, run a controlled comparison in two isolated test contexts with the same catalog, access scope and reporting date. Only the second data copy adds a posted $25 payment. Revalidate the same business request against each copy. Expect the same query with $825 paid and $675 outstanding in the second copy. The live application never writes to either database.

## 5. Component and folder plan

The prototype uses a single repository and one application process. Separate responsibilities through Python modules. These are the core implementation paths.

| Project path | Responsibility |
|---|---|
| `app.py` | Streamlit controls, session state and results. Delegate work to one application service. |
| `src/service.py` | Coordinate a turn, validate prior selections, manage comparisons and return one typed outcome. |
| `src/bedrock.py` | Build the Converse request from allowed inputs, parse the response and report provider failures. No database access. |
| `catalog/procurement.yaml` and `src/catalog.py` | Versioned definitions, startup checks and public versus private catalog views. |
| `src/contracts.py` and `src/resolve.py` | Request types, entity resolution, dates, units, compatibility, clarifications and canonical `QuerySpec`. |
| `src/planner.py` | Produce a `QueryPlan` with dependencies, row keys, approved edges and aggregation stages. |
| `src/compiler.py` | Translate approved operations into SQLAlchemy Core statements, bindings and result instructions. |
| `src/executor.py` | Own the read-only connection, execute the approved statement, enforce limits and return typed rows. |
| `src/presentation.py` | Format dollars and dates, summarize the interpretation, redact trace data and compare attempts. |
| `scripts/seed_demo.py` and `data/` | Reproducible synthetic snapshot preparation, kept outside the application execution path. |
| `tests/` and `eval/` | Rule and integration checks, independently calculated expected answers and separate live model evaluations. |

### Startup, execution and error rules

Open the prepared SQLite file using read-only URI mode through SQLAlchemy. Check that the actual connection rejects writes in an isolated test. Use a configured database path and approved statement objects. The SQL preview is for inspection only. Set bounded model and database timeouts, constrain result sizes and indicate truncation. Apply limits after the correct aggregation and ordering stages.

| Situation | User-facing behavior |
|---|---|
| Two matching employees or unclear meaning of “spend” | Ask one focused question. Do not run the unresolved business query. |
| No such employee | Report no matching employee. |
| Eligible order with no payments | Preserve the order and display $0 paid. |
| No qualifying orders | Report an empty set and count zero. Leave the average undefined. |
| Unsupported allocation, unknown field or unsafe join | Explain the limitation or reject the request. Never drop a condition or request fallback SQL. |
| Bedrock unavailable, throttled or malformed response | Identify the failed interpretation. Offer a deliberate retry. Keep offline tests explicitly labeled and separate. |
| Database unavailable or timed out | Report execution failure for this turn. Do not substitute zeros or the previous answer. |

Record the turn ID, mode, revision, snapshot identifier, outcome, stage durations, row count when measured and a safe failure code. Keep questions, raw values, credentials and unrestricted result rows out of routine logs. The synthetic demonstration can show safe details in the session-specific evidence panel.


## Deployment boundary

The UI can run locally. For a short hosted synthetic-data demo, the application includes an opt-in reviewer access gate and per-process request cap. Use HTTPS, a narrowly scoped runtime role, no embedded credentials and keep access codes outside the repository. This is not enterprise-grade identity or authorization.
