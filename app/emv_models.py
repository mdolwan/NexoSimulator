"""Transport contracts for the local educational EMV/TLV module."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, StrictStr

class EMVContract(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)

class EMVDecode(EMVContract):
    hex: StrictStr = Field(min_length=2,max_length=1024)

class EMVElement(EMVContract):
    tag: StrictStr = Field(min_length=2,max_length=6)
    value: StrictStr = Field(min_length=2,max_length=512)

class EMVEncode(EMVContract):
    elements: list[EMVElement] = Field(min_length=1,max_length=12)
    template: Literal["70","77"] | None = None

class EMVExample(EMVContract):
    amountMinor: StrictStr = Field(default="000000010000",min_length=12,max_length=12)
    currency: Literal["978","840","826","756","124","392"]="978"
    template: Literal["70","77"] | None = None
    tvr: Literal["zero","demo_flag"]="zero"
