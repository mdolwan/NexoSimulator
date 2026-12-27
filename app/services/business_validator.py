"""Règles métier du profil DEMO, sans autorisation ou transfert réel."""
from decimal import Decimal
from app.models import NexoRequest, IsoRequest

# Profil de démonstration limité, et non une liste ISO 4217 exhaustive.
CURRENCY_SCALE = {"EUR": 2, "USD": 2, "GBP": 2, "CHF": 2, "CAD": 2, "JPY": 0}
DEMO_CARDS = frozenset({"4111111111111111"})

def demo_iban(account: str) -> str:
    """IBAN fictif à banque/agence 00000, réservé aux exemples locaux."""
    bban = "0000000000" + account + "00"
    remainder = int(bban + "152700") % 97  # FR -> 15, 27
    return f"FR{98-remainder:02d}{bban}"

DEMO_IBANS = frozenset({demo_iban("00000000001"), demo_iban("00000000002")})

class BusinessError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)

def check_amount(amount: Decimal, currency: str):
    if currency not in CURRENCY_SCALE:
        raise BusinessError("UNSUPPORTED_CURRENCY")
    if amount <= 0:
        raise BusinessError("NON_POSITIVE_AMOUNT")
    quantum = Decimal(1).scaleb(-CURRENCY_SCALE[currency])
    if amount != amount.quantize(quantum):
        raise BusinessError("INVALID_AMOUNT_PRECISION")

def validate_nexo(model: NexoRequest):
    txn = model.saleRequest.paymentTransaction
    check_amount(txn.amountsReq.requestedAmount, txn.amountsReq.currency)
    if txn.paymentData and txn.paymentData.cardNumber not in DEMO_CARDS:
        raise BusinessError("DEMO_CARD_ONLY")

def validate_iso(model: IsoRequest):
    group = model.CstmrCdtTrfInitn
    group_total = Decimal(0)
    group_count = 0
    currencies = set()
    payment_ids, transfer_ids = set(), set()
    for block in group.PmtInf:
        if block.PmtInfId in payment_ids:
            raise BusinessError("DUPLICATE_PAYMENT_ID")
        payment_ids.add(block.PmtInfId)
        if block.DbtrAcct.Id.IBAN not in DEMO_IBANS:
            raise BusinessError("DEMO_IBAN_ONLY")
        block_total = Decimal(0)
        if block.NbOfTxs != len(block.CdtTrfTxInf):
            raise BusinessError("TRANSACTION_COUNT_MISMATCH")
        for txn in block.CdtTrfTxInf:
            if txn.CdtrAcct.Id.IBAN not in DEMO_IBANS:
                raise BusinessError("DEMO_IBAN_ONLY")
            if txn.PmtId.EndToEndId in transfer_ids:
                raise BusinessError("DUPLICATE_TRANSFER_ID")
            transfer_ids.add(txn.PmtId.EndToEndId)
            amt = txn.Amt.InstdAmt
            check_amount(amt.value, amt.currency)
            currencies.add(amt.currency)
            block_total += amt.value
        if block.CtrlSum != block_total:
            raise BusinessError("CONTROL_SUM_MISMATCH")
        group_count += len(block.CdtTrfTxInf)
        group_total += block_total
    if len(currencies) != 1:
        raise BusinessError("MIXED_CURRENCIES_NOT_SUPPORTED")
    if group.GrpHdr.NbOfTxs != group_count:
        raise BusinessError("TRANSACTION_COUNT_MISMATCH")
    if group.GrpHdr.CtrlSum != group_total:
        raise BusinessError("CONTROL_SUM_MISMATCH")
