"""Contrats des commandes locales (pas des messages ISO officiels)."""
from typing import Annotated, Literal
from pydantic import Field
from app.models import Contract

ActionID = Annotated[str, Field(strict=True, pattern=r"^DEMO-[A-Z0-9-]{1,30}$")]

class IsoAdvance(Contract):
    ActionID: ActionID
    Action: Literal["dispatch","settle","reject","partial"]
