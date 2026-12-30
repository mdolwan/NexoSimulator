"""Strict local transport contracts for the virtual smart-card lab."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr

class CardContract(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)

class CardEmpty(CardContract):
    pass

class ATRDecode(CardContract):
    hex: StrictStr = Field(min_length=2,max_length=164)

class APDUDecode(CardContract):
    hex: StrictStr = Field(min_length=2,max_length=1076)

class CardRevision(CardContract):
    sessionId: StrictStr = Field(min_length=36,max_length=36)
    revision: StrictInt = Field(ge=0,le=500)

class CardPrepare(CardRevision):
    action: Literal["select","gpo","read_record","generate_ac"]
    amountMinor: StrictStr | None=Field(default=None,min_length=12,max_length=12)
    currency: Literal["978","840","826","756","124","392"] | None=None
    tvr: Literal["zero","demo_flag"] | None=None

class CardExchange(CardRevision):
    apdu: StrictStr=Field(min_length=2,max_length=1076)
