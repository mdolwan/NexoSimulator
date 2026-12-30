"""Strict wrapper for the single, explicit end-to-end demo purchase."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr

class JourneyContract(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True)

class JourneySession(JourneyContract):
    sessionId: StrictStr=Field(min_length=36,max_length=36)

class JourneyPrepare(JourneySession):
    mode: Literal["contact","contactless","no_card","collision"]
    cardId: Literal["DEMO-ACTIVE","DEMO-LOW","DEMO-EXPIRED","DEMO-BLOCKED","DEMO-UNKNOWN"]
    amount: StrictStr=Field(min_length=1,max_length=13)
    scenario: Literal["normal","general_decline","issuer_unavailable","system_error","insufficient_funds"]="normal"

class JourneySend(JourneySession):
    journeyId: StrictStr=Field(pattern=r"^[A-F0-9]{24}$")

class JourneyReplay(JourneySession):
    revision: StrictInt=Field(ge=1,le=9999)
