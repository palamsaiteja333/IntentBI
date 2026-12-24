from pathlib import Path
import copy
import pytest
import yaml
from sqlalchemy import select, literal, func
from src.catalog import Catalog
from src.executor import open_readonly, read
from src.service import BusinessService

ROOT=Path(__file__).resolve().parents[1]
CATALOG=ROOT/"catalog/procurement.yaml"
DB=ROOT/"data/financial.sqlite"

def write_catalog(tmp_path, data):
    path=tmp_path/"catalog.yaml"
    path.write_text(yaml.safe_dump(data))
    return path

def test_new_metric_via_catalog_only(tmp_path):
    data=yaml.safe_load(CATALOG.read_text())
    data["metrics"]["largest_order_payment_total"]={
        "public":{"label":"Largest posted payment total per approved order","unit":"USD","group_by":["supplier","buyer","department","order"]},
        "private":{"reduce":"max","dependencies":["paid_cents"],"approved_only":True},
    }
    service=BusinessService(DB,catalog_path=write_catalog(tmp_path,data))
    try:
        result=service.ask({"kind":"analyze","metrics":["largest_order_payment_total"],"filters":{"approved_in":"2026-Q4"}})
        assert result.status=="ok" and result.rows==[{"largest_order_payment_total":80000}]
        assert "largest_order_payment_total" in service.catalog.public_view()
        assert "payment_totals" in result.trace["sql"]
    finally:service.close()

@pytest.mark.parametrize("change",["missing_dependency","unsafe_group","unknown_unit","mixed_grain","bad_edge","missing_source"])
def test_catalog_rejects_unsafe_definitions(tmp_path,change):
    data=yaml.safe_load(CATALOG.read_text())
    metric=data["metrics"]["posted_payments"]
    if change=="missing_dependency":metric["private"]["dependencies"]=[]
    elif change=="unsafe_group":metric["public"]["group_by"].append("category")
    elif change=="unknown_unit":metric["public"]["unit"]="EUR"
    elif change=="mixed_grain":metric["private"]["dependencies"]=["line_cents","paid_cents"]
    elif change=="bad_edge":data["relationships"]["order_payments"]["children_per_parent"]="one"
    else:del data["sources"]["order"]["supplier"]
    with pytest.raises(ValueError):
        Catalog(write_catalog(tmp_path,data))

def test_deadline_interrupts_long_select_and_connection_recovers():
    engine=open_readonly(DB)
    try:
        n=select(literal(1).label("n")).cte("numbers",recursive=True)
        n=n.union_all(select(n.c.n+1).where(n.c.n<2000000))
        with pytest.raises(ValueError,match="time limit"):
            read(engine,select(func.count()).select_from(n),{},timeout_seconds=0)
        assert read(engine,select(literal(1).label("ok")),{})==[{"ok":1}]
    finally:engine.dispose()
