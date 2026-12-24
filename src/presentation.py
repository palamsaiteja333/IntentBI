"""Only local, deterministic rendering of typed rows."""
from fractions import Fraction
from decimal import Decimal,ROUND_HALF_UP

def money(cents):
    if cents is None:return "N/A"
    f=Fraction(cents)
    return f"${(Decimal(f.numerator)/Decimal(f.denominator)/100).quantize(Decimal('0.01'),rounding=ROUND_HALF_UP):,.2f}"

def present(spec,rows,catalog):
    out=[]
    if spec.kind=="list":
        scope=dict(spec.filters)["status"]
        label="all order statuses" if scope=="all" else scope+" orders"
        return rows, f"Scope: {label}. "+("; ".join(r["name"] for r in rows) if rows else "No matching records.")
    if spec.kind=="lookup":
        for row in rows:
            clean={}
            for a in spec.attributes:
                if a in ("residence","registered_location"):
                    clean[a]=", ".join(row[f"{a}_{i}"] for i in range(3))
                else:clean[a]=row[a]
            out.append(clean)
        if out and spec.entity=="employee" and spec.attributes==("residence",):
            location=out[0]["residence"]
            if location.endswith(", US"):location=location[:-4]+", United States"
            return out,f"According to the available records, the employee currently lives in {location}."
        return out,"; ".join(f"{k.replace('_',' ')}: {v}" for k,v in out[0].items()) if out else "No match."
    for row in rows:
        clean={k:v for k,v in row.items() if not k.startswith("_")}
        for m in spec.metrics:
            if catalog.metrics[m]["private"]["reduce"]=="average":
                clean[m]=Fraction(clean[m],row["_count"]) if row["_count"] else None
        out.append(clean)
    if spec.sort:
        m,d=spec.sort
        # Stable grouping order is already established in the compiled statement.
        present_rows=[r for r in out if r[m] is not None]
        absent=[r for r in out if r[m] is None]
        out=sorted(present_rows,key=lambda r:r[m],reverse=d=="desc")+absent
    cutoff_tie=bool(spec.limit and spec.sort and len(out)>spec.limit
                    and out[spec.limit-1][spec.sort[0]] is not None
                    and out[spec.limit-1][spec.sort[0]]==out[spec.limit][spec.sort[0]])
    if spec.limit:out=out[:spec.limit]
    if not out or not any(r["_count"] for r in rows):return out,"No matching orders."
    lines=[]
    for r in out:
        label=", ".join(str(r.get(d+"_label",r[d])) for d in spec.group_by) or "Total"
        measures=[]
        for m in spec.metrics:
            rule=catalog.metrics[m]["public"]
            value=r[m] if rule["unit"]=="count" else money(r[m])
            measures.append(f"{rule['label']}: {value}")
        if r.get("outstanding_balance",0)<0:measures.append("Overpayment")
        lines.append(label+" | "+" · ".join(measures))
    window_labels={"approved_in":"Approved dates","created_in":"Creation dates","posted_in":"Payment posting dates"}
    interpretation=[f"{window_labels[k]}: {v[0]} to before {v[1]}" for k,v in spec.filters if k in window_labels]
    if "posted_in" not in dict(spec.filters) and ("posted_payments" in spec.metrics or "outstanding_balance" in spec.metrics):
        interpretation.append("Posted payments through 2027-01-15; unpaid orders retained")
    if cutoff_tie:interpretation.append("Tie at ranking cutoff: limited to requested N; stable group ID breaks ties.")
    return out,"\n".join(interpretation+lines)+"\nUSD; as of January 15, 2027."
