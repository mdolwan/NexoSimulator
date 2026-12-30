"""Strict transport envelopes for the private ISO 8583 demo profile."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, StrictStr, StrictBool

class ISO8583Encode(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    mti: StrictStr = Field(max_length=4)
    fields: dict[str, StrictStr] = Field(max_length=16)

class ISO8583Decode(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    wire: StrictStr = Field(min_length=1,max_length=2048)


class ISO8583Prepare(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    sessionId: StrictStr = Field(min_length=36,max_length=36)
    mti: Literal['0100','0200','0400','0420','0800']
    cardId: StrictStr | None = Field(default=None,max_length=24)
    amount: StrictStr | None = Field(default=None,max_length=13)
    networkCode: Literal['001','002','301'] | None = None
    originalRrn: StrictStr | None = Field(default=None,max_length=12)
    linkedAction: Literal['capture','refund'] | None = None
    emvData: StrictStr | None = Field(default=None,min_length=2,max_length=512)

class ISO8583Send(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    sessionId: StrictStr = Field(min_length=36,max_length=36)
    wire: StrictStr = Field(min_length=1,max_length=2048)
    scenario: Literal['normal','general_decline','issuer_unavailable','system_error','insufficient_funds'] = 'normal'

class ISO8583Reset(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    sessionId: StrictStr = Field(min_length=36,max_length=36)
    confirm: StrictBool

class ISO8583Expire(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    sessionId: StrictStr = Field(min_length=36,max_length=36)
    originalRrn: StrictStr = Field(min_length=12,max_length=12)
    confirm: StrictBool
