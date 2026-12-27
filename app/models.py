"""Contrats JSON du simulateur (schémas de démonstration, non officiels)."""
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

def decimal_input(value):
    if isinstance(value, bool) or not isinstance(value, (str, int, Decimal, float)):
        raise ValueError("Montant numérique attendu")
    if isinstance(value, str) and len(value) > 40:
        raise ValueError("Montant trop long")
    return value

def count_input(value):
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise ValueError("Nombre entier attendu")
    if isinstance(value, str) and (not value.isascii() or not value.isdigit() or len(value) > 6):
        raise ValueError("Nombre entier attendu")
    return value

def date_input(value):
    if not isinstance(value, str) or "T" not in value or len(value) > 40:
        raise ValueError("Date ISO 8601 attendue")
    datetime.fromisoformat(value.replace("Z", "+00:00"))
    return value

def as_list(value):
    return [value] if isinstance(value, dict) else value

Identifier = Annotated[str, Field(strict=True, min_length=1, max_length=70, pattern=r"^[A-Za-z0-9_.:/-]+$")]
Name = Annotated[str, Field(strict=True, min_length=1, max_length=140)]
Currency = Annotated[str, Field(strict=True, pattern=r"^[A-Z]{3}$")]
Timestamp = Annotated[str, BeforeValidator(date_input)]
Amount = Annotated[Decimal, BeforeValidator(decimal_input), Field(allow_inf_nan=False, max_digits=16, decimal_places=4)]
Count = Annotated[int, BeforeValidator(count_input), Field(ge=1, le=10000)]
CardNumber = Annotated[str, Field(strict=True, pattern=r"^[0-9]{12,19}$")]
Expiry = Annotated[str, Field(strict=True, pattern=r"^(0[1-9]|1[0-2])/[0-9]{2}$")]
CVV = Annotated[str, Field(strict=True, pattern=r"^[0-9]{3,4}$")]
Iban = Annotated[str, Field(strict=True, pattern=r"^[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}$")]

class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)

class MessageHeader(Contract):
    protocolVersion: Literal["1.0"]
    messageClass: Literal["Service"]
    messageCategory: Literal["Payment"]
    messageType: Literal["SaleRequest"]
    serviceId: Identifier
    timestamp: Timestamp

class AcquirerData(Contract):
    merchantID: Identifier
    terminalID: Identifier
    acquirerID: Identifier

class AmountsReq(Contract):
    currency: Currency
    requestedAmount: Amount

class PaymentData(Contract):
    cardNumber: CardNumber
    expiryDate: Expiry
    cardholderName: Name
    cardVerificationValue: CVV

class PaymentTransaction(Contract):
    amountsReq: AmountsReq
    paymentData: PaymentData | None = None

class SaleRequest(Contract):
    saleTransactionID: Identifier
    saleToAcquirerData: AcquirerData | None = None
    paymentTransaction: PaymentTransaction

class NexoRequest(Contract):
    messageHeader: MessageHeader
    saleRequest: SaleRequest

class Party(Contract):
    Nm: Name

class GroupHeader(Contract):
    MsgId: Identifier
    CreDtTm: Timestamp
    NbOfTxs: Count
    CtrlSum: Amount
    InitgPty: Party

class AccountId(Contract):
    IBAN: Iban

class Account(Contract):
    Id: AccountId

class PaymentId(Contract):
    InstrId: Identifier
    EndToEndId: Identifier

class InstructedAmount(Contract):
    currency: Currency = Field(alias="@Ccy")
    value: Amount = Field(alias="#text")

class TransferAmount(Contract):
    InstdAmt: InstructedAmount

class CreditTransfer(Contract):
    PmtId: PaymentId
    Amt: TransferAmount
    Cdtr: Party
    CdtrAcct: Account

class PaymentInformation(Contract):
    PmtInfId: Identifier
    PmtMtd: Literal["TRF"]
    NbOfTxs: Count
    CtrlSum: Amount
    Dbtr: Party
    DbtrAcct: Account
    CdtTrfTxInf: Annotated[list[CreditTransfer], BeforeValidator(as_list, json_schema_input_type=CreditTransfer | list[CreditTransfer]), Field(min_length=1, max_length=100)]

class CustomerCreditTransferInitiation(Contract):
    GrpHdr: GroupHeader
    PmtInf: Annotated[list[PaymentInformation], BeforeValidator(as_list, json_schema_input_type=PaymentInformation | list[PaymentInformation]), Field(min_length=1, max_length=20)]

class IsoRequest(Contract):
    CstmrCdtTrfInitn: CustomerCreditTransferInitiation
