"""Lecture cohérente des indicateurs de monitoring (profil de démonstration)."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from app.storage import money_text, utc_now
from app.services.business_validator import CURRENCY_SCALE

PERIODS = (7, 30)
RETAILER_STATES = ("APPROVED", "PARTIALLY_REFUNDED", "REFUNDED", "PENDING", "DECLINED", "ABORTED", "REVERSED")
TRANSFER_STATES = ("ACCP", "PDNG", "ACSC", "RJCT")
# Les annulations totales ne sont pas des encaissements dans ce profil.
PURCHASE_STATES = frozenset({"APPROVED", "PARTIALLY_REFUNDED", "REFUNDED"})

def dashboard(database, days=7):
    """Agrégats exacts : une seule transaction SQLite en lecture, aucune mutation."""
    if days not in PERIODS:
        raise ValueError("INVALID_DASHBOARD_PERIOD")
    generated = utc_now()
    today = datetime.fromisoformat(generated.replace("Z", "+00:00")).astimezone(timezone.utc).date()
    dates = [(today - timedelta(days=i)).isoformat() for i in reversed(range(days))]
    per_day = {d: {"date": d, "payments": 0, "transfers": 0} for d in dates}

    with database.transaction() as conn:
        payments = list(conn.execute("""SELECT poi_transaction_id,poi_id,sale_id,service_id,transaction_id,
                   currency,amount_minor,refunded_minor,state,created_at,updated_at FROM nexo_payments"""))
        flows = list(conn.execute("SELECT flow_id,msgid,stage,created_at,updated_at FROM iso_flows"))
        transfers = list(conn.execute("SELECT flow_id,amount_minor,status FROM iso_transfers"))
        accounts = list(conn.execute("SELECT account_id,iban,opening_minor,balance_minor,currency FROM iso_accounts ORDER BY account_id"))
        ledger = list(conn.execute("SELECT account,amount_minor,direction FROM iso_ledger_entries"))
        audit = conn.execute("SELECT count(*) FROM audit_events").fetchone()[0]
        messages = conn.execute("SELECT count(*) FROM iso_messages").fetchone()[0]
        statements = conn.execute("SELECT count(*) FROM iso_statements").fetchone()[0]

    retailer_counts = Counter(p["state"] for p in payments)
    transfer_counts = Counter(t["status"] for t in transfers)
    currencies = defaultdict(lambda: {"count": 0, "gross": 0, "refunded": 0})
    recent = []
    flow_totals = defaultdict(int)
    flow_sizes = Counter()
    flow_date = {f["flow_id"]: f["created_at"][:10] for f in flows}
    settled = rejected = opened = 0

    # Sommes en unités mineures Python (pas de flottants ni de débordement SUM SQLite).
    for p in payments:
        c = currencies[p["currency"]]
        c["count"] += 1
        if p["state"] in PURCHASE_STATES:
            c["gross"] += p["amount_minor"]
            c["refunded"] += p["refunded_minor"]
        d = p["created_at"][:10]
        if d in per_day:
            per_day[d]["payments"] += 1
        scale = CURRENCY_SCALE[p["currency"]]
        recent.append({"protocol":"NEXO", "reference":p["transaction_id"], "state":p["state"],
            "amount":money_text(p["amount_minor"],scale), "currency":p["currency"],
            "refunded":money_text(p["refunded_minor"],scale),
            "remainingRefundable":money_text(p["amount_minor"]-p["refunded_minor"] if p["state"] in {"APPROVED","PARTIALLY_REFUNDED"} else 0,scale),
            "updatedAt":p["updated_at"], "poiTransactionId":p["poi_transaction_id"],
            "POIID":p["poi_id"],"SaleID":p["sale_id"],"ServiceID":p["service_id"]})
    for t in transfers:
        fid = t["flow_id"]
        amt = t["amount_minor"]
        flow_totals[fid] += amt
        flow_sizes[fid] += 1
        d = flow_date[fid]
        if d in per_day:
            per_day[d]["transfers"] += 1
        if t["status"] == "ACSC": settled += amt
        elif t["status"] == "RJCT": rejected += amt
        else: opened += amt
    for f in flows:
        fid=f["flow_id"]
        recent.append({"protocol":"ISO 20022", "reference":f["msgid"], "state":f["stage"],
            "amount":money_text(flow_totals[fid]), "currency":"EUR", "updatedAt":f["updated_at"],
            "transactionCount":flow_sizes[fid], "flowId":fid})

    # Une seule devise par agrégat. Les achats NEXO ne sont jamais additionnés aux virements.
    retailer_amounts = [
        {"currency":currency, "paymentCount":c["count"],
         "grossApproved":money_text(c["gross"],CURRENCY_SCALE[currency]),
         "refunded":money_text(c["refunded"],CURRENCY_SCALE[currency]),
         "netApproved":money_text(c["gross"]-c["refunded"],CURRENCY_SCALE[currency])}
        for currency,c in sorted(currencies.items())]
    turnover=defaultdict(lambda: {"debit":0,"credit":0,"count":0})
    for e in ledger:
        entry=turnover[e["account"]]
        entry["debit" if e["direction"]=="DBIT" else "credit"] += e["amount_minor"]
        entry["count"] += 1
    account_items=[]
    for a in accounts:
        totals=turnover[a["iban"]]
        account_items.append({"accountId":a["account_id"], "currency":a["currency"],
            "openingBalance":money_text(a["opening_minor"]), "balance":money_text(a["balance_minor"]),
            "delta":money_text(a["balance_minor"]-a["opening_minor"]),
            "debits":money_text(totals["debit"]), "credits":money_text(totals["credit"]),
            "entryCount":totals["count"]})

    recent.sort(key=lambda r:(r["updatedAt"],r["protocol"],r["reference"]),reverse=True)
    return {
        "generatedAt":generated, "periodDays":days, "simulation":True,
        "totals":{"payments":len(payments),"flows":len(flows),"transfers":len(transfers),
                  "settledTransfers":transfer_counts["ACSC"],"ledgerEntries":len(ledger),
                  "settledAmount":money_text(settled),"requestedAmount":money_text(settled+rejected+opened),
                  "rejectedAmount":money_text(rejected),"openAmount":money_text(opened),"currency":"EUR",
                  "auditEvents":audit,"isoMessages":messages,"statements":statements},
        "retailerStates":[{"state":s,"count":retailer_counts[s]} for s in RETAILER_STATES],
        "isoStates":[{"state":s,"count":transfer_counts[s]} for s in TRANSFER_STATES],
        "retailerAmounts":retailer_amounts, "accounts":account_items,
        "activity":list(per_day.values()), "recent":recent[:12]
    }
