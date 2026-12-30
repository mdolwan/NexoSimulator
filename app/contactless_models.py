"""Strict local request contracts for the Type A teaching lab."""
from typing import Literal
from pydantic import Field, StrictInt, StrictStr
from app.smartcard_models import CardContract, CardRevision

class CLCreate(CardContract):
    mode: Literal["single","collision","empty"]="single"

class CLPrepare(CardRevision):
    action: Literal["reqa","anticollision","resolve","select_uid","rats","ppse","select_aid","gpo","read_record","generate_ac"]
    target: Literal["08A1B2C3","08A1B2C7"]|None=None
    amountMinor: StrictStr|None=Field(default=None,min_length=12,max_length=12)
    currency: Literal["978","840","826","756","124","392"]|None=None
    tvr: Literal["zero","demo_flag"]|None=None

class CLRfExchange(CardRevision):
    hex: StrictStr=Field(min_length=2,max_length=68)
    bitLength: StrictInt=Field(ge=1,le=72)

class CLApduExchange(CardRevision):
    apdu: StrictStr=Field(min_length=2,max_length=1076)
