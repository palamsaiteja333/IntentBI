"""SQLAlchemy Core compiler. Schema expressions come from trusted catalog mappings."""
from dataclasses import dataclass
from sqlalchemy import select,func,bindparam,String,Integer,literal,or_,exists
from sqlalchemy.dialects import sqlite
from .planner import QueryPlan,plan as expected_plan

@dataclass(frozen=True)
class Compiled:
    statement: object
    bindings: dict
    def evidence(self):
        sql=self.statement.compile(dialect=sqlite.dialect(paramstyle="named"))
        return str(sql),{**sql.params,**self.bindings}

class Compiler:
    def __init__(self,tables,catalog):
        self.tables=tables
        self.catalog=catalog

    def source(self,key):
        m=self.catalog.sources[key]
        return self.tables[m["table"]],m

    def candidates(self,spec):
        t,m=self.source(spec.entity)
        name=bindparam("name",type_=String())
        if spec.entity=="employee":
            full=t.c[m["first_name"]]+literal(" ")+t.c[m["last_name"]]
            condition=or_(func.lower(t.c[m["first_name"]])==func.lower(name),func.lower(full)==func.lower(name))
            fields=[full.label("name"),t.c[m["department"]].label("department")]
        else:
            condition=func.lower(t.c[m["name"]])==func.lower(name)
            fields=[t.c[m["name"]].label("name")]
        return Compiled(select(t.c[m["key"]].label("id"),*fields).select_from(t).where(condition).order_by(t.c[m["key"]]),{"name":spec.name})

    def compile(self,plan):
        if not isinstance(plan,QueryPlan):raise ValueError("Checked plan required")
        spec=plan.spec
        if expected_plan(spec,self.catalog,spec.context)!=plan:
            raise ValueError("Plan does not match the trusted planner")
        if spec.kind=="lookup":
            if not spec.identity:raise ValueError("Resolved identity required")
            t,m=self.source(spec.entity)
            fields=[]
            for attr in spec.attributes:
                col=m["department"] if attr=="current_department" else m[attr]
                if isinstance(col,list):
                    # Return raw facts separately; local presentation combines them.
                    fields.extend(t.c[x].label(f"{attr}_{i}") for i,x in enumerate(col))
                else: fields.append(t.c[col].label(attr))
            return Compiled(select(*fields).select_from(t).where(t.c[m["key"]]==bindparam("identity",type_=String())),{"identity":spec.identity})

        if spec.kind=="list":
            o,om=self.source("order")
            filters=dict(spec.filters)
            cutoff=bindparam("snapshot_end",type_=String())
            base=select(o.c[om["key"]].label("po_id"),o.c[om["supplier"]].label("supplier_id")).select_from(o).where(o.c[om["created_in"]]<cutoff)
            binds={"snapshot_end":"2027-01-16"}
            status=filters["status"]
            if status!="all":
                base=base.where(o.c[om["status"]]==bindparam("list_status",type_=String()))
                binds["list_status"]=status.upper()
                if status=="approved":base=base.where(o.c[om["approved_in"]]<cutoff)
            if spec.field=="supplier":
                eligible=base.where(o.c[om["buyer"]]==bindparam("buyer_identity",type_=String())).cte("eligible_orders")
                binds["buyer_identity"]=filters["buyer"]
                ids=select(eligible.c.supplier_id.label("id")).distinct().cte("distinct_suppliers")
                t,m=self.source("supplier")
            else:
                eligible=base.where(o.c[om["supplier"]]==bindparam("supplier_identity",type_=String())).cte("eligible_orders")
                binds["supplier_identity"]=filters["supplier"]
                l,lm=self.source("line")
                ids=select(l.c[lm["product"]].label("id")).select_from(l.join(eligible,l.c[lm["order"]]==eligible.c.po_id)).distinct().cte("distinct_products")
                t,m=self.source("product")
            stmt=select(ids.c.id,t.c[m["name"]].label("name")).select_from(ids.join(t,ids.c.id==t.c[m["key"]])).order_by(ids.c.id)
            return Compiled(stmt,binds)
        bindings={}
        def param(key,value,t=String()):
            bindings[key]=value
            return bindparam(key,type_=t)
        def window(conditions,col,role,dates):
            conditions.extend([col>=param(role+"_start",dates[0]),col<param(role+"_end",dates[1])])
        f=dict(spec.filters)
        o,om=self.source("order")
        l,lm=self.source("line")
        p,pm=self.source("payment")
        product,prm=self.source("product")
        filters=[o.c[om["created_in"]]<param("snapshot_end","2027-01-16")]
        if "status" in f: filters.append(o.c[om["status"]]==param("approval_state",f["status"].upper()))
        if f.get("status")=="approved":filters.append(o.c[om["approved_in"]]<param("approval_cutoff","2027-01-16"))
        if "department" in f:filters.append(func.lower(o.c[om["department"]])==param("department",f["department"]))
        for role in ("buyer","supplier"):
            if role in f:filters.append(o.c[om[role]]==param(role+"_identity",f[role]))
        for role in ("created_in","approved_in"):
            if role in f:window(filters,o.c[om[role]],role,f[role])
        stage=select(o.c[om["key"]].label("po_id"),o.c[om["buyer"]].label("buyer"),o.c[om["supplier"]].label("supplier"),o.c[om["department"]].label("department")).select_from(o).where(*filters).cte("eligible_orders")
        if any(k in f for k in ("contains_category","contains_product")):
            membership=[]
            if "contains_category" in f:
                membership.append(func.lower(product.c[prm["category"]])==func.lower(param("contains_category",f["contains_category"])))
            if "contains_product" in f:
                membership.append(l.c[lm["product"]]==param("contains_product",f["contains_product"]))
            matching=select(l.c[lm["order"]]).select_from(l.join(product,l.c[lm["product"]]==product.c[prm["key"]])).where(l.c[lm["order"]]==stage.c.po_id,*membership).correlate(stage)
            stage=select(*stage.c).select_from(stage).where(exists(matching)).cte("membership")
        if "ordered_cents" in plan.dependencies:
            totals=select(l.c[lm["order"]].label("po_id"),func.sum(l.c[lm["quantity"]]*l.c[lm["price"]]).label("ordered_cents")).select_from(l.join(stage,l.c[lm["order"]]==stage.c.po_id)).group_by(l.c[lm["order"]]).cte("line_totals")
            stage=select(*stage.c,totals.c.ordered_cents).select_from(stage.join(totals,stage.c.po_id==totals.c.po_id)).cte("orders_with_line_totals")
        if "order_value" in f:
            op,value=f["order_value"]
            operators={"gt":lambda a,b:a>b,"gte":lambda a,b:a>=b,"eq":lambda a,b:a==b,"lte":lambda a,b:a<=b,"lt":lambda a,b:a<b}
            stage=select(*stage.c).select_from(stage).where(operators[op](stage.c.ordered_cents,param("order_threshold",value,Integer()))).cte("qualified_orders")
        if "paid_cents" in plan.dependencies:
            conditions=[p.c[pm["status"]]==param("payment_state","POSTED"),p.c[pm["posted_in"]]<param("payment_cutoff","2027-01-16")]
            if "posted_in" in f:window(conditions,p.c[pm["posted_in"]],"posted_in",f["posted_in"])
            totals=select(p.c[pm["order"]].label("po_id"),func.sum(p.c[pm["amount"]]).label("paid_cents")).select_from(p.join(stage,p.c[pm["order"]]==stage.c.po_id)).where(*conditions).group_by(p.c[pm["order"]]).cte("payment_totals")
            stage=select(*stage.c,func.coalesce(totals.c.paid_cents,0).label("paid_cents")).select_from(stage.outerjoin(totals,stage.c.po_id==totals.c.po_id)).cte("per_order")
        if "line_cents" in plan.dependencies:
            conditions=[]
            if "line_category" in f:conditions.append(func.lower(product.c[prm["category"]])==func.lower(param("line_category",f["line_category"])))
            if "line_product" in f:conditions.append(l.c[lm["product"]]==param("line_product",f["line_product"]))
            stage=select(*stage.c,l.c[lm["key"][1]].label("line_no"),product.c[prm["key"]].label("product"),
                         product.c[prm["category"]].label("category"),
                         (l.c[lm["quantity"]]*l.c[lm["price"]]).label("line_cents")).select_from(
                         stage.join(l,stage.c.po_id==l.c[lm["order"]]).join(product,l.c[lm["product"]]==product.c[prm["key"]])).where(*conditions).cte("matching_lines")
        groups=[stage.c["po_id" if d=="order" else d].label(d) for d in spec.group_by]
        count=func.count(stage.c.po_id)
        fields=[count.label("_count")]
        for metric in spec.metrics:
            rule=self.catalog.metrics[metric]["private"]
            reduce=rule["reduce"];deps=rule["dependencies"]
            if reduce=="count": expr=count
            elif reduce=="difference":
                expr=func.coalesce(func.sum(stage.c[deps[0]]),0)-func.coalesce(func.sum(stage.c[deps[1]]),0)
            elif reduce in {"sum","average"}:
                expr=func.coalesce(func.sum(stage.c[deps[0]]),0)
                # Keep exact numerator plus count. Presentation divides only after reading.
            elif reduce=="min":expr=func.min(stage.c[deps[0]])
            elif reduce=="max":expr=func.max(stage.c[deps[0]])
            else:raise ValueError("Unsupported reducer")
            fields.append(expr.label(metric))
        aggregate=select(*groups,*fields).select_from(stage)
        if groups:aggregate=aggregate.group_by(*groups)
        grouped=aggregate.cte("grouped")
        from_=grouped
        result_fields=list(grouped.c)
        for d in spec.group_by:
            if d in ("supplier","buyer","product"):
                t,m=self.source({"supplier":"supplier","buyer":"employee","product":"product"}[d])
                from_=from_.join(t,grouped.c[d]==t.c[m["key"]])
                label=t.c[m["name"]] if d in ("supplier","product") else t.c[m["first_name"]]+literal(" ")+t.c[m["last_name"]]
                result_fields.append(label.label(d+"_label"))
        stmt=select(*result_fields).select_from(from_)
        if spec.group_by:stmt=stmt.order_by(*(grouped.c[d] for d in spec.group_by))
        # Python exact ratio ranking is applied only to fully grouped bounded results.
        return Compiled(stmt,bindings)
