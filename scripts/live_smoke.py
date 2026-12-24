"""Two real, synthetic questions. Run only after configuring credentials."""
import json
import os
from pathlib import Path
from src.bedrock import BedrockInterpreter
from src.coordinator import QuestionCoordinator
from src.service import BusinessService

ROOT = Path(__file__).resolve().parents[1]
CASES = [
    ("A01", "Where does Kiran live and how many years of experience does he have?",
     {"residence":"San Ramon, California, US","years_of_experience":20}),
    ("A04", "For orders approved in Q4 2026, show approved order value, payments to date and outstanding balance by supplier.",
     {"approved_order_value":150000,"posted_payments":80000,"outstanding_balance":70000}),
]

def main():
    service=BusinessService(ROOT/"data"/"financial.sqlite")
    evidence=[]
    try:
        interpreter=BedrockInterpreter.from_aws(service.catalog)
        coordinator=QuestionCoordinator(service,interpreter)
        print("LIVE Bedrock | synthetic fixture |",interpreter.model_id)
        for case,question,expected in CASES:
            outcome=coordinator.ask(question)
            passed=(outcome.status=="ok" and len(outcome.rows)==1
                    and all(outcome.rows[0].get(k)==v for k,v in expected.items()))
            print(case, "PASS" if passed else "FAIL", outcome.answer)
            evidence.append({"case":case,"question":question,"passed":passed,
                             "status":outcome.status,"answer":outcome.answer,"rows":outcome.rows,"trace":outcome.trace})
            # Avoid repeated billable requests if the first attempt fails.
            if not passed:break
    except Exception:
        print("Live configuration failed; check approved region, model ID, and credential provider.")
    finally:
        service.close()
    result={"mode":"live_bedrock","region":os.environ.get("AWS_REGION"),
            "model":os.environ.get("TIGER_BEDROCK_MODEL_ID"),"cases":evidence}
    directory=ROOT/"eval"
    directory.mkdir(exist_ok=True)
    (directory/"live_smoke_latest.json").write_text(json.dumps(result,indent=2,default=str)+"\n")
    success=len(evidence)==2 and all(r["passed"] for r in evidence)
    return 0 if success else 1
if __name__=="__main__":
    raise SystemExit(main())
