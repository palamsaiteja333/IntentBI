from pathlib import Path
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from src.service import BusinessService
from src.executor import open_readonly

ROOT = Path(__file__).resolve().parents[1]
FINANCIAL = ROOT / "data" / "financial.sqlite"
A01 = {"kind":"lookup","entity":"employee","name":"Kiran","attributes":["residence","years_of_experience"]}
A04 = {"kind":"analyze","metrics":["approved_order_value","posted_payments","outstanding_balance"],"group_by":["supplier"],"filters":{"approved_in":"2026-Q4"}}

@pytest.fixture
def service():
    s = BusinessService(FINANCIAL)
    yield s
    s.close()

def test_a01_employee_facts(service):
    result = service.ask(A01)
    assert result.status == "ok"
    assert result.rows[0]["residence"] == "San Ramon, California, US"
    assert result.rows[0]["years_of_experience"] == 20
    assert "purchase_orders" not in result.trace["sql"]
    assert "Kiran" not in result.trace["sql"]
    assert result.trace["mode"] == "offline"

def test_a04_supplier_totals(service):
    result = service.ask(A04)
    assert result.status == "ok"
    assert len(result.rows) == 1
    row = result.rows[0]
    assert {m:row[m] for m in A04["metrics"]} == {
        "approved_order_value":150000,"posted_payments":80000,"outstanding_balance":70000}
    assert "$1,500.00" in result.answer and "$800.00" in result.answer and "$700.00" in result.answer
    assert "line_totals" in result.trace["sql"] and "payment_totals" in result.trace["sql"]
    assert "LEFT OUTER JOIN" in result.trace["sql"]
    assert "2026-10-01" not in result.trace["sql"]
    assert "2026-10-01" in result.trace["bindings"].values()

def test_a04_per_order_integrity(service):
    result = service.ask({**A04,"group_by":["order"],"metrics":A04["metrics"]+["order_count","average_order_value"]})
    assert result.status == "ok"
    assert [(r["order"],r["approved_order_value"],r["posted_payments"],r["outstanding_balance"],r["order_count"]) for r in result.rows] == [
        ("PO-101",100000,80000,20000,1),("PO-102",50000,0,50000,1)]
    total = service.ask({**A04,"group_by":[],"metrics":A04["metrics"]+["order_count","average_order_value"]})
    assert total.rows[0]["order_count"] == 2 and total.rows[0]["average_order_value"] == 75000

@pytest.mark.parametrize("args",[
    {**A04,"sql":"SELECT * FROM employees"},
    {**A04,"joins":["payments"]},
    {**A04,"filters":{"approved_in":"2026-Q4","join":"evil"}},
    {**A04,"metrics":["invented"]},
    {**A04,"limit":"5"},
    {**A04,"filters":{"approved_in":{"from":"2026-12-31","through":"2026-10-01"}}},
])
def test_a09_invalid_before_execution(service,args):
    result=service.ask(args)
    assert result.status == "invalid"
    assert "sql" not in result.trace

def test_sqlalchemy_readonly_rejects_write(tmp_path):
    import shutil
    copy = tmp_path / "copy.sqlite"
    shutil.copy2(FINANCIAL, copy)
    engine = open_readonly(copy)
    try:
        with engine.connect() as con:
            with pytest.raises(DBAPIError):
                con.execute(text("UPDATE employees SET experience_years=99"))
    finally:
        engine.dispose()
    assert copy.read_bytes() == FINANCIAL.read_bytes()

def test_same_canonical_query_is_repeatable(service):
    results = [service.ask(A04) for _ in range(10)]
    assert all(r.status=="ok" for r in results)
    assert all((r.rows,r.trace["spec"],r.trace["plan"],r.trace["sql"],r.trace["bindings"]) ==
        (results[0].rows,results[0].trace["spec"],results[0].trace["plan"],results[0].trace["sql"],results[0].trace["bindings"]) for r in results)

def test_lookup_clarifies_without_returning_facts(service):
    r=service.ask({**A01,"name":"Alex"})
    assert r.status=="clarify" and len(r.rows)==2
    assert all("residence" not in row and "years_of_experience" not in row for row in r.rows)
    assert service.ask({**A01,"name":"Not a person"}).status=="no_match"

def test_unknown_and_null_fields_rejected(service):
    assert service.ask({**A04,"filters":{"posted_in":None}}).status=="invalid"
    assert service.ask({**A04,"metrics":[]}).status=="invalid"
    assert service.ask({**A04,"filters":{"order_value":{"op":"gt","usd":"3","sql":"bad"}}}).status=="invalid"

def test_changed_data_and_posting_date(service):
    r=service.ask({"kind":"analyze","metrics":["posted_payments"],"filters":{"posted_in":"2026-Q4"}})
    assert r.rows[0]["posted_payments"]==50000
    changed=BusinessService(ROOT/"data"/"financial_plus_25.sqlite")
    try:
        r=changed.ask(A04)
        assert r.rows[0]["posted_payments"]==82500 and r.rows[0]["outstanding_balance"]==67500
    finally:changed.close()

def test_untrusted_sql_preview_cannot_execute(service):
    from src.executor import read
    with pytest.raises(ValueError):
        read(service.engine,text("SELECT * FROM employees"),{})

def test_public_catalog_excludes_physical_fields(service):
    public=str(service.catalog.public_view())
    assert "purchase_order_items" not in public and "paid_cents" not in public and "po_id" not in public

def test_reject_snapshot_without_manifest(tmp_path):
    import shutil
    copy=tmp_path/"financial.sqlite"
    shutil.copy2(FINANCIAL, copy)
    with pytest.raises(ValueError):
        BusinessService(copy)

def test_order_threshold_and_regrouping():
    r=BusinessService(ROOT/"data"/"ranking.sqlite")
    try:
        request={"kind":"analyze","metrics":["approved_order_value"],"group_by":["supplier"],
                 "filters":{"department":"Engineering","approved_in":"2026-Q4","order_value":{"op":"gt","usd":"5000.00"}},
                 "sort":{"metric":"approved_order_value","direction":"desc"},"limit":5}
        supplier=r.ask(request)
        assert supplier.status=="ok"
        assert [(row["supplier"],row["approved_order_value"]) for row in supplier.rows]==[("S1",1060000),("S4",1060000)]
        assert "payment_totals" not in supplier.trace["sql"]
        buyer=r.ask({**request,"group_by":["buyer"]})
        assert [(row["buyer"],row["approved_order_value"]) for row in buyer.rows]==[("B2",1570000),("B1",550000)]
    finally:r.close()
