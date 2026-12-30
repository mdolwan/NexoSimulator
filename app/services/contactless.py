"""Private Type A contactless teaching lab: logical frames, not an RF stack.

Single cascade level (four-byte synthetic UIDs), bit-oriented anticollision,
CRC_A for SELECT/RATS, then logical APDUs after activation. No hardware,
RF, ISO-DEP block transport, real credentials or financial operation.
"""
from collections import OrderedDict, deque
from copy import deepcopy
from functools import reduce
from operator import xor
from threading import RLock
import time
from uuid import uuid4

from app.services import smartcard as sc

PROFILE = "DEMO_14443A_CL1_V1"
UIDS = ("08A1B2C3", "08A1B2C7")
FIELDS = {"single": UIDS[:1], "collision": UIDS, "empty": ()}
ATQA = bytes.fromhex("0400")  # wire byte order
SAK = bytes.fromhex("20")    # final level, ISO-DEP capability
ATS = bytes.fromhex("067500400080")  # TL, T0, TA, TB, TC, historical
PPSE = b"2PAY.SYS.DDF01"
MAX_SESSIONS, MAX_HISTORY, MAX_EXCHANGES, IDLE_SECONDS = 64, 50, 500, 3600
ACTIONS = ("reqa","anticollision","resolve","select_uid","rats","ppse","select_aid","gpo","read_record","generate_ac")
MESSAGES = {
    "CL_FRAME_FORMAT":"Trame logique hexadécimale ou nombre de bits incorrect.",
    "CL_SESSION_NOT_FOUND":"Champ virtuel expiré ou inconnu. Créez un nouveau champ.",
    "CL_REVISION_CONFLICT":"Champ modifié. Actualisez avant de continuer.",
    "CL_SESSION_LIMIT":"Limite de commandes atteinte. Créez un nouveau champ.",
    "CL_PREPARE_STATE":"Exécutez d'abord les étapes précédentes du parcours.",
    "CL_PREPARE_PARAMS":"Paramètres de préparation incompatibles avec la commande.",
}
RESULTS = {
    "OK":"Réponse reçue",
    "NO_CARD":"Aucune carte dans le champ (aucune réponse)",
    "COLLISION":"Collision UID : choisir une branche",
    "NO_MATCH":"Aucune carte ne correspond au préfixe",
    "CRC_ERROR":"CRC_A incorrect",
    "BCC_ERROR":"BCC incorrect",
    "STATE_ERROR":"Commande interdite dans cet état",
    "FRAME_ERROR":"Structure de trame non prise en charge",
    "NOT_ACTIVATED":"Activer la liaison avec RATS avant une APDU",
    "APDU_REFUSED":"La carte virtuelle a refusé la commande",
}


class ContactlessError(ValueError):
    def __init__(self,code,status=400):
        super().__init__(code);self.code=code;self.status=status


def crc_a(data):
    """CRC-16/ISO-IEC-14443-3-A: 0x6363, reflected, little-endian wire bytes."""
    crc=0x6363
    for byte in data:
        crc^=byte
        for _ in range(8):
            crc=(crc>>1)^0x8408 if crc&1 else crc>>1
    return crc.to_bytes(2,"little")


def bcc(uid):
    return reduce(xor,uid,0)


def with_crc(data):
    return data+crc_a(data)


def bits(raw,count=None):
    """Bits in wire order, low bit of each byte first; parity omitted."""
    result=[(b>>i)&1 for b in raw for i in range(8)]
    return result if count is None else result[:count]


def pack(values):
    out=bytearray((len(values)+7)//8)
    for i,b in enumerate(values):
        out[i//8]|=b<<(i%8)
    return bytes(out)


def frame(raw,nbits=None):
    return {"hex":raw.hex().upper(),"bitLength":len(raw)*8 if nbits is None else nbits}


def parse_frame(value,nbits):
    try:raw=sc.raw_hex(value,9)
    except sc.CardError:raise ContactlessError("CL_FRAME_FORMAT") from None
    if type(nbits) is not int or not 1<=nbits<=72 or len(raw)!=(nbits+7)//8:
        raise ContactlessError("CL_FRAME_FORMAT")
    if nbits%8 and raw[-1]>>(nbits%8):
        raise ContactlessError("CL_FRAME_FORMAT")
    return raw


def uid_block(uid):
    raw=bytes.fromhex(uid)
    return raw+bytes([bcc(raw)])


def first_collision(blocks):
    for i,column in enumerate(zip(*blocks)):
        if len(set(column))>1:return i
    return None


def anticollision_frame(prefix):
    n=len(prefix)
    return frame(bytes([0x93,((2+n//8)<<4)|(n%8)])+pack(prefix),16+n)


def ppse_response():
    app=sc.tlv("4F",sc.AID)+sc.tlv("50",b"NEXO DEMO")+sc.tlv("87","01")
    return sc.tlv("6F",sc.tlv("84",PPSE)+sc.tlv("A5",sc.tlv("BF0C",sc.tlv("61",app))))


def ppse_command():
    return sc.command(0,0xA4,4,0,PPSE)


def ats_description():
    return {"tl":6,"t0":"75","fsci":5,"fscBytes":64,"ta":"00","tb":"40",
            "fwi":4,"sfgi":0,"tc":"00","cidSupported":False,"nadSupported":False,
            "historicalHex":"80","crcA":crc_a(ATS).hex().upper()}


class VirtualField:
    def __init__(self,mode):
        if mode not in FIELDS:raise ContactlessError("CL_PREPARE_PARAMS")
        self.mode=mode;self.uids=FIELDS[mode];self.session_id=str(uuid4());self.revision=0
        self.cards={u:sc.VirtualCard() for u in self.uids};self.history=deque(maxlen=MAX_HISTORY)
        self.last_used=time.monotonic();self.restart()

    def restart(self):
        # Renew application contexts, retaining each fictional card's ATC.
        for u,old in self.cards.items():
            card=sc.VirtualCard();card.atc=old.atc;self.cards[u]=card
        self.state="FIELD_READY";self.selected=None;self.resolved=None;self.collision_bit=None
        self.atqa=None;self.sak=None;self.ats=None;self.ppse=False

    def snapshot(self):
        card=self.cards.get(self.selected)
        return {"profile":PROFILE,"sessionId":self.session_id,"mode":self.mode,"revision":self.revision,
                "state":self.state,"uids":list(self.uids),"resolvedUid":self.resolved,"selectedUid":self.selected,
                "collisionBit":self.collision_bit,"atqa":self.atqa,"sak":self.sak,"ats":deepcopy(self.ats),
                "ppseSelected":self.ppse,"atc":card.atc if card else None,
                "cards":[{"uid":u,"atc":c.atc} for u,c in self.cards.items()],
                "emv":deepcopy(card.export) if card else None,"history":deepcopy(list(self.history)),
                "simulation":True,"persistence":"VOLATILE","transport":"LOGICAL_ONLY"}

    def check(self,rev):
        if rev!=self.revision:raise ContactlessError("CL_REVISION_CONFLICT",409)
        if self.revision>=MAX_EXCHANGES:raise ContactlessError("CL_SESSION_LIMIT",409)

    def finish(self,name,layer,result,request=None,response=None,detail=None,sw=None):
        self.revision+=1
        entry={"revision":self.revision,"name":name,"layer":layer,"result":result,
               "request":request,"response":response,"detail":detail,"sw":sw,"state":self.state}
        self.history.appendleft(deepcopy(entry))
        return {"exchange":entry,"state":self.snapshot(),"simulation":True}

    def reset(self,rev):
        self.check(rev);self.restart();self.finish("RESET FIELD","RF","OK")
        return self.snapshot()

    def prepare(self,action,target=None,amount_minor=None,currency=None,tvr=None):
        if action!="resolve" and target is not None:raise ContactlessError("CL_PREPARE_PARAMS")
        if action!="gpo" and (amount_minor is not None or currency is not None):raise ContactlessError("CL_PREPARE_PARAMS")
        if action!="generate_ac" and tvr is not None:raise ContactlessError("CL_PREPARE_PARAMS")
        def rf(raw,n=None):return {"layer":"RF","frame":frame(raw,n)}
        if action=="reqa" and self.state=="FIELD_READY":return rf(b"\x26",7)
        if action=="anticollision" and self.state in ("READY","COLLISION","UID_RESOLVED"):
            return {"layer":"RF","frame":anticollision_frame([])}
        if action=="resolve" and self.state=="COLLISION":
            if target not in self.uids or self.collision_bit is None:raise ContactlessError("CL_PREPARE_PARAMS")
            prefix=bits(bytes.fromhex(target),self.collision_bit)
            return {"layer":"RF","frame":anticollision_frame(prefix)}
        if action=="select_uid" and self.state=="UID_RESOLVED":
            return rf(with_crc(b"\x93\x70"+uid_block(self.resolved)))
        if action=="rats" and self.state=="SELECTED":
            return rf(with_crc(b"\xE0\x50"))
        if self.selected and self.ats:
            if action=="ppse":return {"layer":"APDU","apdu":ppse_command()}
            if self.ppse and action in ("select_aid","gpo","read_record","generate_ac"):
                return {"layer":"APDU","apdu":self.cards[self.selected].prepare(
                    "select" if action=="select_aid" else action,amount_minor,currency,tvr)}
        raise ContactlessError("CL_PREPARE_STATE",409)

    def rf_exchange(self,rev,value,nbits):
        self.check(rev);raw=parse_frame(value,nbits)
        # Rejected frames are not echoed or retained. The known successful
        # logical frames and synthetic response bits may be inspected.
        def done(name,result="OK",out=None,detail=None):
            return self.finish(name,"RF",result,frame(raw,nbits) if result in ("OK","NO_CARD","COLLISION") else None,out,detail)
        if raw==b"\x26" and nbits==7:
            if self.state!="FIELD_READY":return done("REQA","STATE_ERROR")
            if not self.uids:return done("REQA","NO_CARD")
            self.state="READY";self.atqa=ATQA.hex().upper()
            return done("REQA",out=frame(ATQA),detail={"atqa":self.atqa,"uidBytes":4})
        if raw[:2]==b"\x93\x70" and nbits==72:
            if self.state!="UID_RESOLVED":return done("SELECT CL1","STATE_ERROR")
            if crc_a(raw[:-2])!=raw[-2:]:return done("SELECT CL1","CRC_ERROR")
            block=raw[2:7]
            if bcc(block[:4])!=block[4]:return done("SELECT CL1","BCC_ERROR")
            if block[:4].hex().upper()!=self.resolved:return done("SELECT CL1","NO_MATCH")
            self.selected=self.resolved;self.sak=SAK.hex().upper();self.state="SELECTED"
            return done("SELECT CL1",out=frame(with_crc(SAK)),detail={"uid":self.selected,"sak":self.sak,"isoDep":True,"crcA":"PASS"})
        if len(raw)>=2 and raw[0]==0x93:
            if self.state not in ("READY","COLLISION","UID_RESOLVED"):
                return done("ANTICOLLISION CL1","STATE_ERROR")
            nvb=raw[1];whole=(nvb>>4)-2;partial=nvb&15
            known=8*whole+partial
            if whole<0 or partial>7 or not 0<=known<=32 or nbits!=16+known:
                return done("ANTICOLLISION CL1","FRAME_ERROR")
            prefix=bits(raw[2:],known)
            found=[(u,bits(uid_block(u))) for u in self.uids if bits(bytes.fromhex(u),known)==prefix]
            if not found:return done("ANTICOLLISION CL1","NO_MATCH",detail={"knownBits":known})
            collision=first_collision([b for _,b in found])
            if collision is not None:
                self.state="COLLISION";self.resolved=None;self.collision_bit=collision+1
                common=found[0][1][known:collision]
                return done("ANTICOLLISION CL1","COLLISION",frame(pack(common),len(common)),
                            {"knownBits":known,"firstCollisionBit":collision+1,"matchedCards":len(found)})
            uid,block=found[0];self.state="UID_RESOLVED";self.resolved=uid;self.collision_bit=None
            remainder=block[known:]
            return done("ANTICOLLISION CL1",out=frame(pack(remainder),len(remainder)),
                        detail={"knownBits":known,"uid":uid,"bcc":f"{uid_block(uid)[-1]:02X}","uidBlock":uid_block(uid).hex().upper()})
        if len(raw)==4 and raw[0]==0xE0 and nbits==32:
            if self.state!="SELECTED":return done("RATS","STATE_ERROR")
            if crc_a(raw[:-2])!=raw[-2:]:return done("RATS","CRC_ERROR")
            # Only FSDI 5 / CID 0 in this constrained demonstration.
            if raw[1]!=0x50:return done("RATS","FRAME_ERROR")
            self.ats=ats_description();self.state="ACTIVATED"
            return done("RATS",out=frame(with_crc(ATS)),detail=deepcopy(self.ats))
        return done("TRAME NON PRISE EN CHARGE","FRAME_ERROR")

    def apdu_exchange(self,rev,value):
        self.check(rev)
        # Validate hex even when link is inactive; never store user data on failure.
        sc.raw_hex(value,261)
        if self.ats is None:
            return self.finish("APDU","APDU","NOT_ACTIVATED")
        card=self.cards[self.selected]
        try:a=sc.parse_apdu(value)
        except sc.CardError:
            a=None
        def status(name,sw,data=b"",req=None):
            res={"hex":data.hex().upper()+sw,"data":data.hex().upper(),"sw":sw,
                 "sw1":sw[:2],"sw2":sw[2:],"label":sc.SW.get(sw,"Longueur Le attendue")}
            return self.finish(name,"APDU","OK" if sw=="9000" else "APDU_REFUSED",req,res,sw=sw)
        if a and a.cla==0 and a.ins==0xA4 and a.data==PPSE:
            name="SELECT PPSE"
            if (a.p1,a.p2)!=(4,0):return status(name,"6A86")
            data=ppse_response();sw=sc.expected_le(data,a)
            if sw!="9000":return status(name,sw)
            renewed=sc.VirtualCard();renewed.atc=card.atc;self.cards[self.selected]=renewed
            self.ppse=True;self.state="PPSE_SELECTED"
            return status(name,"9000",data,a.summary(True))
        if not self.ppse:
            return status("APDU","6985" if a else "6700")
        r=card.exchange(card.revision,value)["exchange"]
        if r["sw"]=="9000":self.state={"POWERED":"PPSE_SELECTED","SELECTED":"AID_SELECTED"}.get(card.state,card.state)
        return self.finish("SELECT AID" if r["name"]=="SELECT" else r["name"],"APDU",
                           "OK" if r["sw"]=="9000" else "APDU_REFUSED",
                           r["command"],r["response"],sw=r["sw"])


class ContactlessLab:
    def __init__(self):
        self._lock=RLock();self._fields=OrderedDict()
    def _prune(self):
        now=time.monotonic()
        for sid in list(self._fields):
            if now-self._fields[sid].last_used>=IDLE_SECONDS:del self._fields[sid]
    def _get(self,sid):
        self._prune()
        obj=self._fields.get(sid)
        if obj is None:raise ContactlessError("CL_SESSION_NOT_FOUND",404)
        obj.last_used=time.monotonic();self._fields.move_to_end(sid)
        return obj
    def create(self,mode):
        with self._lock:
            self._prune()
            if len(self._fields)>=MAX_SESSIONS:self._fields.popitem(last=False)
            obj=VirtualField(mode);self._fields[obj.session_id]=obj
            return obj.snapshot()
    def snapshot(self,sid):
        with self._lock:return self._get(sid).snapshot()
    def prepare(self,sid,rev,action,target=None,amount_minor=None,currency=None,tvr=None):
        with self._lock:
            obj=self._get(sid);obj.check(rev)
            return {"sessionId":sid,"revision":rev,**obj.prepare(action,target,amount_minor,currency,tvr),"simulation":True}
    def rf_exchange(self,sid,rev,value,nbits):
        with self._lock:return self._get(sid).rf_exchange(rev,value,nbits)
    def apdu_exchange(self,sid,rev,value):
        with self._lock:return self._get(sid).apdu_exchange(rev,value)
    def reset(self,sid,rev):
        with self._lock:return self._get(sid).reset(rev)


def profile():
    return {"profile":PROFILE,"technology":"ISO 14443 Type A (logical demo)","frequencyMHz":13.56,
            "uidBytes":4,"cascadeLevel":1,"aid":sc.AID,"ppse":PPSE.decode(),"atqa":ATQA.hex().upper(),
            "sak":SAK.hex().upper(),"ats":ats_description(),"modes":[{"id":m,"uids":list(u)} for m,u in FIELDS.items()],
            "results":RESULTS,"actions":list(ACTIONS),"limits":{"sessions":MAX_SESSIONS,"idleSeconds":IDLE_SECONDS,
            "history":MAX_HISTORY,"commands":MAX_EXCHANGES},"transport":"LOGICAL_ONLY","simulation":True}
