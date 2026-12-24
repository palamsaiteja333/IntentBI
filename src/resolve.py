"""Create canonical, application-owned requests. Never accept a QuerySpec from the agent."""
from dataclasses import dataclass
from datetime import date,timedelta
from decimal import Decimal
import re
from .contracts import Analyze, Lookup, ListRequest, REQUEST, Window

SNAPSHOT=date(2027,1,15)
END=SNAPSHOT+timedelta(days=1)
@dataclass(frozen=True)
class QuerySpec:
    kind: str
    context: tuple
    metrics: tuple=()
    group_by: tuple=()
    filters: tuple=()
    sort: tuple=()
    limit: int|None=None
    entity: str|None=None
    name: str|None=None
    identity: str|None=None
    attributes: tuple=()
    field: str|None=None

class Rejected(ValueError):
    def __init__(self,status,message):
        self.status=status
        super().__init__(message)

def invalid(msg): raise Rejected("invalid",msg)
def unsupported(msg): raise Rejected("unsupported",msg)

def window(value):
    try:
        if isinstance(value,Window):
            start=date.fromisoformat(value.from_); end=date.fromisoformat(value.through)+timedelta(days=1)
        elif value=="last_year":
            start=date(SNAPSHOT.year-1,1,1); end=date(SNAPSHOT.year,1,1)
        elif re.fullmatch(r"\d{4}",value):
            year=int(value);start=date(year,1,1);end=date(year+1,1,1)
        elif re.fullmatch(r"\d{4}-Q[1-4]",value):
            year,q=int(value[:4]),int(value[-1]);start=date(year,(q-1)*3+1,1)
            end=date(year+1,1,1) if q==4 else date(year,q*3+1,1)
        else: invalid("Invalid calendar window")
    except (ValueError,OverflowError): invalid("Invalid calendar window")
    if start>=end: invalid("Reversed calendar window")
    if start>=END: unsupported("Date range is after the snapshot")
    return (start.isoformat(),min(end,END).isoformat())

def resolve(args,catalog,context):
    r=REQUEST.validate_python(args)
    if isinstance(r,Lookup):
        allowed={"employee":{"residence","years_of_experience","current_department"},"supplier":{"registered_location"}}
        if not set(r.attributes)<=allowed[r.entity]:invalid("Unknown lookup attribute")
        return QuerySpec("lookup",context,entity=r.entity,name=r.name.strip(),attributes=tuple(sorted(r.attributes)))
    if isinstance(r,ListRequest):
        f=r.filters.model_dump(exclude_none=True)
        if set(f)-{"status"}!={"buyer" if r.field=="supplier" else "supplier"}:invalid("List filter does not match field")
        if r.field=="product" and f.get("status","approved")!="approved":
            unsupported("Purchased products require approved orders.")
        f.setdefault("status","approved")
        return QuerySpec("list",context,filters=tuple(sorted(f.items())),field=r.field)
    if not isinstance(r,Analyze): invalid("Unknown request")
    metrics=tuple(sorted(r.metrics))
    if not set(metrics)<=catalog.metrics.keys():invalid("Unknown metric")
    if any(not set(r.group_by)<=set(catalog.metrics[m]["public"]["group_by"]) for m in metrics):
        unsupported("Requested metric and grouping are incompatible")
    f=r.filters.model_dump(exclude_none=True)
    if "department" in f:f["department"]=f["department"].strip().lower()
    line_mode="approved_line_value" in metrics
    if line_mode and len(metrics)!=1: unsupported("Cannot combine matching-line measures and whole-order or payment measures.")
    if any(k in f for k in ("line_category","line_product")) and not line_mode:
        unsupported("Matching-line filters require approved_line_value. Payments have no per-line allocation.")
    if any(k in f for k in ("line_category","line_product")) and any(k in f for k in ("contains_category","contains_product")):
        unsupported("Choose matching-line value or whole-order membership, not both.")
    if "posted_in" in f and metrics!=("posted_payments",): 
        raise Rejected("clarify","Do you mean payments during the period or the balance through the cutoff?")
    approved=any(catalog.metrics[m]["private"]["approved_only"] for m in metrics) or "approved_in" in f
    if approved and f.get("status","approved")!="approved":invalid("Approval status conflicts with metric")
    if approved:f["status"]="approved"
    if r.sort and r.sort.metric not in metrics:invalid("Sort must use a selected metric")
    if r.limit and (not r.sort or not r.group_by):invalid("Rank limit requires metric sort and grouping")
    for k in ("created_in","approved_in","posted_in"):
        v=getattr(r.filters,k)
        if v is not None:f[k]=window(v)
    if "order_value" in f:
        a=r.filters.order_value
        raw=int(Decimal(a.usd)*100)
        if raw>2**63-1:invalid("Amount outside supported range")
        f["order_value"]=(a.op,raw)
    return QuerySpec("analyze",context,metrics,tuple(r.group_by),tuple(sorted(f.items())),(r.sort.metric,r.sort.direction) if r.sort else (),r.limit)
