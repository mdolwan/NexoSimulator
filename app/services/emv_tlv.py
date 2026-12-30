"""Closed educational BER-TLV / DE55 profile. Never a real EMV kernel.

Only explicitly synthetic values and non-credential tags are supported.
Lengths count binary octets; ISO lab transports the canonical hex as ASCII.
No cryptographic verification or transaction authorization takes place here.
"""
from datetime import date
import re

MAX_BYTES=256
PROFILE="DEMO_EMV_TLV_V1"
TAGS={
    "82":("Application Interchange Profile",2,"AIP : capacités fictives."),
    "95":("Terminal Verification Results",5,"TVR : indicateur de démonstration ; aucune analyse de risque."),
    "9A":("Transaction Date",3,"Date YYMMDD (année 20YY dans ce laboratoire)."),
    "9C":("Transaction Type",1,"00 : achat dans ce profil."),
    "5F2A":("Transaction Currency Code",2,"Code numérique sur quatre chiffres BCD."),
    "9F02":("Amount, Authorised",6,"Montant sur douze chiffres BCD, en unités mineures."),
    "9F03":("Amount, Other",6,"Montant autre : zéro dans ce profil."),
    "9F1A":("Terminal Country Code",2,"0250 : France, valeur pédagogique fixe."),
    "9F26":("Application Cryptogram",8,"Octets factices constants ; aucun calcul cryptographique."),
    "9F27":("Cryptogram Information Data",1,"80 : type de cryptogramme de demande (ARQC fictif)."),
    "9F36":("Application Transaction Counter",2,"Compteur synthétique illustratif, non lié à une carte réelle."),
    "9F37":("Unpredictable Number",4,"Valeur de test fixe, non aléatoire."),
}
TEMPLATES={"70":"Read Record Template","77":"Response Message Template Format 2"}
CURRENCIES={"978":"EUR","840":"USD","826":"GBP","756":"CHF","124":"CAD","392":"JPY"}
DUMMY_CRYPTOGRAM="DEADBEEFCAFEBABE"
FIXED={"82":{"1800"},"95":{"0000000000","8000000000"},"9C":{"00"},
       "9F03":{"000000000000"},"9F1A":{"0250"},"9F26":{DUMMY_CRYPTOGRAM},
       "9F27":{"80"},"9F37":{"01020304"}}
MESSAGES={
    "EMV_HEX_FORMAT":"Hexadécimal ASCII non vide, en octets complets (espaces autorisés).",
    "EMV_SIZE_LIMIT":"Profil limité à 256 octets.",
    "EMV_TAG_UNSUPPORTED":"Tag non autorisé par le profil fictif ; aucune donnée de carte réelle.",
    "EMV_TAG_FORMAT":"Encodage de tag invalide.",
    "EMV_LENGTH_FORMAT":"Longueur BER-TLV non canonique ou indéfinie.",
    "EMV_TRUNCATED":"TLV tronqué : les octets annoncés ne sont pas présents.",
    "EMV_DUPLICATE_TAG":"Tag répété dans le profil fermé.",
    "EMV_TEMPLATE_LAYOUT":"Un seul template 70 ou 77 externe, sans template imbriqué.",
    "EMV_VALUE_LENGTH":"La longueur du tag ne correspond pas au profil.",
    "EMV_VALUE_INVALID":"Valeur incompatible avec le profil de démonstration.",
    "EMV_DE55_INCOMPLETE":"DE55 requiert tous les tags du profil de démonstration en liste plate.",
    "EMV_DE55_AMOUNT_MISMATCH":"9F02 différent du montant DE4.",
    "EMV_DE55_CURRENCY_MISMATCH":"5F2A différent de la devise DE49.",
    "EMV_DE55_OPERATION":"DE55 réservé aux demandes d'achat ou d'autorisation directes.",
    "EMV_ENCODING_FORMAT":"Liste d'éléments ou template invalide.",
}

class EMVError(ValueError):
    def __init__(self,code,offset=None,tag=None):
        super().__init__(code);self.code=code;self.offset=offset
        # Never disclose an unknown tag or arbitrary value in the error.
        self.tag=tag if tag in TAGS or tag in TEMPLATES else None


def hex_bytes(value):
    if not isinstance(value,str) or len(value)>1024:
        raise EMVError("EMV_SIZE_LIMIT")
    clean=re.sub(r"[ \t\r\n]","",value)
    if not clean or len(clean)%2 or not re.fullmatch(r"[0-9A-Fa-f]+",clean,re.ASCII):
        raise EMVError("EMV_HEX_FORMAT")
    if len(clean)>2*MAX_BYTES:raise EMVError("EMV_SIZE_LIMIT")
    return bytes.fromhex(clean)


def validate_value(tag,value,offset=None):
    if len(value)!=TAGS[tag][1]:
        raise EMVError("EMV_VALUE_LENGTH",offset,tag)
    h=value.hex().upper()
    okay=True
    if tag in FIXED:okay=h in FIXED[tag]
    elif tag=="9F02":okay=h.isdigit() and int(h)>0
    elif tag=="5F2A":okay=h[:1]=="0" and h[1:] in CURRENCIES
    elif tag=="9A":
        try:
            if not h.isdigit():raise ValueError()
            date(2000+int(h[:2]),int(h[2:4]),int(h[4:]))
        except ValueError:okay=False
    elif tag=="9F36":okay=int(h,16)>0
    if not okay:raise EMVError("EMV_VALUE_INVALID",offset,tag)
    return h


def interpretation(tag,h):
    if tag=="9F02":
        return h+" unités mineures"
    if tag=="9F03":return "0 unité mineure"
    if tag=="5F2A":return CURRENCIES[h[1:]]+" ("+h[1:]+")"
    if tag=="9A":return "20"+h[:2]+"-"+h[2:4]+"-"+h[4:6]
    if tag=="9F36":return str(int(h,16))+" (compteur de test)"
    if tag=="95":return "Indicateur fictif non nul" if h!="0000000000" else "Tous les bits à zéro (démo)"
    if tag=="9F26":return "Cryptogramme factice — non vérifié"
    if tag=="9F27":return "ARQC fictif"
    return TAGS[tag][2]


def _tag(raw,pos,end):
    start=pos
    if pos>=end:raise EMVError("EMV_TRUNCATED",pos)
    first=raw[pos];pos+=1
    if first in (0x00,0xFF):raise EMVError("EMV_TAG_FORMAT",start)
    if first&0x1F==0x1F:
        count=0
        while True:
            if pos>=end:raise EMVError("EMV_TRUNCATED",pos)
            byte=raw[pos];pos+=1;count+=1
            if count==1 and byte&0x7F==0:raise EMVError("EMV_TAG_FORMAT",start)
            if count>2:raise EMVError("EMV_TAG_FORMAT",start)
            if not byte&0x80:break
    tag=raw[start:pos].hex().upper()
    if tag not in TAGS and tag not in TEMPLATES:
        raise EMVError("EMV_TAG_UNSUPPORTED",start)
    return tag,pos


def _length(raw,pos,end,tag):
    start=pos
    if pos>=end:raise EMVError("EMV_TRUNCATED",pos,tag)
    first=raw[pos];pos+=1
    if first<128:return first,pos
    count=first&0x7F
    if count not in (1,2):raise EMVError("EMV_LENGTH_FORMAT",start,tag)
    if pos+count>end:raise EMVError("EMV_TRUNCATED",pos,tag)
    encoded=raw[pos:pos+count]
    size=int.from_bytes(encoded,"big")
    if encoded[0]==0 or size<128 or (count==2 and size<=255):
        raise EMVError("EMV_LENGTH_FORMAT",start,tag)
    if size>MAX_BYTES:raise EMVError("EMV_SIZE_LIMIT",start,tag)
    return size,pos+count


def decode(value):
    raw=hex_bytes(value);leaves={}
    def read(start,end,depth):
        nodes=[];pos=start
        while pos<end:
            begin=pos;tag,pos=_tag(raw,pos,end)
            size,pos=_length(raw,pos,end,tag)
            if pos+size>end:raise EMVError("EMV_TRUNCATED",pos,tag)
            if size==0:raise EMVError("EMV_VALUE_LENGTH",begin,tag)
            node={"tag":tag,"offset":begin,"length":size,"valueOffset":pos,
                  "constructed":tag in TEMPLATES}
            if tag in TEMPLATES:
                if depth or begin!=0 or pos+size!=len(raw):
                    raise EMVError("EMV_TEMPLATE_LAYOUT",begin,tag)
                node.update(label=TEMPLATES[tag],children=read(pos,pos+size,depth+1))
            else:
                if tag in leaves:raise EMVError("EMV_DUPLICATE_TAG",begin,tag)
                h=validate_value(tag,raw[pos:pos+size],begin)
                leaves[tag]=h
                node.update(label=TAGS[tag][0],value=h,meaning=interpretation(tag,h))
            nodes.append(node);pos+=size
        return nodes
    elements=read(0,len(raw),0)
    missing=[t for t in TAGS if t not in leaves]
    flat=all(not n["constructed"] for n in elements)
    return {"profile":PROFILE,"hex":raw.hex().upper(),"byteLength":len(raw),
            "elements":elements,"tags":leaves,"flat":flat,"missingTags":missing,
            "de55Ready":flat and not missing,"cryptographicValidation":"NOT_PERFORMED",
            "simulation":True}


def length_bytes(size):
    if size<128:return bytes([size])
    count=(size.bit_length()+7)//8
    return bytes([128+count])+size.to_bytes(count,"big")


def encode(elements,template=None):
    if not isinstance(elements,list) or not elements or len(elements)>len(TAGS) or template not in (None,"70","77"):
        raise EMVError("EMV_ENCODING_FORMAT")
    parts=[];seen=set()
    for item in elements:
        if not isinstance(item,dict) or set(item)!={"tag","value"} or not isinstance(item["tag"],str):
            raise EMVError("EMV_ENCODING_FORMAT")
        tag=item["tag"].upper()
        if tag not in TAGS:raise EMVError("EMV_TAG_UNSUPPORTED")
        if tag in seen:raise EMVError("EMV_DUPLICATE_TAG",tag=tag)
        seen.add(tag);v=hex_bytes(item["value"]);validate_value(tag,v)
        parts.append(bytes.fromhex(tag)+length_bytes(len(v))+v)
    data=b"".join(parts)
    if template:data=bytes.fromhex(template)+length_bytes(len(data))+data
    return decode(data.hex())


def example(amount_minor="000000010000",currency="978",template=None,tvr="zero"):
    if (not isinstance(amount_minor,str) or not re.fullmatch(r"[0-9]{12}",amount_minor,re.ASCII)
        or int(amount_minor)==0 or currency not in CURRENCIES or tvr not in {"zero","demo_flag"}):
        raise EMVError("EMV_VALUE_INVALID")
    values={"82":"1800","95":"0000000000" if tvr=="zero" else "8000000000",
            "9A":"261230","9C":"00","5F2A":"0"+currency,"9F02":amount_minor,
            "9F03":"000000000000","9F1A":"0250","9F26":DUMMY_CRYPTOGRAM,
            "9F27":"80","9F36":"0001","9F37":"01020304"}
    # Fixed date and ATC are reproducible training fixtures, not a live card.
    result=encode([{"tag":t,"value":v} for t,v in values.items()],template)
    return result


def validate_de55(value,amount,currency):
    data=decode(value)
    if not data["de55Ready"]:raise EMVError("EMV_DE55_INCOMPLETE")
    if data["tags"]["9F02"]!=amount:raise EMVError("EMV_DE55_AMOUNT_MISMATCH",tag="9F02")
    if data["tags"]["5F2A"]!="0"+currency:raise EMVError("EMV_DE55_CURRENCY_MISMATCH",tag="5F2A")
    return data


def profile():
    return {"profile":PROFILE,"maxBytes":MAX_BYTES,"simulation":True,
            "tags":[{"tag":t,"label":x[0],"length":x[1],"meaning":x[2]} for t,x in TAGS.items()],
            "templates":[{"tag":t,"label":v} for t,v in TEMPLATES.items()],
            "currencies":[{"code":k,"label":v} for k,v in CURRENCIES.items()],
            "example":example(),"cryptographicValidation":"NOT_PERFORMED"}
