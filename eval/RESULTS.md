# Evaluation evidence

All evaluations use synthetic procurement records; historical natural-language evaluation was conducted with Claude Sonnet 4.6 on Amazon Bedrock and the local deterministic engine, not the public hosted service.

| Evidence at the time | Result |
|---|---:|
| [Initial local live run, Dec 23](live_evaluation_033.json) | 49/50, 10/10 fresh repeats |
| [Local live rerun, Dec 23](live_evaluation_034.json) | 50/50, 10/10 fresh repeats |
| [Reviewed local live regression, Dec 23](live_evaluation_035.json) | 50/50 |
| [Additional focused local live cases, Dec 23](review_polish_035.json) | 15/15 |
| [Historical local browser rehearsal, Dec 24](demo_rehearsal_042_browser.json) | 13/13 actions |
| [Current-location behavior and Q4 regression, Dec 24](location_044_live.json) | 5/5 targeted checks; four actual model calls |
| Local full automated suite after hosted gate, Dec 24 | 81 tests and 19 subtests |

The initial miss was a safe refusal rather than an incorrect financial result; the restricted public intent vocabulary was clarified and the full rerun passed.

The reviewed 50-question live regression observed median 1.237 s and p95 1.831 s local end-to-end question latency (including application-only clarification). This is not a hosted latency or load benchmark. The original fresh-repeat experiment independently compared the validated specification, plan, compiled SQL/bindings and ordered rows across 10 repeated questions; no answers were cached.

**Historical changes:** the earlier browser rehearsal requested clarification for the phrase “Where is Kiran from?”. The current version intentionally answers recorded residence directly, and still rejects birthplace/origin. The current focused checks record this behavior. The current [50-case oracle](cases.json) reflects the revised requirement; previous measured files have not been rewritten to pretend a new full run.

## Repeat the evaluation

Run the automated suite and four snapshot checks locally without cloud calls:

```bash
python -m pytest -q -p no:cacheprovider
python -B scripts/seed_demo.py --check
```

For a fresh live evaluation, configure your own authorized AWS session and model as described in [the README](../README.md), then:

```bash
python -m scripts.live_evaluate --output eval/new_run.json --repeat 10
```

This can make up to 60 synthetic question attempts and consume AWS inference credits; choose a new output file to preserve evidence. Results are scoped to the fixture questions and observed system version, not a claim of general accuracy or production readiness.
