"""Public request contract. No physical SQL identifiers are exposed."""
from typing import Annotated, Literal, Union
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator, model_validator

class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    @model_validator(mode="before")
    @classmethod
    def reject_explicit_null(cls, data):
        if isinstance(data,dict) and any(value is None for value in data.values()):
            raise ValueError("Omit optional fields instead of supplying null")
        return data

Nonblank = Annotated[str, Field(min_length=1, pattern=r"\S")]
class Window(Strict):
    from_: Annotated[str,Field(pattern=r"^\d{4}-\d{2}-\d{2}$")] = Field(alias="from")
    through: Annotated[str,Field(pattern=r"^\d{4}-\d{2}-\d{2}$")]

class Amount(Strict):
    op: Literal["gt","gte","eq","lte","lt"]
    usd: Annotated[str,Field(pattern=r"^\d+(\.\d{1,2})?$")]

class Filters(Strict):
    buyer: Nonblank | None = None
    supplier: Nonblank | None = None
    department: Nonblank | None = None
    status: Literal["draft","pending","approved","rejected"] | None = None
    created_in: str | Window | None = None
    approved_in: str | Window | None = None
    posted_in: str | Window | None = None
    order_value: Amount | None = None
    line_category: Nonblank | None = None
    line_product: Nonblank | None = None
    contains_category: Nonblank | None = None
    contains_product: Nonblank | None = None

class Sort(Strict):
    metric: Nonblank
    direction: Literal["asc","desc"]

def unique(values):
    if len(set(values)) != len(values):
        raise ValueError("Repeated members are not allowed")
    return values

class Lookup(Strict):
    kind: Literal["lookup"]
    entity: Literal["employee","supplier"]
    name: Nonblank
    attributes: Annotated[list[Nonblank],Field(min_length=1)]
    _unique = field_validator("attributes")(unique)

class ListFilters(Strict):
    buyer: Nonblank | None = None
    supplier: Nonblank | None = None
    status: Literal["draft","pending","approved","rejected","all"] | None = None

class ListRequest(Strict):
    kind: Literal["list"]
    field: Literal["supplier","product"]
    filters: ListFilters

class Analyze(Strict):
    kind: Literal["analyze"]
    metrics: Annotated[list[Nonblank],Field(min_length=1)]
    group_by: list[Literal["supplier","buyer","department","order","product","category"]] = Field(default_factory=list)
    filters: Filters = Field(default_factory=Filters)
    sort: Sort | None = None
    limit: Annotated[int,Field(gt=0)] | None = None
    _unique = field_validator("metrics","group_by")(unique)

REQUEST = TypeAdapter(Annotated[Union[Lookup,ListRequest,Analyze],Field(discriminator="kind")])
