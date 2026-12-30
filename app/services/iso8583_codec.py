"""Private educational profile, NOT an official ISO 8583 interchange packager.

Wire representation: four ASCII MTI digits, uppercase hexadecimal bitmap(s),
then ASCII data elements in numeric order. LL/LLL prefixes are ASCII digits.
No network header, general BCD packing, real PAN, track data, PIN or MAC.
Optional DE55 carries only closed synthetic BER-TLV in ASCII hexadecimal.
"""
from dataclasses import dataclass
from datetime import datetime
from app.services import emv_tlv
import re

PROFILE = 'DEMO_ASCII_1987_LIKE_V1'
DEMO_PAN = '9999990000000001'  # deliberately non-Luhn-valid, never a real credential
# Explicit allowlist of synthetic, non-Luhn-valid card numbers; no other PAN accepted.
DEMO_PANS = tuple('999999000000000'+str(i) for i in range(1,6))
MAX_WIRE = 2048

class CodecError(ValueError):
    def __init__(self, code, stage='structure', field=None):
        super().__init__(code)
        self.code, self.stage, self.field = code, stage, field

@dataclass(frozen=True)
class Field:
    label: str
    size: int
    prefix: int = 0
    pattern: str = r'[0-9]+'

FIELDS = {
    2: Field('PAN fictif', 19, 2),
    3: Field('Processing code', 6),
    4: Field('Montant en unités mineures', 12),
    7: Field('Date/heure de transmission (MMDDhhmmss)', 10),
    11: Field('STAN', 6),
    32: Field('Identifiant acquéreur fictif', 11, 2),
    37: Field('RRN fictif', 12, pattern=r'[A-Z0-9]+'),
    38: Field('Code d’autorisation fictif', 6, pattern=r'[A-Z0-9]+'),
    39: Field('Code réponse', 2, pattern=r'[A-Z0-9]+'),
    41: Field('Identifiant terminal fictif', 8, pattern=r'[A-Z0-9]+'),
    42: Field('Identifiant commerçant fictif', 15, pattern=r'[A-Z0-9]+'),
    48: Field('Donnée privée de démonstration', 40, 3, r'[A-Z0-9-]+'),
    49: Field('Code devise numérique', 3),
    55: Field('Données EMV fictives (hex ASCII)', 512, 3, r'[0-9A-F]+'),
    70: Field('Code de gestion réseau', 3),
    90: Field('Données de l’opération d’origine', 42),
}
MTIS = {
    '0100':'Demande d’autorisation', '0110':'Réponse d’autorisation',
    '0200':'Demande financière', '0210':'Réponse financière',
    '0400':'Demande d’annulation technique', '0410':'Réponse à l’annulation',
    '0420':'Avis d’annulation', '0430':'Réponse à l’avis d’annulation',
    '0800':'Gestion réseau', '0810':'Réponse de gestion réseau',
}
RESPONSE_CODES = {'00':'Accepté', '05':'Refus général', '12':'Transaction invalide',
                  '13':'Montant invalide', '14':'Carte invalide', '51':'Fonds insuffisants',
                  '54':'Carte expirée', '91':'Émetteur indisponible', '96':'Erreur système'}
CURRENCIES = {'978':'EUR', '840':'USD', '826':'GBP', '756':'CHF', '124':'CAD', '392':'JPY'}
BASE = {3,4,7,11,37,41,49}
OPTIONAL = {32,42,48}
RULES = {
    '0100': (BASE | {2}, OPTIONAL | {55}),
    '0110': (BASE | {39}, OPTIONAL | {2,38}),
    '0200': (BASE | {2}, OPTIONAL | {55,90}),
    '0210': (BASE | {39}, OPTIONAL | {2,38,90}),
    '0400': (BASE | {90}, OPTIONAL | {2}),
    '0410': (BASE | {39,90}, OPTIONAL | {2}),
    '0420': (BASE | {90}, OPTIONAL | {2}),
    '0430': (BASE | {39,90}, OPTIONAL | {2}),
    '0800': ({7,11,70}, set()),
    '0810': ({7,11,39,70}, set()),
}

MESSAGES = {
 'ISO8583_INVALID_MTI':'MTI non pris en charge par le profil démo.',
 'ISO8583_INVALID_FIELDS':'Le message doit contenir un objet de champs.',
 'ISO8583_UNKNOWN_FIELD':'Élément de données non pris en charge.',
 'ISO8583_FIELD_FORMAT':'Format ou longueur de champ invalide.',
 'ISO8583_WIRE_FORMAT':'Message ASCII ou bitmap hexadécimal invalide.',
 'ISO8583_TRUNCATED':'Message tronqué.',
 'ISO8583_TRAILING_DATA':'Données supplémentaires après le dernier champ.',
 'ISO8583_BITMAP_NONCANONICAL':'Bitmap secondaire vide ou représentation non canonique.',
 'ISO8583_REQUIRED_FIELD':'Champ obligatoire manquant pour ce MTI.',
 'ISO8583_FIELD_NOT_ALLOWED':'Champ interdit pour ce MTI.',
 'ISO8583_DEMO_VALUE_ONLY':'Seules les valeurs fictives du profil sont acceptées.',
 'ISO8583_INVALID_AMOUNT':'Le montant doit être strictement positif.',
 'ISO8583_INVALID_TIMESTAMP':'Date/heure MMDDhhmmss invalide.',
 'ISO8583_INVALID_CURRENCY':'Devise hors profil démo.',
 'ISO8583_INVALID_PROCESSING_CODE':'Code traitement hors profil démo.',
 'ISO8583_INVALID_RESPONSE_CODE':'Code réponse hors profil démo.',
 'ISO8583_INVALID_AUTH_CODE':'Code autorisation requis si accepté, interdit si refusé.',
 'ISO8583_INVALID_NETWORK_CODE':'Code de gestion réseau hors profil démo.',
 'ISO8583_INVALID_ORIGINAL_DATA':'Référence originale fictive invalide.',
}

def check_mti(mti):
    if not isinstance(mti,str) or mti not in MTIS:
        raise CodecError('ISO8583_INVALID_MTI')


def check_field(number, value):
    spec = FIELDS[number]
    if (not isinstance(value,str) or not re.fullmatch(spec.pattern,value,re.ASCII)
        or (not 1 <= len(value) <= spec.size if spec.prefix else len(value)!=spec.size)):
        raise CodecError('ISO8583_FIELD_FORMAT',field=number)


def normalize_fields(fields):
    if not isinstance(fields,dict) or len(fields)>len(FIELDS):
        raise CodecError('ISO8583_INVALID_FIELDS')
    result = {}
    for key,value in fields.items():
        # JSON keys must be canonical strings; reject "02", field 1, bit 65, etc.
        if not isinstance(key,str) or not re.fullmatch(r'[1-9][0-9]{0,2}',key,re.ASCII) or int(key) not in FIELDS:
            raise CodecError('ISO8583_UNKNOWN_FIELD')
        number=int(key)
        check_field(number,value)
        result[number]=value
    return result


def check_timestamp(value, number):
    try:
        parsed=datetime.strptime('2000'+value,'%Y%m%d%H%M%S')
        if parsed.strftime('%m%d%H%M%S')!=value: raise ValueError('non-canonical timestamp')
    except ValueError:
        raise CodecError('ISO8583_INVALID_TIMESTAMP','usage',number) from None


def validate_emv_field(mti,fields):
    if 55 not in fields:return
    if mti not in {"0100","0200"} or 90 in fields or fields.get(3)!="000000":
        raise CodecError("EMV_DE55_OPERATION","usage",55)
    check_field(55,fields[55])
    try:
        emv_tlv.validate_de55(fields[55],fields.get(4),fields.get(49))
    except emv_tlv.EMVError as exc:
        raise CodecError(exc.code,"usage",55) from None


def validate_usage(mti, fields):
    required, optional = RULES[mti]
    def error(code, number):
        raise CodecError(code,'usage',number)
    missing=required-fields.keys()
    if missing: error('ISO8583_REQUIRED_FIELD',min(missing))
    forbidden=fields.keys()-(required|optional)
    if forbidden: error('ISO8583_FIELD_NOT_ALLOWED',min(forbidden))
    for n,v in fields.items():
        if n==2 and v not in DEMO_PANS: error('ISO8583_DEMO_VALUE_ONLY',n)
        if n==3 and v not in {'000000','200000'}: error('ISO8583_INVALID_PROCESSING_CODE',n)
        if n==4 and int(v)==0: error('ISO8583_INVALID_AMOUNT',n)
        if n==7: check_timestamp(v,n)
        if n==32 and v not in {'1','00000000001'}: error('ISO8583_DEMO_VALUE_ONLY',n)
        if n==37 and not re.fullmatch(r'DEMO[0-9]{8}',v): error('ISO8583_DEMO_VALUE_ONLY',n)
        if n==38 and not re.fullmatch(r'D[0-9]{5}',v): error('ISO8583_DEMO_VALUE_ONLY',n)
        if n==39 and v not in RESPONSE_CODES: error('ISO8583_INVALID_RESPONSE_CODE',n)
        if n==41 and v!='DEMO0001': error('ISO8583_DEMO_VALUE_ONLY',n)
        if n==42 and v!='DEMO00000000001': error('ISO8583_DEMO_VALUE_ONLY',n)
        if n==48 and v not in {'DEMO-PURCHASE','DEMO-REFUND','DEMO-TRAINING','DEMO-REVERSAL'}: error('ISO8583_DEMO_VALUE_ONLY',n)
        if n==49 and v not in CURRENCIES: error('ISO8583_INVALID_CURRENCY',n)
        if n==70 and v not in {'001','002','301'}: error('ISO8583_INVALID_NETWORK_CODE',n)
        if n==90:
            # Demo subset: original MTI + original STAN + original DE7 + two fixed IDs.
            if v[:4] not in {'0100','0200'} or v[20:]!='00000000001'+'00000000000':
                error('ISO8583_INVALID_ORIGINAL_DATA',n)
            check_timestamp(v[10:20],n)
    validate_emv_field(mti,fields)
    if mti in {'0110','0210'} and ((38 in fields) != (fields[39]=='00')):
        error('ISO8583_INVALID_AUTH_CODE',38)


def make_bitmap(fields):
    secondary=any(n>64 for n in fields)
    size=128 if secondary else 64
    bits=[0]*size
    if secondary: bits[0]=1
    for n in fields: bits[n-1]=1
    return ''.join(f'{int("".join(map(str,bits[i:i+4])),2):X}' for i in range(0,size,4))


def result(mti, fields, wire, bitmap):
    parts=[]
    for n,v in sorted(fields.items()):
        spec=FIELDS[n]
        parts.append({'number':n,'label':spec.label,'value':v,'length':len(v),
                      'format':'LLVAR' if spec.prefix==2 else 'LLLVAR' if spec.prefix==3 else 'FIXED'})
    return {'profile':PROFILE,'mti':mti,'messageType':MTIS[mti],
            'bitmap':bitmap,'primaryBitmap':bitmap[:16],'secondaryBitmap':bitmap[16:] or None,
            'activeFields':sorted(fields),'fields':{str(n):v for n,v in sorted(fields.items())},
            'elements':parts,'wire':wire,'byteLength':len(wire),
            'validation':{'structure':'PASS','usage':'PASS'},'simulation':True}


def encode(mti, fields):
    check_mti(mti)
    normalized=normalize_fields(fields)
    validate_usage(mti,normalized)
    bitmap=make_bitmap(normalized)
    chunks=[mti,bitmap]
    for n,v in sorted(normalized.items()):
        prefix=FIELDS[n].prefix
        if prefix: chunks.append(f'{len(v):0{prefix}d}')
        chunks.append(v)
    return result(mti,normalized,''.join(chunks),bitmap)


def decode(wire):
    if not isinstance(wire,str) or len(wire)>MAX_WIRE or not wire.isascii() or not re.fullmatch(r'[A-Z0-9-]+',wire,re.ASCII):
        raise CodecError('ISO8583_WIRE_FORMAT')
    if len(wire)<20: raise CodecError('ISO8583_TRUNCATED')
    mti=wire[:4]; check_mti(mti)
    primary=wire[4:20]
    if not re.fullmatch(r'[0-9A-F]{16}',primary): raise CodecError('ISO8583_WIRE_FORMAT')
    secondary=bool(int(primary[0],16)&8)
    offset=36 if secondary else 20
    if len(wire)<offset: raise CodecError('ISO8583_TRUNCATED')
    bitmap=wire[4:offset]
    if not re.fullmatch(r'[0-9A-F]+',bitmap): raise CodecError('ISO8583_WIRE_FORMAT')
    if secondary and int(bitmap[16:],16)==0: raise CodecError('ISO8583_BITMAP_NONCANONICAL')
    bits=''.join(f'{int(c,16):04b}' for c in bitmap)
    numbers=[i+1 for i,b in enumerate(bits) if b=='1' and i!=0]
    fields={}
    for n in numbers:
        if n not in FIELDS: raise CodecError('ISO8583_UNKNOWN_FIELD')
        spec=FIELDS[n]; count=spec.size
        if spec.prefix:
            if len(wire)<offset+spec.prefix: raise CodecError('ISO8583_TRUNCATED',field=n)
            prefix=wire[offset:offset+spec.prefix]; offset+=spec.prefix
            if not re.fullmatch(r'[0-9]+',prefix): raise CodecError('ISO8583_FIELD_FORMAT',field=n)
            count=int(prefix)
            if not 1<=count<=spec.size: raise CodecError('ISO8583_FIELD_FORMAT',field=n)
        if len(wire)<offset+count: raise CodecError('ISO8583_TRUNCATED',field=n)
        value=wire[offset:offset+count]; offset+=count
        check_field(n,value);fields[n]=value
    if offset!=len(wire): raise CodecError('ISO8583_TRAILING_DATA')
    validate_usage(mti,fields)
    return result(mti,fields,wire,bitmap)


def example(mti):
    check_mti(mti)
    if mti in {'0800','0810'}:
        f={'7':'1230143000','11':'000001','70':'301'}
    else:
        f={'3':'000000','4':'000000010000','7':'1230143000','11':'000001','37':'DEMO00000001','41':'DEMO0001','49':'978'}
        if mti in {'0100','0200'}: f.update({'2':DEMO_PAN,'32':'1','48':'DEMO-PURCHASE'})
        if mti in {'0400','0410','0420','0430'}: f.update({'11':'000002','90':'0200'+'000001'+'1230143000'+'00000000001'+'00000000000'})
    if mti in {'0110','0210','0410','0430','0810'}: f['39']='00'
    if mti in {'0110','0210'}: f['38']='D00001'
    return {'mti':mti,'fields':f}


def profile():
    return {'profile':PROFILE,'revision':4,'demoPans':list(DEMO_PANS),'simulation':True,'encoding':'ASCII MTI + ASCII HEX bitmap(s) + ASCII fields',
            'mtis':[{'mti':m,'label':label,'required':sorted(RULES[m][0]),'optional':sorted(RULES[m][1]),'example':example(m)} for m,label in MTIS.items()],
            'fields':[{'number':n,'label':f.label,'maxLength':f.size,'prefixDigits':f.prefix} for n,f in sorted(FIELDS.items())],
            'responseCodes':[{'code':k,'label':v} for k,v in RESPONSE_CODES.items()]}
