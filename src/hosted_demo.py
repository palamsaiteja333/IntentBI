"""Hosted-only access gate; no AWS credentials or database operations."""
import hashlib
import hmac
import os
import re
from datetime import datetime, timezone
from threading import Lock
import streamlit as st

_LOCK=Lock()
_CALLS=0
MAX_MODEL_CALLS=250

def hosted():
    return os.getenv("INTENTBI_HOSTED_DEMO")=="1"

def access_digest():
    value=os.getenv("INTENTBI_DEMO_CODE_SHA256", "")
    try:
        expires=datetime.fromisoformat(os.getenv("INTENTBI_DEMO_EXPIRES_AT", ""))
        if not re.fullmatch(r"[0-9a-f]{64}",value) or expires<=datetime.now(timezone.utc):return None
    except (ValueError,TypeError):return None
    return value

def require_access():
    if not hosted():return
    digest=access_digest()
    if not digest:
        st.error("This private demo is unavailable or has expired.")
        st.stop()
    if hmac.compare_digest(st.session_state.get("_intentbi_access", ""),digest):return
    st.title("IntentBI")
    st.caption("Private reviewer demo")
    with st.form("review_access"):
        code=st.text_input("Access code",type="password",max_chars=200)
        submitted=st.form_submit_button("Open IntentBI",type="primary")
    if submitted:
        if hmac.compare_digest(hashlib.sha256(code.encode()).hexdigest(),digest):
            st.session_state["_intentbi_access"]=digest
            st.rerun()
        st.error("Incorrect access code.")
    st.stop()

def allow_model_call():
    if not hosted():return True
    digest=access_digest()
    if not digest or not hmac.compare_digest(st.session_state.get("_intentbi_access", ""),digest):return False
    global _CALLS
    with _LOCK:
        if _CALLS>=MAX_MODEL_CALLS:return False
        _CALLS+=1
        return True
