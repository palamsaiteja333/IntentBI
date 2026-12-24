"""Headless Streamlit integration. No Bedrock credentials or live calls."""
from pathlib import Path
from streamlit.testing.v1 import AppTest

ROOT=Path(__file__).resolve().parents[1]

def mock_provider(monkeypatch, args):
    from src.bedrock import BedrockInterpreter
    from test_bedrock_adapter import FakeClient, tool_result
    client=FakeClient(tool_result(args))
    monkeypatch.setattr(BedrockInterpreter,"from_aws",classmethod(lambda cls,catalog:cls(client,"test-model",catalog)))
    return client


def test_ui_default_live_and_friendly_dataset_labels(monkeypatch):
    from test_bedrock_adapter import A01, A04, tool_result
    client=mock_provider(monkeypatch,A01)
    app=AppTest.from_file(str(ROOT/"app.py")).run(timeout=20)
    assert not app.exception and not client.calls
    assert not app.radio and not app.text_input
    assert len(app.text_area)==1 and len(app.selectbox)==1
    assert app.selectbox[0].options==["Procurement finances","Procurement finances (updated payment)","Supplier & buyer rankings","Procurement operations"]
    assert next(b for b in app.button if b.label=="Ask IntentBI").label=="Ask IntentBI"
    assert not app.success
    app.text_area[0].set_value("Where does Kiran live and how experienced is he?")
    assert not client.calls
    next(b for b in app.button if b.label=="Ask IntentBI").click().run(timeout=20)
    assert not app.exception and "San Ramon" in app.success[0].value
    assert len(client.calls)==1
    client.response=tool_result(A04)
    app.text_area[0].set_value("For orders approved in Q4 2026,\nshow approved value, payments to date and outstanding balance by supplier.")
    next(b for b in app.button if b.label=="Ask IntentBI").click().run(timeout=20)
    assert not app.exception and "$1,500.00" in app.success[0].value and "$700.00" in app.success[0].value
    assert any(e.label=="How this answer was generated" for e in app.expander)
    assert len(client.calls)==2
    app.selectbox[0].select_index(1).run(timeout=20)
    assert not app.exception and not app.success and len(client.calls)==2
    app.text_area[0].set_value("For orders approved in Q4 2026, show approved value, payments to date and outstanding balance by supplier.")
    next(b for b in app.button if b.label=="Ask IntentBI").click().run(timeout=20)
    assert not app.exception and "$825.00" in app.success[0].value and "$675.00" in app.success[0].value
    assert len(client.calls)==3


def test_rerun_and_ask_again_are_distinct_controls(monkeypatch):
    from test_bedrock_adapter import A01
    client=mock_provider(monkeypatch,A01)
    app=AppTest.from_file(str(ROOT/"app.py")).run(timeout=20)
    app.text_area[0].set_value("Where does Kiran live and how experienced is he?")
    next(b for b in app.button if b.label=="Ask IntentBI").click().run(timeout=20)
    prior=app.session_state["result"]
    rerun=next(b for b in app.button if b.label=="Rerun validated query")
    rerun.click().run(timeout=20)
    now=app.session_state["result"]
    assert now.trace["mode"]=="deterministic_rerun" and len(client.calls)==1
    assert now.rows==prior.rows and now.trace["sql"]==prior.trace["sql"]
    again=next(b for b in app.button if b.label=="Ask again")
    again.click().run(timeout=20)
    assert len(client.calls)==2 and app.session_state["result"].trace["mode"]=="mock"
    assert not app.exception


def test_ui_pending_identity_and_explicit_repeat_calls(monkeypatch):
    from src.bedrock import BedrockInterpreter
    from test_bedrock_adapter import FakeClient, tool_result
    args={"kind":"lookup","entity":"employee","name":"Alex","attributes":["residence"]}
    client=FakeClient(tool_result(args))
    monkeypatch.setattr(BedrockInterpreter,"from_aws",classmethod(lambda cls,catalog:cls(client,"test-model",catalog)))
    app=AppTest.from_file(str(ROOT/"app.py")).run(timeout=20)
    app.text_area[0].set_value("Where does Alex live?")
    next(b for b in app.button if b.label=="Ask IntentBI").click().run(timeout=20)
    assert not app.exception
    assert len(client.calls)==1 and app.session_state["result"].status=="clarify"
    assert not any(b.label=="Rerun validated query" for b in app.button)
    selection=next(s for s in app.selectbox if s.label=="Choose matching entity")
    selection.select_index(0)
    next(b for b in app.button if b.label=="Confirm selection").click().run(timeout=20)
    assert not app.exception and len(client.calls)==1
    assert app.session_state["result"].rows==[{"residence":"San Diego, California, US"}]
    next(b for b in app.button if b.label=="Rerun validated query").click().run(timeout=20)
    assert len(client.calls)==1 and app.session_state["comparison"]=={
        "Validated intent":True,"Query plan":True,"SQL and bindings":True,"Ordered results":True}
    next(b for b in app.button if b.label=="Ask again").click().run(timeout=20)
    assert len(client.calls)==2 and app.session_state["result"].status=="clarify"
    app.selectbox[0].select_index(1).run(timeout=20)
    assert "result" not in app.session_state and len(client.calls)==2

def test_compact_layout_puts_answer_under_form_and_question_in_evidence(monkeypatch):
    from test_bedrock_adapter import A04
    client=mock_provider(monkeypatch,A04)
    app=AppTest.from_file(str(ROOT/"app.py")).run(timeout=20)
    question="For orders approved in Q4 2026,\nshow payments and balance by supplier."
    app.text_area[0].set_value(question)
    next(b for b in app.button if b.label=="Ask IntentBI").click().run(timeout=20)
    assert not app.exception and len(client.calls)==1
    assert app.text_area[0].value==question
    elements=list(app.main.children.values())
    first=next(i for i,e in enumerate(elements) if e.type=="form")+1
    assert elements[first].value=="**Answer**"
    assert [e.type for e in elements[first+1:first+4]]==["success","dataframe","expander"]
    assert app.expander[0].text[0].value==question


def test_graphite_colors_follow_the_session_without_querying(monkeypatch):
    from test_bedrock_adapter import A04
    client=mock_provider(monkeypatch,A04)
    app=AppTest.from_file(str(ROOT/"app.py")).run(timeout=20)

    def colors():
        assert not app.exception
        return " ".join(element.proto.body for element in app.get("html")).upper()

    day=colors()
    assert all(c in day for c in ("#F6F6F5","#17191B","#222426","#4D5560"))
    app.button(key="theme_toggle").click().run(timeout=20)
    night=colors()
    assert all(c in night for c in ("#111214","#FCFCFB","#F2F2EF","#FFD077"))
    assert "#111214" not in day and "#F6F6F5" not in night
    app.button(key="theme_toggle").click().run(timeout=20)
    assert colors()==day and not client.calls


def test_theme_switch_preserves_results_and_does_not_invoke_model(monkeypatch):
    from test_bedrock_adapter import A01
    client=mock_provider(monkeypatch,A01)
    app=AppTest.from_file(str(ROOT/"app.py")).run(timeout=20)
    assert not app.exception and not client.calls
    assert app.session_state["dark_theme"] is False
    app.text_area[0].set_value("Where does Kiran live and how experienced is he?")
    next(b for b in app.button if b.label=="Ask IntentBI").click().run(timeout=20)
    prior=app.session_state["result"]
    next(b for b in app.button if b.label=="☾").click().run(timeout=20)
    assert app.session_state["dark_theme"] is True and len(client.calls)==1
    assert app.session_state["result"].rows==prior.rows and not app.exception
    next(b for b in app.button if b.label=="☀").click().run(timeout=20)
    assert app.session_state["dark_theme"] is False and len(client.calls)==1
    assert app.session_state["result"].rows==prior.rows and not app.exception
