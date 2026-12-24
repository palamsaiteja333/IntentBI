"""Mocked-provider tests, not live interpretation accuracy."""
from pathlib import Path
import pytest
from src.service import BusinessService
from src.bedrock import BedrockInterpreter
from src.coordinator import QuestionCoordinator

ROOT=Path(__file__).resolve().parents[1]
A01={"kind":"lookup","entity":"employee","name":"Kiran","attributes":["residence","years_of_experience"]}
A04={"kind":"analyze","metrics":["approved_order_value","posted_payments","outstanding_balance"],"group_by":["supplier"],"filters":{"approved_in":"2026-Q4"}}

class FakeClient:
    def __init__(self,response):
        self.response=response
        self.calls=[]
    def converse(self,**kwargs):
        self.calls.append(kwargs)
        if isinstance(self.response,Exception):raise self.response
        return self.response

def tool_result(args,name="query_business_data"):
    return {"stopReason":"tool_use","output":{"message":{"role":"assistant","content":[{"toolUse":{"toolUseId":"a","name":name,"input":args}}]}}}

def run(question,response):
    service=BusinessService(ROOT/"data"/"financial.sqlite")
    client=FakeClient(response)
    try:
        adapter=BedrockInterpreter(client,"test-model",service.catalog)
        result=QuestionCoordinator(service,adapter).ask(question)
        return result, client.calls
    finally:service.close()

def test_mocked_english_lookup_reaches_real_database():
    result,calls=run("Where does Kiran live and how experienced is he?",tool_result(A01))
    assert result.status=="ok" and result.rows[0]["years_of_experience"]==20
    assert result.trace["mode"]=="mock"
    assert len(calls)==1 and len(calls[0]["toolConfig"]["tools"])==1
    assert not any(key in str(calls) for key in ("purchase_order_items","payment_totals","paid_cents","po_id","SQLAlchemy"))
    assert "sql" in result.trace

def test_mocked_supplier_query_real_balances():
    result,calls=run("For orders approved in Q4 2026, show approved value, payments to date and outstanding balance by supplier.",tool_result(A04))
    assert result.status=="ok" and result.rows[0]["outstanding_balance"]==70000
    assert len(calls)==1   # no result rows sent back to the provider

@pytest.mark.parametrize("response",[
    tool_result(A01,"wrong_tool"),
    {"stopReason":"max_tokens","output":{"message":{"content":[{"toolUse":{"name":"query_business_data","input":A01}}]}}},
    {"stopReason":"tool_use","output":{"message":{"content":[{"toolUse":{"name":"query_business_data","input":A01}},{"toolUse":{"name":"query_business_data","input":A04}}]}}},
    {"stopReason":"end_turn","output":{"message":{"content":[{"text":"Kiran lives in Toronto."}]}}},
])
def test_reject_bad_provider_output(response):
    result,_=run("Where does Kiran live?",response)
    assert result.status in {"invalid","clarify","error"} and not result.rows and "sql" not in result.trace

def test_provider_failure_is_not_a_database_answer():
    result,_=run("Where does Kiran live?",RuntimeError("private token"))
    assert result.status=="error" and "private token" not in result.answer

def test_ambiguous_spend_stops_before_execution():
    result,_=run("How much did we spend in Q4?",tool_result(A04))
    assert result.status=="clarify" and "sql" not in result.trace

def test_provider_tool_schema_top_level_object_supported():
    from src.bedrock import public_tool_schema
    from jsonschema import validate
    schema=public_tool_schema()
    assert schema["type"]=="object"
    assert not set(schema)&{"oneOf","anyOf","allOf"}
    assert schema["required"]==["kind"]
    assert schema["additionalProperties"] is False
    assert set(schema["properties"]["kind"]["enum"])=={"lookup","list","analyze"}
    validate(A01,schema)
    validate(A04,schema)
    validate({"kind":"list","field":"supplier","filters":{"buyer":"Kiran"}},schema)
    assert not set(schema["properties"])&{"sql","joins","tables","query"}

def test_public_model_prompt_describes_lookup_fields():
    _,calls=run("Where does Kiran live?",tool_result(A01))
    prompt=calls[0]["system"][0]["text"]
    for fact in ("residence","years_of_experience","current_department","registered_location"):
        assert fact in prompt
    assert "approved_in" in prompt and "posted_in" in prompt
    assert "current_city" not in prompt and "employees.employee_id" not in prompt

def test_safe_model_metadata_without_reasoning():
    r=tool_result(A01)
    r["usage"]={"inputTokens":120,"outputTokens":30,"totalTokens":150}
    r["metrics"]={"latencyMs":333}
    r["output"]["message"]["content"].insert(0,{"reasoningContent":{"reasoningText":{"text":"not for display"}}})
    outcome,_=run("Where does Kiran live?",r)
    assert outcome.status=="ok"
    provider=outcome.trace["provider"]
    assert provider["stop_reason"]=="tool_use" and provider["tool_count"]==1
    assert provider["usage"]["totalTokens"]==150
    assert "not for display" not in str(outcome.trace)


def test_public_prompt_distinguishes_category_membership_from_exact_product():
    args={"kind":"analyze","metrics":["approved_order_value"],
          "filters":{"contains_category":"Cables","approved_in":"2026-Q4"}}
    result,calls=run("What is the total approved value of whole orders containing cables in Q4 2026?",tool_result(args))
    assert result.status=="ok" and result.rows[0]["approved_order_value"]==100000
    prompt=calls[0]["system"][0]["text"]
    assert "contains_category" in prompt and "contains_product" in prompt
    assert "exact named product" in prompt and "broad product category" in prompt


def test_provider_unsupported_payment_allocation_explains_missing_rule():
    response={"stopReason":"end_turn","output":{"message":{"content":[{"text":"UNSUPPORTED_PAYMENT_ALLOCATION"}]}}}
    result,_=run("How much was paid specifically for cables in Q4 2026?",response)
    assert result.status=="unsupported" and "allocation" in result.answer.lower()
    assert "whole orders" in result.answer.lower()
    assert not result.rows and "sql" not in result.trace


def test_explicit_whole_order_payments_are_not_refused():
    args={"kind":"analyze","metrics":["posted_payments"],"filters":{"contains_category":"Cables"}}
    result,_=run("How much was paid on whole orders containing cables?",tool_result(args))
    assert result.status=="ok" and result.rows[0]["posted_payments"]==80000


def test_public_prompt_delegates_buyer_and_supplier_name_resolution():
    args={"kind":"analyze","metrics":["approved_order_value"],
          "filters":{"buyer":"Kiran","approved_in":"2026-Q4"}}
    result,calls=run("What is the total approved order value for Kiran in Q4 2026?",tool_result(args))
    assert result.status=="ok" and result.rows==[{"approved_order_value":100000}]
    prompt=calls[0]["system"][0]["text"]
    assert "pass the supplied business name" in prompt
    assert "application resolves names" in prompt
