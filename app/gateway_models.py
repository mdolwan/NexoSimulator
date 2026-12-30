"""Transport wrapper: NEXO Retailer private message + simulated card context."""
from typing import Literal
from pydantic import Field, StrictStr
from app.models import Contract
from app.retailer_models import RetailerEnvelope

class GatewayRequest(Contract):
    sessionId: StrictStr = Field(min_length=36,max_length=36)
    cardId: Literal["DEMO-ACTIVE","DEMO-LOW","DEMO-EXPIRED","DEMO-BLOCKED","DEMO-UNKNOWN"] | None = None
    scenario: Literal["normal","general_decline","issuer_unavailable","system_error","insufficient_funds"] = "normal"
    emvData: StrictStr | None = Field(default=None,min_length=2,max_length=512)
    nexo: RetailerEnvelope
