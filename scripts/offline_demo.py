"""Run the approved first milestone with fixed tool arguments (not an LLM)."""
import json
from pathlib import Path
from src.service import BusinessService

ROOT=Path(__file__).resolve().parents[1]
REQUESTS=[
    {"kind":"lookup","entity":"employee","name":"Kiran","attributes":["residence","years_of_experience"]},
    {"kind":"analyze","metrics":["approved_order_value","posted_payments","outstanding_balance"],"group_by":["supplier"],"filters":{"approved_in":"2026-Q4"}},
]
def main():
    service=BusinessService(ROOT/"data"/"financial.sqlite")
    try:
        print("OFFLINE | controlled tool arguments | synthetic Toronto reporting date 2027-01-15")
        for args in REQUESTS:
            result=service.ask(args)
            print("\nREQUEST:",json.dumps(args))
            print("STATUS:",result.status)
            print(result.answer)
            print("TRACE:",json.dumps(result.trace,indent=2,default=str))
            if result.status!="ok":return 1
        return 0
    finally:service.close()

if __name__=="__main__":raise SystemExit(main())
