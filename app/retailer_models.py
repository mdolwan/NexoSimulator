"""Profil pédagogique inspiré de NEXO Retailer 3.1 (non officiel)."""
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BeforeValidator, Field, model_validator

from app.models import Amount, Contract, Currency, date_input

DemoEndpointID = Annotated[str, Field(strict=True, pattern=r"^DEMO-[A-Z0-9-]{1,24}$")]
ServiceID = Annotated[str, Field(strict=True, pattern=r"^[A-Za-z0-9-]{1,10}$")]
SaleTransactionID = Annotated[str, Field(strict=True, pattern=r"^TX-[A-Z0-9-]{1,30}$")]
POITransactionID = Annotated[str, Field(strict=True, pattern=r"^POI-[0-9a-f]{32}$")]
Category = Literal["Payment", "TransactionStatus", "Abort", "Reversal"]

def aware_date(value):
    date_input(value)
    if datetime.fromisoformat(value.replace("Z", "+00:00")).utcoffset() is None:
        raise ValueError("Fuseau horaire obligatoire")
    return value

AwareDate = Annotated[str, BeforeValidator(aware_date)]

class RetailerHeader(Contract):
    ProtocolVersion: Literal["3.1"]
    MessageClass: Literal["Service"]
    MessageCategory: Category
    MessageType: Literal["Request"]
    ServiceID: ServiceID
    SaleID: DemoEndpointID
    POIID: DemoEndpointID

class RetailerSaleTransactionID(Contract):
    TransactionID: SaleTransactionID
    TimeStamp: AwareDate

class RetailerSaleData(Contract):
    SaleTransactionID: RetailerSaleTransactionID

class RetailerAmountsReq(Contract):
    Currency: Currency
    RequestedAmount: Amount

class RetailerPaymentTransaction(Contract):
    AmountsReq: RetailerAmountsReq

class RetailerPaymentData(Contract):
    PaymentType: Literal["Normal"]

class RetailerPaymentRequest(Contract):
    SaleData: RetailerSaleData
    PaymentTransaction: RetailerPaymentTransaction
    PaymentData: RetailerPaymentData

class RetailerMessageReference(Contract):
    MessageCategory: Literal["Payment"]
    ServiceID: ServiceID
    SaleID: DemoEndpointID
    POIID: DemoEndpointID

class RetailerStatusRequest(Contract):
    MessageReference: RetailerMessageReference

class RetailerAbortRequest(Contract):
    MessageReference: RetailerMessageReference
    AbortReason: Literal["CashierCancel"] = "CashierCancel"

class RetailerPOITransactionID(Contract):
    TransactionID: POITransactionID

class RetailerOriginalTransaction(Contract):
    POITransactionID: RetailerPOITransactionID

class RetailerReversalRequest(Contract):
    OriginalPOITransaction: RetailerOriginalTransaction
    ReversalReason: Literal["MerchantCancel", "Refund"]
    ReversedAmount: Amount | None = None

    @model_validator(mode="after")
    def check_reversal(self):
        if self.ReversalReason == "Refund" and self.ReversedAmount is None:
            raise ValueError("Montant du remboursement requis")
        if self.ReversalReason == "MerchantCancel" and self.ReversedAmount is not None:
            raise ValueError("Annulation totale uniquement")
        return self

class RetailerMessage(Contract):
    MessageHeader: RetailerHeader
    PaymentRequest: RetailerPaymentRequest | None = None
    TransactionStatusRequest: RetailerStatusRequest | None = None
    AbortRequest: RetailerAbortRequest | None = None
    ReversalRequest: RetailerReversalRequest | None = None

    @model_validator(mode="after")
    def check_message(self):
        expected = self.MessageHeader.MessageCategory + "Request"
        present = [k for k in ("PaymentRequest", "TransactionStatusRequest",
                              "AbortRequest", "ReversalRequest") if getattr(self,k) is not None]
        if present != [expected]:
            raise ValueError("Le corps doit correspondre à la catégorie")
        body = getattr(self, expected)
        if expected in ("AbortRequest", "TransactionStatusRequest"):
            ref = body.MessageReference
            if (ref.SaleID, ref.POIID) != (self.MessageHeader.SaleID, self.MessageHeader.POIID):
                raise ValueError("Référence hors périmètre")
        return self

class RetailerEnvelope(Contract):
    SaleToPOIRequest: RetailerMessage
