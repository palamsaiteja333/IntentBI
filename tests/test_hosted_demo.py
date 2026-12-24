from datetime import datetime, timedelta, timezone
import hashlib
from pathlib import Path
from streamlit.testing.v1 import AppTest
from src.bedrock import BedrockInterpreter
from test_bedrock_adapter import FakeClient, tool_result

ROOT=Path(__file__).resolve().parents[1]

def test_hosted_auth_before_model(monkeypatch):
    monkeypatch.setenv("INTENTBI_HOSTED_DEMO","1")
    monkeypatch.setenv("INTENTBI_DEMO_CODE_SHA256",hashlib.sha256(b"test-code").hexdigest())
    monkeypatch.setenv("INTENTBI_DEMO_EXPIRES_AT",(datetime.now(timezone.utc)+timedelta(days=1)).isoformat())
    client=FakeClient(tool_result({"kind":"lookup","entity":"employee","name":"Kiran","attributes":["residence"]}))
    monkeypatch.setattr(BedrockInterpreter,"from_aws",classmethod(lambda cls,catalog:cls(client,"test-model",catalog)))
    app=AppTest.from_file(str(ROOT/"app.py")).run(timeout=20)
    assert not app.exception and len(app.text_area)==0 and not client.calls
    app.text_input[0].set_value("wrong-code")
    app.button[0].click().run(timeout=20)
    assert len(app.text_area)==0 and not client.calls
    app.text_input[0].set_value("test-code")
    app.button[0].click().run(timeout=20)
    assert not app.exception and len(app.text_area)==1
    app.text_area[0].set_value("Where does Kiran live?")
    next(b for b in app.button if b.label=="Ask IntentBI").click().run(timeout=20)
    assert len(client.calls)==1 and app.session_state["result"].status=="ok"

def test_expired_hosted_access_blocks_entire_app(monkeypatch):
    monkeypatch.setenv("INTENTBI_HOSTED_DEMO","1")
    monkeypatch.setenv("INTENTBI_DEMO_CODE_SHA256",hashlib.sha256(b"test-code").hexdigest())
    monkeypatch.setenv("INTENTBI_DEMO_EXPIRES_AT","2000-01-01T00:00:00+00:00")
    app=AppTest.from_file(str(ROOT/"app.py")).run(timeout=20)
    assert len(app.text_area)==0 and len(app.text_input)==0 and not app.exception
