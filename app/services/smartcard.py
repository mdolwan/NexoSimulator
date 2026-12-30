"""Bounded virtual ISO 7816 / EMV-style teaching card.

Private AID, fixed synthetic cryptogram and no real card reader, PIN, keys,
authentication or financial mutation. ATR and short APDU are logical hex
representations. The per-session virtual state is in memory only.
"""
from collections import OrderedDict, deque
from dataclasses import dataclass
from threading import RLock
from uuid import uuid4
import re
import time
from copy import deepcopy

from app.services import emv_tlv as emv

PROFILE="DEMO_7816_CONTACT_V1"
AID="F04E45584F01"
ATR="3B840144454D4F86"
PDOL="9F02065F2A02"
CDOL1="9F02065F2A029A039C0195059F3704"
RECORD_SFI=1
RECORD_NUMBER=1
MAX_SESSIONS=64
IDLE_SECONDS=3600
MAX_HISTORY=50
MAX_EXCHANGES=500
STATE_IDLE="POWERED"
STATE_SELECTED="SELECTED"
STATE_GPO="GPO_DONE"
STATE_READ="RECORD_READ"
STATE_AC="AC_GENERATED"
SW={
    "9000":"Succès",
    "6700":"Longueur ou cas APDU incorrect",
    "6985":"Conditions d'utilisation non satisfaites",
    "6A80":"Données de commande incorrectes",
    "6A82":"Application introuvable",
    "6A83":"Enregistrement introuvable",
    "6A86":"P1/P2 incorrects",
    "6D00":"Instruction non prise en charge",
    "6E00":"Classe non prise en charge",
}
MESSAGES={
    "CARD_HEX_FORMAT":"Hexadécimal ASCII non vide, en octets complets.",
    "CARD_ATR_FORMAT":"ATR incohérent : TS, longueur ou interface invalide.",
    "CARD_ATR_CHECKSUM":"Le contrôle XOR du TCK est incorrect.",
    "CARD_APDU_LENGTH":"Longueur APDU courte invalide.",
    "CARD_APDU_EXTENDED":"Les APDU étendues ne sont pas prises en charge.",
    "CARD_SESSION_NOT_FOUND":"Session virtuelle expirée ou inconnue. Créez une nouvelle carte.",
    "CARD_REVISION_CONFLICT":"Session modifiée. Actualisez son état avant de continuer.",
    "CARD_SESSION_LIMIT":"Limite de commandes atteinte. Créez une nouvelle carte virtuelle.",
    "CARD_PREPARE_STATE":"Préparez d'abord les étapes précédentes du parcours.",
    "CARD_PREPARE_PARAMS":"Paramètres de préparation incompatibles avec la commande.",
    "CARD_DEMO_VALUES":"Les données de la commande doivent correspondre au profil fictif.",
}

class CardError(ValueError):
    def __init__(self,code,status=400):
        super().__init__(code);self.code=code;self.status=status


def raw_hex(value,maximum):
    if not isinstance(value,str) or len(value)>maximum*4+32:
        raise CardError("CARD_HEX_FORMAT")
    clean=re.sub(r"[ \t\r\n]","",value)
    if not clean or len(clean)%2 or len(clean)>2*maximum or not re.fullmatch(r"[0-9A-Fa-f]+",clean,re.ASCII):
        raise CardError("CARD_HEX_FORMAT")
    return bytes.fromhex(clean)


def decode_atr(value):
    raw=raw_hex(value,33)
    if len(raw)<2 or raw[0] not in (0x3B,0x3F):
        raise CardError("CARD_ATR_FORMAT")
    pos=2;flags=raw[1]>>4;k=raw[1]&15;groups=[];protocols=[];index=1
    while flags:
        fields={}
        for mask,label in ((1,"TA"),(2,"TB"),(4,"TC"),(8,"TD")):
            if flags&mask:
                if pos>=len(raw):raise CardError("CARD_ATR_FORMAT")
                fields[label+str(index)]=f"{raw[pos]:02X}";pos+=1
        td=fields.get("TD"+str(index))
        groups.append({"group":index,"fields":fields})
        if td is None:break
        byte=int(td,16);protocols.append(byte&15);flags=byte>>4;index+=1
    if not protocols:protocols=[0]
    tck_required=any(t!=0 for t in protocols)
    if len(raw)!=pos+k+int(tck_required):raise CardError("CARD_ATR_FORMAT")
    historical=raw[pos:pos+k];tck=None
    if tck_required:
        tck=raw[-1];xor=0
        for b in raw[1:]:xor^=b
        if xor:raise CardError("CARD_ATR_CHECKSUM")
    return {"hex":raw.hex().upper(),"byteLength":len(raw),"ts":f"{raw[0]:02X}",
            "convention":"directe" if raw[0]==0x3B else "inverse (octets logiques)",
            "t0":f"{raw[1]:02X}","historicalLength":k,"historicalHex":historical.hex().upper(),
            "historicalAscii":"".join(chr(b) if 32<=b<=126 else "." for b in historical),
            "interfaces":groups,"protocols":list(dict.fromkeys(protocols)),
            "tck":f"{tck:02X}" if tck is not None else None,
            "tckStatus":"PASS" if tck_required else "NOT_REQUIRED","simulation":True}


@dataclass(frozen=True)
class APDU:
    raw:bytes
    cla:int
    ins:int
    p1:int
    p2:int
    case:str
    data:bytes
    le:int|None

    def summary(self,show_data=False):
        lc=len(self.data) if self.data else None
        return {"cla":f"{self.cla:02X}","ins":f"{self.ins:02X}","p1":f"{self.p1:02X}",
                "p2":f"{self.p2:02X}","case":self.case,"lc":lc,"le":self.le,
                "data":self.data.hex().upper() if show_data else None,
                "dataLength":len(self.data),"byteLength":len(self.raw),
                "hex":self.raw.hex().upper() if show_data else None}


def parse_apdu(value):
    raw=raw_hex(value,261)
    if len(raw)<4:raise CardError("CARD_APDU_LENGTH")
    cla,ins,p1,p2=raw[:4];body=raw[4:]
    if not body:return APDU(raw,cla,ins,p1,p2,"1",b"",None)
    if len(body)==1:return APDU(raw,cla,ins,p1,p2,"2S",b"",body[0] or 256)
    lc=body[0]
    if lc==0:raise CardError("CARD_APDU_EXTENDED")
    if len(body)==lc+1:return APDU(raw,cla,ins,p1,p2,"3S",body[1:],None)
    if len(body)==lc+2:return APDU(raw,cla,ins,p1,p2,"4S",body[1:-1],body[-1] or 256)
    raise CardError("CARD_APDU_LENGTH")


def tlv(tag,data):
    if not isinstance(data,bytes):data=bytes.fromhex(data)
    if not 0<len(data)<128:raise ValueError("fixture length")
    return bytes.fromhex(tag)+bytes([len(data)])+data


def select_response():
    fci=tlv("84",AID)+tlv("A5",tlv("50",b"NEXO DEMO")+tlv("9F38",PDOL))
    return tlv("6F",fci)


def gpo_response():
    # AIP (82), then AFL (94): SFI 1, record 1..1, no offline data auth record.
    return tlv("80","180008010100")


def read_response():
    return tlv("70",tlv("8C",CDOL1)+tlv("5F25","260101")+tlv("5F24","491231"))


def ac_response(atc):
    return tlv("77",tlv("9F27","80")+tlv("9F36",atc.to_bytes(2,"big"))+tlv("9F26",emv.DUMMY_CRYPTOGRAM))


def command(cla,ins,p1,p2,data=b"",le=True):
    head=bytes([cla,ins,p1,p2])
    if data:head+=bytes([len(data)])+data
    return (head+(b"\x00" if le else b"")).hex().upper()


def gpo_command(amount_minor,currency):
    # Reuse the closed, well-tested EMV value rules.
    try:emv.example(amount_minor,currency)
    except emv.EMVError:raise CardError("CARD_DEMO_VALUES") from None
    data=bytes.fromhex("8308"+amount_minor+"0"+currency)
    return command(0x80,0xA8,0,0,data)


def ac_command(amount_minor,currency,tvr="zero"):
    try:sample=emv.example(amount_minor,currency,tvr=tvr)
    except emv.EMVError:raise CardError("CARD_DEMO_VALUES") from None
    v=sample["tags"]
    data=bytes.fromhex("".join(v[t] for t in ("9F02","5F2A","9A","9C","95","9F37")))
    return command(0x80,0xAE,0x80,0,data)


def name_for(apdu):
    return {(0,0xA4):"SELECT",(0x80,0xA8):"GET PROCESSING OPTIONS",
            (0,0xB2):"READ RECORD",(0x80,0xAE):"GENERATE AC"}.get((apdu.cla,apdu.ins),"Commande non prise en charge")


def expected_le(data,apdu):
    if apdu.le is None:return "6700"
    if apdu.le<len(data):return "6C"+f"{len(data):02X}"
    return "9000"


class VirtualCard:
    def __init__(self):
        self.session_id=str(uuid4());self.revision=0;self.atc=0;self.state=STATE_IDLE
        self.amount_minor=None;self.currency=None;self.export=None
        self.history=deque(maxlen=MAX_HISTORY);self.last_used=time.monotonic()

    def snapshot(self):
        return {"profile":PROFILE,"sessionId":self.session_id,"revision":self.revision,
                "state":self.state,"atc":self.atc,"aid":AID,"atr":decode_atr(ATR),
                "amountMinor":self.amount_minor,"currency":self.currency,
                "emv":deepcopy(self.export),"history":deepcopy(list(self.history)),
                "persistence":"VOLATILE","simulation":True}

    def check_revision(self,revision):
        if revision!=self.revision:raise CardError("CARD_REVISION_CONFLICT",409)
        if self.revision>=MAX_EXCHANGES:raise CardError("CARD_SESSION_LIMIT",409)

    def reset(self,revision):
        self.check_revision(revision)
        self.revision+=1;self.state=STATE_IDLE;self.amount_minor=self.currency=self.export=None
        self.history.appendleft({"revision":self.revision,"name":"RESET","sw":None,"state":self.state})
        return self.snapshot()

    def prepare(self,action,amount_minor=None,currency=None,tvr=None):
        if action!="gpo" and (amount_minor is not None or currency is not None):
            raise CardError("CARD_PREPARE_PARAMS")
        if action!="generate_ac" and tvr is not None:raise CardError("CARD_PREPARE_PARAMS")
        if action=="select":return command(0,0xA4,4,0,bytes.fromhex(AID))
        if action=="gpo":
            if self.state!=STATE_SELECTED:raise CardError("CARD_PREPARE_STATE",409)
            return gpo_command(amount_minor or "000000010000",currency or "978")
        if action=="read_record":
            if self.state not in (STATE_GPO,STATE_READ):raise CardError("CARD_PREPARE_STATE",409)
            return command(0,0xB2,RECORD_NUMBER,0x0C)
        if action=="generate_ac":
            if self.state!=STATE_READ:raise CardError("CARD_PREPARE_STATE",409)
            return ac_command(self.amount_minor,self.currency,tvr or "zero")
        raise CardError("CARD_PREPARE_PARAMS")

    def exchange(self,revision,value):
        self.check_revision(revision)
        # Malformed hex is a transport error, while malformed short APDU
        # framing is represented by status 6700. No rejected bytes are stored.
        try:
            a=parse_apdu(value)
        except CardError as exc:
            if exc.code=="CARD_HEX_FORMAT":raise
            return self.finish(None,"APDU invalide",b"","6700",exc.code)
        name=name_for(a);sw="9000";out=b"";next_state=self.state
        amount=self.amount_minor;currency=self.currency;export=self.export;atc=self.atc
        if a.cla not in (0,0x80):sw="6E00"
        elif name=="Commande non prise en charge":sw="6D00"
        elif name=="SELECT":
            if (a.p1,a.p2)!=(4,0):sw="6A86"
            elif not a.data or a.le is None:sw="6700"
            elif a.data.hex().upper()!=AID:sw="6A82"
            else:
                out=select_response();sw=expected_le(out,a)
                next_state=STATE_SELECTED;amount=currency=export=None
        elif name=="GET PROCESSING OPTIONS":
            if (a.p1,a.p2)!=(0,0):sw="6A86"
            elif self.state!=STATE_SELECTED:sw="6985"
            elif a.le is None or len(a.data)!=10:sw="6700"
            elif a.data[:2]!=b"\x83\x08":sw="6A80"
            else:
                amount=a.data[2:8].hex().upper();curr=a.data[8:].hex().upper()
                try:
                    if curr[:1]!="0":raise emv.EMVError("EMV_VALUE_INVALID")
                    currency=curr[1:];emv.example(amount,currency)
                except emv.EMVError:sw="6A80"
                if sw=="9000":
                    out=gpo_response();sw=expected_le(out,a);next_state=STATE_GPO;export=None
        elif name=="READ RECORD":
            if a.data or a.le is None:sw="6700"
            elif a.p2&7!=4:sw="6A86"
            elif self.state not in (STATE_GPO,STATE_READ):sw="6985"
            elif a.p1!=RECORD_NUMBER or a.p2!=0x0C:sw="6A83"
            else:out=read_response();sw=expected_le(out,a);next_state=STATE_READ
        else: # first GENERATE AC, private ARQC-only profile
            if (a.p1,a.p2)!=(0x80,0):sw="6A86"
            elif self.state!=STATE_READ or self.atc>=65535:sw="6985"
            elif a.le is None or len(a.data)!=21:sw="6700"
            else:
                h=a.data.hex().upper()
                amount_ac,currency_ac=h[:12],h[12:16]
                if amount_ac!=amount or currency_ac!="0"+currency:sw="6A80"
                else:
                    try:
                        # Reconstitute the closed twelve-tag set from terminal
                        # data + fictional card outputs; no actual cryptography.
                        tags=emv.example(amount,currency)["tags"]
                        tags.update({"9A":h[16:22],"9C":h[22:24],"95":h[24:34],
                                     "9F37":h[34:42],"9F36":f"{atc+1:04X}"})
                        export=emv.encode([{"tag":t,"value":v} for t,v in tags.items()])
                    except emv.EMVError:sw="6A80"
                    if sw=="9000":
                        atc+=1;out=ac_response(atc);sw=expected_le(out,a);next_state=STATE_AC
        if sw=="9000":
            self.state=next_state;self.amount_minor=amount;self.currency=currency;self.export=export;self.atc=atc
        else:out=b""
        return self.finish(a,name,out,sw)

    def finish(self,a,name,out,sw,reason=None):
        self.revision+=1
        info=a.summary(show_data=sw=="9000") if a else None
        label="Longueur Le attendue : "+str(int(sw[2:],16) or 256) if sw.startswith("6C") else SW[sw]
        response={"data":out.hex().upper(),"sw1":sw[:2],"sw2":sw[2:],"sw":sw,
                  "hex":out.hex().upper()+sw,"label":label}
        entry={"revision":self.revision,"name":name,"command":info,"response":response,"sw":sw,
               "state":self.state,"reason":reason}
        self.history.appendleft(deepcopy(entry))
        return {"exchange":entry,"state":self.snapshot(),"simulation":True}


class SmartcardLab:
    """Bounded isolated virtual sessions, protected by a single short lock."""
    def __init__(self):
        self._lock=RLock();self._cards=OrderedDict()

    def _prune(self):
        now=time.monotonic()
        for key in list(self._cards):
            if now-self._cards[key].last_used>=IDLE_SECONDS:del self._cards[key]

    def _get(self,sid):
        self._prune()
        card=self._cards.get(sid)
        if card is None:raise CardError("CARD_SESSION_NOT_FOUND",404)
        card.last_used=time.monotonic();self._cards.move_to_end(sid)
        return card

    def create(self):
        with self._lock:
            self._prune()
            if len(self._cards)>=MAX_SESSIONS:self._cards.popitem(last=False)
            card=VirtualCard();self._cards[card.session_id]=card
            return card.snapshot()

    def snapshot(self,sid):
        with self._lock:return self._get(sid).snapshot()

    def prepare(self,sid,revision,action,amount_minor=None,currency=None,tvr=None):
        with self._lock:
            c=self._get(sid);c.check_revision(revision)
            apdu=c.prepare(action,amount_minor,currency,tvr)
            return {"sessionId":sid,"revision":revision,"apdu":apdu,"command":parse_apdu(apdu).summary(True),"simulation":True}

    def exchange(self,sid,revision,value):
        with self._lock:return self._get(sid).exchange(revision,value)

    def reset(self,sid,revision):
        with self._lock:return self._get(sid).reset(revision)


def profile():
    return {"profile":PROFILE,"aid":AID,"atr":ATR,"pdol":PDOL,"cdol1":CDOL1,
            "commands":[{"id":"select","label":"SELECT APPLICATION"},
                        {"id":"gpo","label":"GET PROCESSING OPTIONS"},
                        {"id":"read_record","label":"READ RECORD"},
                        {"id":"generate_ac","label":"GENERATE AC (ARQC fictif)"}],
            "statusWords":[{"sw":s,"label":v} for s,v in SW.items()]+[{"sw":"6Cxx","label":"Longueur Le attendue"}],
            "limits":{"sessions":MAX_SESSIONS,"idleSeconds":IDLE_SECONDS,"commands":MAX_EXCHANGES,"history":MAX_HISTORY},
            "persistence":"VOLATILE","simulation":True}
