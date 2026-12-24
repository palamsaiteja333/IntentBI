"""Load the trusted catalog and expose only business vocabulary."""
from pathlib import Path
import yaml
import hashlib, json, re

ROOT = Path(__file__).resolve().parents[1]

class UniqueLoader(yaml.SafeLoader):
    pass

def mapping(loader,node,deep=False):
    result={}
    for k,v in node.value:
        key=loader.construct_object(k,deep=deep)
        if key in result:
            raise ValueError(f"Duplicate catalog key: {key}")
        result[key]=loader.construct_object(v,deep=deep)
    return result
UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,mapping)

class Catalog:
    def __init__(self,path=ROOT/"catalog/procurement.yaml"):
        self.data=yaml.load(Path(path).read_text(),Loader=UniqueLoader)
        if self.data["revision"]!="procurement.v1" or self.data["currency"]!="USD" or self.data["snapshot"]!="2027-01-15":
            raise ValueError("Incompatible catalog context")
        self.metrics=self.data["metrics"]
        self.sources=self.data["sources"]
        self.relationships=self.data["relationships"]
        # This prototype has one trusted schema and a small set of supported reducers.
        cardinalities={"order_buyer":"zero_or_many","order_supplier":"zero_or_many",
                       "order_lines":"one_or_many","line_product":"zero_or_many","order_payments":"zero_or_many"}
        if set(self.relationships)!=set(cardinalities) or any(
            edge.get("children_per_parent")!=cardinalities[name] for name,edge in self.relationships.items()):
            raise ValueError("Unexpected relationship registry")
        source_fields={
            "employee":"table key first_name last_name department residence years_of_experience",
            "supplier":"table key name registered_location",
            "order":"table key buyer supplier department created_in approved_in status",
            "line":"table key order product quantity price",
            "payment":"table key order amount status posted_in",
            "product":"table key name category",
        }
        if set(self.sources)!=set(source_fields) or any(set(self.sources[k])!=set(fields.split()) for k,fields in source_fields.items()):
            raise ValueError("Missing or unexpected source mapping")
        order_groups={"supplier","buyer","department","order"}
        line_groups=order_groups|{"product","category"}
        for name,metric in self.metrics.items():
            if not re.fullmatch(r"[a-z][a-z0-9_]*",name) or name in line_groups or name.endswith("_label"):
                raise ValueError("Invalid metric ID")
            public,private=metric["public"],metric["private"]
            reducer=private["reduce"]
            deps=private["dependencies"]
            groups=public["group_by"]
            if reducer not in {"sum","difference","count","average","min","max"}:
                raise ValueError("Unknown reducer")
            if not isinstance(deps,list) or not set(deps)<={"ordered_cents","paid_cents","line_cents"}:
                raise ValueError("Unknown metric dependency")
            if reducer=="count":
                valid=deps==[] and public["unit"]=="count"
            elif reducer=="difference":
                valid=deps==["ordered_cents","paid_cents"] and public["unit"]=="USD"
            else:
                valid=len(deps)==1 and public["unit"]=="USD"
            if not valid or type(private["approved_only"]) is not bool:
                raise ValueError("Invalid reducer dependencies or unit")
            line_metric=name=="approved_line_value"
            if ("line_cents" in deps)!=line_metric or (line_metric and reducer!="sum"):
                raise ValueError("Unsupported metric grain")
            if not isinstance(groups,list) or len(groups)!=len(set(groups)) or not set(groups)<=(line_groups if line_metric else order_groups):
                raise ValueError("Unsafe metric grouping")
        self.fingerprint=hashlib.sha256(json.dumps(self.data,sort_keys=True).encode()).hexdigest()[:16]
    def public_view(self):
        return {k:v["public"].copy() for k,v in self.metrics.items()}
    def public_prompt_view(self):
        return {"metrics":self.public_view(),
                "lookup_attributes":self.data["public_lookup_attributes"],
                "filter_meanings":self.data["public_filter_meanings"]}
    def validate_schema(self,tables):
        expected_edges=set()
        for source in self.sources.values():
            table=tables[source["table"]]
            for field,value in source.items():
                if field=="table": continue
                for col in value if isinstance(value,list) else [value]:
                    if col not in table.c: raise ValueError("Unmapped field")
            key=source["key"]; key=key if isinstance(key,list) else [key]
            if list(table.primary_key.columns.keys())!=key:
                raise ValueError("Unexpected primary key")
        for edge in self.relationships.values():
            pt,pc=edge["parent_key"].split("."); ct,cc=edge["child_key"].split(".")
            if list(tables[pt].primary_key.columns.keys())!=[pc]:
                raise ValueError("Unproved parent uniqueness")
            if not any(f.target_fullname==edge["parent_key"] for f in tables[ct].c[cc].foreign_keys):
                raise ValueError("Unknown relationship")
            expected_edges.add((ct,cc,pt,pc))
        actual={(t.name,c.name,*f.target_fullname.split(".")) for t in tables.values() for c in t.c for f in c.foreign_keys}
        if actual!=expected_edges: raise ValueError("Unapproved foreign key")
