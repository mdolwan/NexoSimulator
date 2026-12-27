"""Génération de documents XML/JSON du profil ISO 20022 pédagogique."""
from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4
from app.services.converter import json_to_xml

VERSIONS={
    "pain.001":"pain.001.001.09", "pain.002":"pain.002.001.10",
    "pacs.008":"pacs.008.001.08", "pacs.002":"pacs.002.001.10",
    "camt.053":"camt.053.001.08", "camt.054":"camt.054.001.08"
}
SCHEMAS={kind:"iso_flow/"+kind.replace(".","")+".xsd" for kind in VERSIONS}

def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00","Z")

def new_id(prefix):
    return prefix+"-"+uuid4().hex[:24].upper()

def money(value):
    return {"@Ccy":"EUR", "#text":format(value,".2f")}

def account(iban):
    return {"Id":{"IBAN":iban}}

def header(msgid):
    return {"MsgId":msgid,"CreDtTm":now()}

def wire_value(obj):
    if isinstance(obj,Decimal): return format(obj,"f")
    if isinstance(obj,dict): return {k:wire_value(v) for k,v in obj.items()}
    if isinstance(obj,list): return [wire_value(v) for v in obj]
    return obj

def record(kind,msgid,body,sender,receiver):
    doc=wire_value(body)
    namespace="urn:nexosimulator:demo:iso20022:"+VERSIONS[kind]
    xml=json_to_xml(doc,"Document").replace("<Document>",'<Document xmlns="'+namespace+'">',1)
    return {"type":kind, "referenceVersion":VERSIONS[kind],"profile":"DEMO_PRIVATE",
            "messageId":msgid,"sender":sender,"receiver":receiver,"document":doc,"xml":xml}

def group_status(transfers):
    states={t.status for t in transfers}
    return next(iter(states)) if len(states)==1 else "PART"

def tx_status(t,interbank=False):
    data={"OrgnlInstrId":t.instr,"OrgnlEndToEndId":t.e2e}
    if interbank: data.update(OrgnlTxId=t.txid,OrgnlUETR=t.uetr)
    data["TxSts"]=t.status
    if t.reason: data["StsRsnInf"]={"Rsn":{"Cd":t.reason}}
    return data

def pain002(flow):
    mid=new_id("P002")
    groups={}
    for t in flow.transfers: groups.setdefault(t.block,[]).append(t)
    docs=[{"OrgnlPmtInfId":b,"PmtInfSts":group_status(ts),
           "TxInfAndSts":[tx_status(t) for t in ts]} for b,ts in groups.items()]
    return record("pain.002",mid,{"CstmrPmtStsRpt":{"GrpHdr":header(mid),
        "OrgnlGrpInfAndSts":{"OrgnlMsgId":flow.msgid,"OrgnlMsgNmId":VERSIONS["pain.001"],
                           "GrpSts":group_status(flow.transfers)},"OrgnlPmtInfAndSts":docs}},
        "Banque du donneur d'ordre","Client")

def pacs008(flow):
    mid=flow.pacs_id
    ts=flow.transfers
    items=[{"PmtId":{"InstrId":t.instr,"EndToEndId":t.e2e,"TxId":t.txid,"UETR":t.uetr},
            "IntrBkSttlmAmt":money(t.amount),"Dbtr":{"Nm":t.debtor_name},"DbtrAcct":account(t.debtor),
            "Cdtr":{"Nm":t.creditor_name},"CdtrAcct":account(t.creditor)} for t in ts]
    return record("pacs.008",mid,{"FIToFICstmrCdtTrf":{"GrpHdr":header(mid)|{
        "NbOfTxs":len(ts),"TtlIntrBkSttlmAmt":money(sum((t.amount for t in ts),Decimal(0))),
        "IntrBkSttlmDt":now()[:10]},"CdtTrfTxInf":items}},
        "Banque émettrice","Circuit interbancaire (démo)")

def pacs002(flow):
    mid=new_id("PC02")
    return record("pacs.002",mid,{"FIToFIPmtStsRpt":{"GrpHdr":header(mid),
        "OrgnlGrpInfAndSts":{"OrgnlMsgId":flow.pacs_id,"OrgnlMsgNmId":VERSIONS["pacs.008"],
                           "GrpSts":group_status(flow.transfers)},
        "TxInfAndSts":[tx_status(t,True) for t in flow.transfers]}},
        "Circuit interbancaire (démo)","Banque émettrice")

def entry_doc(e):
    return {"Amt":money(e.amount),"CdtDbtInd":e.direction,"Sts":{"Cd":"BOOK"},
            "BookgDt":{"Dt":e.date},"AcctSvcrRef":e.entry_id,
            "NtryDtls":{"TxDtls":{"Refs":{"EndToEndId":e.e2e,"TxId":e.txid,"UETR":e.uetr}}}}

def camt054(entries):
    mid=new_id("C054")
    accounts={}
    for e in entries: accounts.setdefault(e.account,[]).append(e)
    docs=[{"Id":new_id("NTF"),"CreDtTm":now(),"Acct":account(iban),
           "Ntry":[entry_doc(e) for e in es]} for iban,es in accounts.items()]
    return record("camt.054",mid,{"BkToCstmrDbtCdtNtfctn":{"GrpHdr":header(mid),"Ntfctn":docs}},
                  "Banque(s) de tenue de compte","Titulaires démo")

def camt053(iban,opening,closing,entries,session_date):
    mid=new_id("C053")
    def bal(code,amount,date):
        return {"Tp":{"CdOrPrtry":{"Cd":code}},"Amt":money(abs(amount)),
                "CdtDbtInd":"CRDT" if amount>=0 else "DBIT","Dt":{"Dt":date}}
    stmt={"Id":new_id("STM"),"CreDtTm":now(),"Acct":account(iban),
          "Bal":[bal("OPBD",opening,session_date),bal("CLBD",closing,now()[:10])],
          "Ntry":[entry_doc(e) for e in entries]}
    return record("camt.053",mid,{"BkToCstmrStmt":{"GrpHdr":header(mid),"Stmt":stmt}},
                  "Banque de tenue de compte","Titulaire démo")
