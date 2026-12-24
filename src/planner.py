"""Deterministic stage plan; only the application's resolved QuerySpec enters here."""
from dataclasses import dataclass,asdict
from .resolve import QuerySpec

@dataclass(frozen=True)
class Stage:
    name:str
    operation:str
    inputs:tuple[str,...]
    key:tuple[str,...]
    relationship:str|None=None

@dataclass(frozen=True)
class QueryPlan:
    spec: QuerySpec
    stages:tuple[Stage,...]
    dependencies:tuple[str,...]=()
    def trace(self):
        return [asdict(s) for s in self.stages]

def plan(spec,catalog,context):
    if not isinstance(spec,QuerySpec) or spec.context!=context:
        raise ValueError("Unvalidated or stale specification")
    if spec.kind=="lookup":
        return QueryPlan(spec,(Stage("employee_facts" if spec.entity=="employee" else "supplier_facts","lookup",(),("id",)),))
    if spec.kind=="list":
        if spec.field=="supplier":
            stages=(Stage("eligible_orders","filter",(),("po_id",)),
                    Stage("distinct_suppliers","distinct",("eligible_orders",),("supplier_id",),"order_supplier"),
                    Stage("supplier_labels","label",("distinct_suppliers",),("supplier_id",),"order_supplier"))
        else:
            stages=(Stage("eligible_orders","filter",(),("po_id",)),
                    Stage("order_lines","expand",("eligible_orders",),("po_id","line_no"),"order_lines"),
                    Stage("distinct_products","distinct",("order_lines",),("product_id",),"line_product"),
                    Stage("product_labels","label",("distinct_products",),("product_id",),"line_product"))
        return QueryPlan(spec,stages)
    deps=set()
    for m in spec.metrics:deps.update(catalog.metrics[m]["private"]["dependencies"])
    if "order_value" in dict(spec.filters):deps.add("ordered_cents")
    stages=[Stage("eligible_orders","filter",(),("po_id",))]
    prev="eligible_orders"
    if any(k in dict(spec.filters) for k in ("contains_category","contains_product")):
        stages.append(Stage("membership","exists_filter",(prev,),("po_id",),"order_lines"))
        prev="membership"
    if "ordered_cents" in deps:
        stages.append(Stage("line_totals","aggregate",(prev,),("po_id",),"order_lines"))
        stages.append(Stage("orders_with_line_totals","join",(prev,"line_totals"),("po_id",),"order_lines"))
        prev="orders_with_line_totals"
    if "order_value" in dict(spec.filters):
        stages.append(Stage("qualified_orders","filter",(prev,),("po_id",)))
        prev="qualified_orders"
    if "paid_cents" in deps:
        stages.append(Stage("payment_totals","aggregate",(prev,),("po_id",),"order_payments"))
        stages.append(Stage("per_order","left_join",(prev,"payment_totals"),("po_id",),"order_payments"))
        prev="per_order"
    if "line_cents" in deps:
        stages.append(Stage("matching_lines","expand",(prev,),("po_id","line_no"),"order_lines"))
        prev="matching_lines"
        stages.append(Stage("mapped_products","lookup_unique",(prev,),("po_id","line_no"),"line_product"))
        prev="mapped_products"
    stages.append(Stage("grouped","aggregate",(prev,),spec.group_by))
    for d in spec.group_by:
        if d in ("supplier","buyer","product"):
            stages.append(Stage("label_"+d,"label",("grouped",),spec.group_by,"line_product" if d=="product" else "order_"+d))
    # Verify both aggregate branches are unique on the complete join key.
    known={}
    for stage in stages:
        if stage.relationship and stage.relationship not in catalog.relationships:
            raise ValueError("Unknown edge")
        if any(i not in known for i in stage.inputs):raise ValueError("Unproved stage input")
        if stage.operation in ("join","left_join") and any(known[i].key!=("po_id",) for i in stage.inputs):
            raise ValueError("Unsafe join")
        known[stage.name]=stage
    return QueryPlan(spec,tuple(stages),tuple(sorted(deps)))
