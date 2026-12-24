from pathlib import Path
import pytest
from src.service import BusinessService
from src.coordinator import QuestionCoordinator
from src.bedrock import BedrockInterpreter
from test_bedrock_adapter import FakeClient, tool_result
from streamlit.testing.v1 import AppTest

ROOT=Path(__file__).resolve().parents[1]

def test_department_case_and_cutoff_tie():
    s=BusinessService(ROOT/"data/ranking.sqlite")
    try:
        args={"kind":"analyze","metrics":["approved_order_value"],"group_by":["supplier"],
              "filters":{"department":"engineering","approved_in":"2026-Q4","order_value":{"op":"gt","usd":"5000"}},
              "sort":{"metric":"approved_order_value","direction":"desc"},"limit":1}
        r=s.ask(args)
        assert r.status=="ok" and r.rows[0]["approved_order_value"]==1060000
        assert r.rows[0]["supplier"]=="S1" and "tie" in r.answer.lower()
        args["filters"]["department"]="Engineering"
        assert s.ask(args).validated_spec==r.validated_spec
    finally:s.close()

def test_supplier_status_on_mixed_demo():
    s=BusinessService(ROOT/"data/demo.sqlite")
    try:
        args={"kind":"list","field":"supplier","filters":{"buyer":"Kiran"}}
        default=s.ask(args)
        assert default.status=="ok" and [r["id"] for r in default.rows]==["S1","S2"]
        assert "approved" in default.answer.lower()
        explicit=s.ask({**args,"filters":{"buyer":"Kiran","status":"all"}})
        assert [r["id"] for r in explicit.rows]==["S1","S2","S3","S4"]
        rejected=s.ask({**args,"filters":{"buyer":"Kiran","status":"rejected"}})
        assert [r["id"] for r in rejected.rows]==["S3"]
        assert s.ask({"kind":"analyze","metrics":["order_count"],"filters":{"status":"draft"}}).rows==[{"order_count":1}]
    finally:s.close()

@pytest.mark.parametrize("question", ["Where is Kiran from?", "Where does Kiran live?"])
def test_residence_answers_directly(monkeypatch, question):
    args={"kind":"lookup","entity":"employee","name":"Kiran","attributes":["residence"]}
    client=FakeClient(tool_result(args))
    monkeypatch.setattr(BedrockInterpreter,"from_aws",classmethod(lambda cls,catalog:cls(client,"test-model",catalog)))
    app=AppTest.from_file(str(ROOT/"app.py")).run(timeout=20)
    app.text_area[0].set_value(question)
    next(b for b in app.button if b.label=="Ask IntentBI").click().run(timeout=20)
    result=app.session_state["result"]
    assert not app.exception and len(client.calls)==1
    assert result.status=="ok" and result.rows==[{"residence":"San Ramon, California, US"}]
    assert "currently lives" in result.answer and "San Ramon" in result.answer
    assert "Current residence" not in [b.label for b in app.button]
    assert "where an employee is from" in client.calls[0]["system"][0]["text"].lower()
    if question.endswith("from?"):
        assert "current residence" in client.calls[0]["messages"][0]["content"][0]["text"].lower()
    next(b for b in app.button if b.label=="Rerun validated query").click().run(timeout=20)
    assert len(client.calls)==1 and app.session_state["result"].answer==result.answer

@pytest.mark.parametrize("question", ["Where was Kiran born?", "What is Kiran's birthplace?", "What is Kiran's place of origin?", "Where is Kiran originally from?"])
def test_explicit_birthplace_is_unavailable(question):
    s=BusinessService(ROOT/"data/financial.sqlite")
    try:
        client=FakeClient(tool_result({"kind":"lookup","entity":"employee","name":"Kiran","attributes":["residence"]}))
        r=QuestionCoordinator(s,BedrockInterpreter(client,"test-model",s.catalog)).ask(question)
        assert r.status=="unsupported" and "birthplace" in r.answer.lower()
        assert not r.rows and "sql" not in r.trace and not client.calls
    finally:s.close()

@pytest.mark.parametrize("question", ["Where does Alex live?", "Where is Alex from?"])
def test_ambiguous_employee_still_requires_selection(question):
    s=BusinessService(ROOT/"data/financial.sqlite")
    try:
        client=FakeClient(tool_result({"kind":"lookup","entity":"employee","name":"Alex","attributes":["residence"]}))
        r=QuestionCoordinator(s,BedrockInterpreter(client,"test-model",s.catalog)).ask(question)
        assert r.status=="clarify" and len(r.rows)==2 and r.pending is not None
        assert not r.trace.get("clarification_options") and "sql" not in r.trace
        assert len(client.calls)==1
        selected=s.resume(r.pending,"B3",r.pending.turn_id)
        assert selected.status=="ok" and selected.rows==[{"residence":"San Diego, California, US"}]
        assert len(client.calls)==1
    finally:s.close()

def test_spend_choice_requires_explicit_meaning():
    s=BusinessService(ROOT/"data/financial.sqlite")
    try:
        client=FakeClient(tool_result({"kind":"analyze","metrics":["posted_payments"],"filters":{"posted_in":"2026-Q4"}}))
        c=QuestionCoordinator(s,BedrockInterpreter(client,"test-model",s.catalog))
        assert c.ask("How much did we spend in Q4 2026?").status=="clarify" and not client.calls
        assert c.ask("How much did we spend in Q4 2026?",clarification="made_up").status=="invalid" and not client.calls
        result=c.ask("How much did we spend in Q4 2026?",clarification="posted_payments")
        assert result.status=="ok" and result.rows==[{"posted_payments":50000}] and len(client.calls)==1
    finally:s.close()
