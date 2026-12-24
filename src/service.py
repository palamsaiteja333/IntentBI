"""Offline deterministic request service. No model calls, raw SQL or cached answers."""
import json
from copy import deepcopy
from uuid import uuid4
from dataclasses import asdict,dataclass,field,replace
from pathlib import Path
from time import perf_counter
from pydantic import ValidationError
from sqlalchemy import MetaData
from sqlalchemy.exc import SQLAlchemyError
from .catalog import Catalog
from .resolve import resolve,Rejected,QuerySpec
from .planner import plan
from .compiler import Compiler
from .executor import open_readonly,read,ExecutionLimitError
from .presentation import present

@dataclass(frozen=True)
class PendingSelection:
    turn_id:str
    context:tuple
    arguments:dict
    role:str
    allowed_ids:tuple
    prior_selections:tuple=()

@dataclass
class Outcome:
    status:str
    answer:str
    rows:list=field(default_factory=list)
    trace:dict=field(default_factory=dict)
    pending:PendingSelection|None=None
    validated_spec:QuerySpec|None=None

class BusinessService:
    def __init__(self,snapshot,*,catalog_path=None):
        self.catalog=Catalog() if catalog_path is None else Catalog(catalog_path)
        self.snapshot=Path(snapshot).resolve(strict=True)
        try:
            manifest=json.loads((self.snapshot.parent/"manifest.json").read_text())
            if (manifest["synthetic"] is not True or manifest["schema_version"]!=1
                or manifest["reporting_date"]!=self.catalog.data["snapshot"]
                or manifest["currency"]!=self.catalog.data["currency"]
                or manifest["timezone"]!=self.catalog.data["timezone"]
                or self.snapshot.name not in {e["file"] for e in manifest["datasets"].values()}):
                raise ValueError("Incompatible synthetic snapshot manifest")
        except (OSError,KeyError,TypeError) as exc:
            raise ValueError("Missing or invalid snapshot manifest") from exc
        self.engine=open_readonly(self.snapshot)
        self.context=("procurement.v1","2027-01-15","USD",self.snapshot.name,"synthetic-demo","sqlite",self.catalog.fingerprint)
        try:
            meta=MetaData()
            meta.reflect(bind=self.engine)
            self.catalog.validate_schema(meta.tables)
            self.compiler=Compiler(meta.tables,self.catalog)
        except Exception:
            self.engine.dispose()
            raise
    def close(self): self.engine.dispose()
    def ask(self,arguments):
        return self._ask(arguments,{},uuid4().hex)

    def resume(self,pending,choice_id,turn_id):
        if not isinstance(pending,PendingSelection) or pending.context!=self.context or pending.turn_id!=turn_id or choice_id not in pending.allowed_ids:
            return Outcome("invalid","Selection is invalid or stale. Ask a new question.")
        chosen=dict(pending.prior_selections)
        chosen[pending.role]=choice_id
        return self._ask(deepcopy(pending.arguments),chosen,pending.turn_id)

    def _clarify(self,arguments,role,candidates,selected,turn_id,trace):
        pending=PendingSelection(turn_id,self.context,deepcopy(arguments),role,tuple(c["id"] for c in candidates),tuple(sorted(selected.items())))
        return Outcome("clarify",f"Which matching {role.replace('_',' ')} did you mean?",candidates,trace,pending=pending)

    def _ask(self,arguments,selected,turn_id):
        start=perf_counter()
        trace={"mode":"offline","dataset":self.snapshot.name}
        try:
            spec=resolve(arguments,self.catalog,self.context)
            if spec.kind=="lookup":
                # Resolve identity using a compiler-built read-only lookup without retrieving private facts.
                c=self.compiler.candidates(spec)
                candidates=read(self.engine,c.statement,c.bindings)
                if not candidates:return Outcome("no_match","No matching entity.",trace=trace)
                if "entity" in selected:
                    if selected["entity"] not in {c["id"] for c in candidates}: return Outcome("invalid","Selection is no longer valid.",trace=trace)
                    identity=selected["entity"]
                elif len(candidates)>1:
                    return self._clarify(arguments,"entity",candidates,selected,turn_id,trace)
                else: identity=candidates[0]["id"]
                spec=replace(spec,identity=identity,name=None)
            if spec.kind in ("list","analyze"):
                filters=dict(spec.filters)
                identity_roles={"buyer":"employee","supplier":"supplier","line_product":"product","contains_product":"product"}
                for k,entity in identity_roles.items():
                    if k not in filters:continue
                    preflight=QuerySpec("lookup",self.context,entity=entity,name=filters[k].strip())
                    c=self.compiler.candidates(preflight)
                    candidates=read(self.engine,c.statement,c.bindings)
                    if not candidates:return Outcome("no_match",f"No matching {k.replace('_',' ')}.",trace=trace)
                    if k in selected:
                        if selected[k] not in {c["id"] for c in candidates}:return Outcome("invalid","Selection is no longer valid.",trace=trace)
                        filters[k]=selected[k]
                    elif len(candidates)>1:
                        return self._clarify(arguments,k,candidates,selected,turn_id,trace)
                    else:filters[k]=candidates[0]["id"]
                spec=replace(spec,filters=tuple(sorted(filters.items())))
            return self._execute(spec,trace,start)
        except ValidationError:
            return Outcome("invalid","Invalid or prohibited request arguments.",trace=trace)
        except Rejected as exc:
            return Outcome(exc.status,str(exc),trace=trace)
        except ExecutionLimitError as exc:
            return Outcome("error",str(exc),trace=trace)
        except (SQLAlchemyError,ValueError,KeyError,OverflowError):
            return Outcome("error","Could not complete this query.",trace=trace)


    def rerun(self,spec):
        trace={"mode":"deterministic_rerun","dataset":self.snapshot.name}
        if not isinstance(spec,QuerySpec) or spec.context!=self.context:
            return Outcome("invalid","Validated request is stale. Ask a new question.",trace=trace)
        try:
            return self._execute(spec,trace,perf_counter())
        except ExecutionLimitError as exc:
            return Outcome("error",str(exc),trace=trace)
        except (SQLAlchemyError,ValueError,KeyError,OverflowError):
            return Outcome("error","Could not complete this query.",trace=trace)

    def _execute(self,spec,trace,start):
        checked=plan(spec,self.catalog,self.context)
        compiled=self.compiler.compile(checked)
        sql,bindings=compiled.evidence()
        rows=read(self.engine,compiled.statement,compiled.bindings)
        output,answer=present(spec,rows,self.catalog)
        trace.update(spec=asdict(spec),plan=checked.trace(),sql=sql,bindings=bindings,elapsed_ms=round((perf_counter()-start)*1000,3),row_count=len(rows))
        empty=(spec.kind=="analyze" and (not rows or not any(r["_count"] for r in rows))) or (spec.kind=="list" and not rows)
        return Outcome("empty" if empty else "ok",answer,output,trace,validated_spec=spec)
