"""Independent synthetic oracles, live English evaluation and repeatability evidence."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
from statistics import median
from time import perf_counter
from src.bedrock import BedrockInterpreter
from src.coordinator import QuestionCoordinator
from src.service import BusinessService

ROOT=Path(__file__).resolve().parents[1]

def matches(case,result):
    if result.status!=case.get("status","ok"):
        return False
    if result.status!="ok" and "sql" in result.trace:
        return False
    if "answer_contains" in case and case["answer_contains"].lower() not in result.answer.lower():
        return False
    expected=case.get("rows",[])
    return len(expected)==len(result.rows) and all(
        all(actual.get(k)==v for k,v in row.items())
        for row,actual in zip(expected,result.rows))

def compare(prior,current):
    if prior.get("status")!="ok" or current.get("status")!="ok":
        return {key:False for key in ("spec","plan","sql_bindings","rows")}
    return {"spec":prior["trace"]["spec"]==current["trace"]["spec"],
            "plan":prior["trace"]["plan"]==current["trace"]["plan"],
            "sql_bindings":all(prior["trace"][k]==current["trace"][k] for k in ("sql","bindings")),
            "rows":prior["rows"]==current["rows"]}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",required=True,type=Path)
    parser.add_argument("--group",choices=["lookup","multi_table","aggregation","duplicate_counting","paraphrase","ambiguity","unsupported"])
    parser.add_argument("--repeat",type=int,default=10,choices=range(0,11))
    args=parser.parse_args()
    if args.output.exists():
        raise SystemExit("Choose a fresh output file; previous evidence is preserved.")
    cases=json.loads((ROOT/"eval/cases.json").read_text())
    assert len(cases)==50 and Counter(c["group"] for c in cases)=={
        "lookup":5,"multi_table":10,"aggregation":10,"duplicate_counting":5,"paraphrase":10,"ambiguity":5,"unsupported":5}
    checks=[c for c in cases if not args.group or c["group"]==args.group]
    records=[]; repeats=[]; baseline={}
    def save():
        args.output.write_text(json.dumps({"created_at":datetime.now(timezone.utc).isoformat(),
            "cases":records,"repeatability":repeats},indent=2,default=str)+"\n")
    def run(case):
        begin=perf_counter()
        s=BusinessService(ROOT/"data"/case.get("dataset","financial.sqlite"))
        try:
            result=QuestionCoordinator(s,BedrockInterpreter.from_aws(s.catalog)).ask(case["q"])
            record={"id":case["id"],"group":case["group"],"question":case["q"],"dataset":s.snapshot.name,
                    "passed":matches(case,result),"status":result.status,"answer":result.answer,
                    "expected":case.get("rows",[]),"rows":result.rows,"trace":result.trace,
                    "elapsed_ms":round((perf_counter()-begin)*1000,2)}
            print(case["id"],"PASS" if record["passed"] else "FAIL",result.status,record["elapsed_ms"],"ms",result.answer.replace("\n"," | "),flush=True)
            return record
        finally:s.close()
    for case in checks:
        record=run(case)
        eq=case.get("equivalence")
        if eq:
            if eq in baseline:
                record["equivalence"]=compare(baseline[eq],record)
                record["passed"]=record["passed"] and all(record["equivalence"].values())
            else:baseline[eq]=record
        records.append(record);save()
        if record["status"]=="error":
            print("Stopped on provider or execution error.",flush=True);break
    if len(records)==len(checks) and all(r["status"]!="error" for r in records) and args.repeat:
        case=next(c for c in cases if c["id"]=="D01")
        for i in range(args.repeat):
            record=run({**case,"id":f"R{i+1:02}"})
            repeats.append(record)
            record["comparison"]=compare(repeats[0],record)
            record["passed"]=record["passed"] and all(record["comparison"].values())
            save()
            if record["status"]=="error":break
    print("Evaluation:",sum(r["passed"] for r in records),"/",len(checks),
          "| repeatability:",sum(r["passed"] for r in repeats),"/",args.repeat,
          "| median observed ms:",median(r["elapsed_ms"] for r in records) if records else "N/A")
    return 0 if len(records)==len(checks) and len(repeats)==args.repeat and all(r["passed"] for r in records+repeats) else 1

if __name__=="__main__":
    raise SystemExit(main())
