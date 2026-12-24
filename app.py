"""IntentBI demo. Live Bedrock UI; offline verification belongs to CLI and tests."""
from pathlib import Path
import json
import streamlit as st
from src.service import BusinessService, Outcome
from src.bedrock import BedrockInterpreter
from src.coordinator import QuestionCoordinator
from src.presentation import money
from src.hosted_demo import require_access, allow_model_call

ROOT=Path(__file__).resolve().parent
QUESTIONS=["Where does Kiran live and how experienced is he?",
           "For orders approved in Q4 2026, show approved value, payments to date and outstanding balance by supplier."]

DATASETS={
    "financial.sqlite":"Procurement finances",
    "financial_plus_25.sqlite":"Procurement finances (updated payment)",
    "ranking.sqlite":"Supplier & buyer rankings",
    "demo.sqlite":"Procurement operations",
}

def display(outcome, submitted_question):
    st.markdown("**Answer**")
    if outcome.status=="ok":
        st.success(outcome.answer)
        # The answer and raw typed evidence are derived locally.
        if outcome.rows:
            spec=outcome.trace.get("spec",{})
            metrics=set(spec.get("metrics",()))
            display_rows=[{key:(money(value) if key in metrics and key!="order_count" else value)
                           for key,value in row.items()} for row in outcome.rows]
            # Only human-facing column headers change; canonical rows remain in evidence.
            labels={k:k.replace("_"," ").title() for k in display_rows[0]}
            st.dataframe([{labels[k]:v for k,v in row.items()} for row in display_rows],
                         width="stretch",hide_index=True)
    elif outcome.status in ("clarify","unsupported","empty","no_match"):
        st.warning(outcome.answer)
        if outcome.rows:st.dataframe(outcome.rows,width="stretch")
    else:st.error(outcome.answer)
    with st.expander("How this answer was generated"):
        st.markdown("**Submitted question**")
        st.text(submitted_question)
        st.caption(f"Status: {outcome.status}")
        for label in ("tool_arguments","spec","plan","bindings"):
            if label in outcome.trace:
                st.markdown(f"**{label.replace('_',' ').title()}**")
                st.json(outcome.trace[label])
        if outcome.rows:
            st.markdown("**Result rows (typed values; money in cents)**")
            st.json(json.loads(json.dumps(outcome.rows,default=str)))
        if "sql" in outcome.trace:
            st.markdown("**Compiled statement (read-only preview)**")
            st.code(outcome.trace["sql"],language="sql")
        st.json({k:v for k,v in outcome.trace.items() if k not in {"tool_arguments","spec","plan","bindings","sql"}})

def run_question(question,dataset,clarification=None):
    if not allow_model_call():
        return Outcome("error","The private demo access or request limit has been reached.")
    service=None
    try:
        service=BusinessService(ROOT/"data"/dataset)
        return QuestionCoordinator(service,BedrockInterpreter.from_aws(service.catalog)).ask(question,clarification=clarification)
    except Exception:
        return Outcome("error","Could not initialize the query. Check the dataset or Bedrock configuration.",trace={"mode":"live"})
    finally:
        if service:service.close()

def continue_query(prior,dataset,choice=None):
    service=None
    try:
        service=BusinessService(ROOT/"data"/dataset)
        if choice is not None:
            outcome=service.resume(prior.pending,choice,prior.pending.turn_id)
            outcome.trace["mode"]="confirmed_selection"
            outcome.trace["selected_id"]=choice
            if "tool_arguments" in prior.trace:
                outcome.trace["tool_arguments"]=prior.trace["tool_arguments"]
            return outcome
        return service.rerun(prior.validated_spec)
    except Exception:
        return Outcome("error","Could not execute the validated request. Ask a new question.")
    finally:
        if service:service.close()

def record_result(outcome,question,prior=None,clarification=None):
    st.session_state["result"]=outcome
    st.session_state["result_question"]=question
    st.session_state["result_clarification"]=clarification
    st.session_state.pop("comparison",None)
    if prior and prior.validated_spec is not None and outcome.validated_spec is not None:
        st.session_state["comparison"]={
            "Validated intent":prior.trace["spec"]==outcome.trace["spec"],
            "Query plan":prior.trace["plan"]==outcome.trace["plan"],
            "SQL and bindings":all(prior.trace[k]==outcome.trace[k] for k in ("sql","bindings")),
            "Ordered results":prior.rows==outcome.rows,
        }

st.set_page_config(page_title="IntentBI",layout="wide",initial_sidebar_state="collapsed")
st.set_option("client.toolbarMode","minimal")
require_access()
# Presentation-only session setting; switching never invokes a model.
if "dark_theme" not in st.session_state:
    st.session_state["dark_theme"]=False
def switch_theme():
    st.session_state["dark_theme"]=not st.session_state["dark_theme"]

with st.container(key="intentbi_theme"):
    dark=st.session_state["dark_theme"]
    st.button("☀" if dark else "☾",key="theme_toggle",
              help="Switch to light mode" if dark else "Switch to dark mode",
              on_click=switch_theme)
# Only these static colors change per session. The query and dataset stay untouched.
palette = """
    color-scheme: dark;
    --ib-page: #111214;    --ib-wash: #1D1F22;    --ib-brand: #FCFCFB;
    --ib-panel: #202123;   --ib-field: #18191B;   --ib-icon: #FFD077;
    --ib-ink: #F6F6F7;     --ib-muted: #B7B9BF;   --ib-edge: #35373A;
    --ib-line: #43454A;    --ib-action: #F2F2EF;  --ib-on-action: #161719;
    --ib-answer: #1C332B;  --ib-answer-text: #D0F4E2;
    --ib-warning: #392F1D; --ib-warning-text: #FFDE99;
    --ib-error: #412428;   --ib-error-text: #FFC6C8;
    --ib-grid: invert(.91);
""" if dark else """
    color-scheme: light;
    --ib-page: #F6F6F5;    --ib-wash: #F1F1F0;    --ib-brand: #17191B;
    --ib-panel: #FFFFFF;   --ib-field: #F6F6F6;   --ib-icon: #4D5560;
    --ib-ink: #1E2023;     --ib-muted: #585D64;   --ib-edge: #DEDFDF;
    --ib-line: #D1D3D4;    --ib-action: #222426;  --ib-on-action: #FFFFFF;
    --ib-answer: #EAF3EF;  --ib-answer-text: #1D483A;
    --ib-warning: #FFF3D8; --ib-warning-text: #684608;
    --ib-error: #FBEAEA;   --ib-error-text: #85282D;
    --ib-grid: none;
"""
styles = (ROOT / ".streamlit" / "graphite.css").read_text(encoding="utf-8")
st.html(f"""
<style>
:root {{ {palette} }}
{styles}
</style>
<div class="intentbi-header"><h1>IntentBI</h1>
<p>Conversational Analytics with Deterministic SQL</p></div>
""")
dataset=st.selectbox("Demo dataset",list(DATASETS),format_func=DATASETS.__getitem__)
context=("Live Bedrock",dataset)
if st.session_state.get("context")!=context:
    st.session_state["context"]=context
    st.session_state.pop("result",None)
    st.session_state.pop("result_question",None)
    st.session_state.pop("comparison",None)
    st.session_state.pop("result_clarification",None)
with st.form("question_form"):
    question=st.text_area("Ask a business question",placeholder=QUESTIONS[1],max_chars=2000,height=105)
    submitted=st.form_submit_button("Ask IntentBI",type="primary",width="stretch")
if submitted:
    if question.strip():
        with st.spinner("Analyzing your question…"):
            record_result(run_question(question,dataset),question)
    else:
        st.info("Enter a business question to get started.")
if "result" in st.session_state:
    prior=st.session_state["result"]
    last_question=st.session_state["result_question"]
    display(prior,last_question)
    selected_meaning=st.session_state.get("result_clarification")
    if prior.status=="clarify" and prior.trace.get("clarification_options"):
        for value,label in prior.trace["clarification_options"].items():
            if st.button(label):
                record_result(run_question(last_question,dataset,value),last_question,clarification=value)
                st.rerun()
    if prior.pending is not None:
        pending=prior.pending
        labels={r["id"]:" · ".join(str(r[k]) for k in ("name","department") if k in r) for r in prior.rows}
        with st.form("choice_"+pending.turn_id+"_"+pending.role):
            choice=st.selectbox("Choose matching entity",pending.allowed_ids,format_func=lambda v:labels.get(v,v))
            if st.form_submit_button("Confirm selection"):
                record_result(continue_query(prior,dataset,choice),last_question,clarification=selected_meaning)
                st.rerun()
    left,right=st.columns(2)
    if left.button("Ask again",help="Interpret the last submitted question again using Claude via Bedrock."):
        record_result(run_question(last_question,dataset,selected_meaning),last_question,prior,selected_meaning)
        st.rerun()
    if prior.validated_spec is not None and right.button("Rerun validated query",help="Reuse the approved intent; compile and query the database again without a model call."):
        record_result(continue_query(prior,dataset),last_question,prior,selected_meaning)
        st.rerun()
    if "comparison" in st.session_state:
        st.markdown("**Compared with previous result**")
        st.table([{"Check":k,"Result":"Match" if v else "Different"} for k,v in st.session_state["comparison"].items()])
