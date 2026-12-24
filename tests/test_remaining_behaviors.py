from pathlib import Path
import pytest
from src.service import BusinessService
ROOT=Path(__file__).resolve().parents[1]

@pytest.fixture
def service():
    s=BusinessService(ROOT/"data"/"financial.sqlite")
    yield s
    s.close()

def test_supplier_and_product_lists_use_stable_id(service):
    supplier=service.ask({"kind":"list","field":"supplier","filters":{"buyer":"Kiran"}})
    assert supplier.status=="ok" and supplier.rows==[{"id":"S1","name":"Summit Signal"}]
    assert "payments" not in supplier.trace["sql"]
    products=service.ask({"kind":"list","field":"product","filters":{"supplier":"Summit Signal"}})
    assert products.status=="ok" and products.rows==[{"id":"P1","name":"Shielded cable reel"},{"id":"P2","name":"Connector kit"}]
    no_orders=service.ask({"kind":"list","field":"supplier","filters":{"buyer":"Priya"}})
    assert no_orders.status=="empty" and not no_orders.rows

def test_unknown_and_ambiguous_buyer_stop_before_business_query(service):
    a={"kind":"analyze","metrics":["approved_order_value"],"filters":{"buyer":"Alex"}}
    r=service.ask(a)
    assert r.status=="clarify" and len(r.rows)==2
    assert "sql" not in r.trace
    assert service.ask({**a,"filters":{"buyer":"Unknown"}}).status=="no_match"

def test_identity_filter_on_whole_order(service):
    a={"kind":"analyze","metrics":["approved_order_value"],"filters":{"buyer":"Kiran"}}
    r=service.ask(a)
    assert r.status=="ok" and r.rows[0]["approved_order_value"]==100000
    assert "B1" in r.trace["bindings"].values()

def test_line_value_and_whole_order_membership_differ(service):
    line=service.ask({"kind":"analyze","metrics":["approved_line_value"],"filters":{"line_category":"Cables"}})
    whole=service.ask({"kind":"analyze","metrics":["approved_order_value"],"filters":{"contains_category":"Cables"}})
    payment=service.ask({"kind":"analyze","metrics":["posted_payments"],"filters":{"contains_category":"Cables"}})
    assert line.status==whole.status==payment.status=="ok"
    assert line.rows[0]["approved_line_value"]==60000
    assert whole.rows[0]["approved_order_value"]==100000
    assert payment.rows[0]["posted_payments"]==80000
    assert "EXISTS" in whole.trace["sql"].upper()
    assert "payment_totals" not in line.trace["sql"]

def test_product_and_category_grouping(service):
    r=service.ask({"kind":"analyze","metrics":["approved_line_value"],"group_by":["category"]})
    assert r.status=="ok"
    assert [(x["category"],x["approved_line_value"]) for x in r.rows]==[("Cables",60000),("Connectors",90000)]
    p=service.ask({"kind":"analyze","metrics":["approved_line_value"],"group_by":["product"]})
    assert [(x["product"],x["approved_line_value"]) for x in p.rows]==[("P1",60000),("P2",90000)]

def test_no_payment_allocation_or_mixed_grains(service):
    for args in [
        {"kind":"analyze","metrics":["posted_payments"],"group_by":["category"]},
        {"kind":"analyze","metrics":["posted_payments"],"filters":{"line_category":"Cables"}},
        {"kind":"analyze","metrics":["approved_line_value","posted_payments"]},
        {"kind":"analyze","metrics":["approved_order_value"],"filters":{"line_category":"Cables","contains_category":"Cables"}}
    ]:
        r=service.ask(args)
        assert r.status=="unsupported" and "sql" not in r.trace

def test_pending_choice_bound_to_turn_and_snapshot(service):
    r=service.ask({"kind":"lookup","entity":"employee","name":"Alex","attributes":["residence"]})
    assert r.status=="clarify" and r.pending is not None
    pending=r.pending
    assert service.resume(pending,"not-a-candidate",pending.turn_id).status=="invalid"
    assert service.resume(pending,"B3","stale-turn").status=="invalid"
    other=BusinessService(ROOT/"data"/"financial_plus_25.sqlite")
    try:assert other.resume(pending,"B3",pending.turn_id).status=="invalid"
    finally:other.close()
    selected=service.resume(pending,"B3",pending.turn_id)
    assert selected.status=="ok" and selected.rows==[{"residence":"San Diego, California, US"}]

def test_validated_rerun_same_statement_without_new_interpretation(service):
    r=service.ask({"kind":"analyze","metrics":["approved_order_value","posted_payments","outstanding_balance"],
                   "group_by":["supplier"],"filters":{"approved_in":"2026-Q4"}})
    assert r.status=="ok" and r.validated_spec is not None
    repeated=service.rerun(r.validated_spec)
    assert repeated.status=="ok" and repeated.rows==r.rows
    assert repeated.trace["sql"]==r.trace["sql"] and repeated.trace["bindings"]==r.trace["bindings"]
    other=BusinessService(ROOT/"data"/"financial_plus_25.sqlite")
    try:assert other.rerun(r.validated_spec).status=="invalid"
    finally:other.close()
