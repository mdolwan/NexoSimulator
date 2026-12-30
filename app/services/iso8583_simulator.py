"""Private, bounded, in-memory card lab; never connects to payment networks.

0100 reserves funds; 0200 without DE90 is a direct purchase. In the private
revision 3 profile DE90 links capture, refund and reversals. Manual expiry is
a pedagogical local event, not an ISO message. The session lock covers replay,
decision, mutation and snapshot; no durable ledger until phase 4.
"""
from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from threading import RLock
from uuid import uuid4
import re

from app.services import iso8583_codec as codec

MAX_REQUESTS = 1000
MAX_AMOUNT_MINOR = 500_000  # 5000 EUR, private demo threshold
SCENARIOS = {
    'normal':'Décision selon la carte, le montant et le solde',
    'general_decline':'Refus général simulé (05)',
    'insufficient_funds':'Solde insuffisant simulé (51)',
    'issuer_unavailable':'Émetteur indisponible simulé (91)',
    'system_error':'Erreur système simulée (96)',
}
CARD_DEFINITIONS = (
    ('DEMO-ACTIVE','Carte active',codec.DEMO_PANS[0],'ACTIVE',50_000),
    ('DEMO-LOW','Carte active — petit solde',codec.DEMO_PANS[1],'ACTIVE',3_000),
    ('DEMO-EXPIRED','Carte expirée',codec.DEMO_PANS[2],'EXPIRED',50_000),
    ('DEMO-BLOCKED','Carte bloquée',codec.DEMO_PANS[3],'BLOCKED',50_000),
    ('DEMO-UNKNOWN','Carte inconnue du registre',codec.DEMO_PANS[4],'UNKNOWN',0),
)

MESSAGES = {
    'ISO8583_SESSION_CHANGED':'Session démo modifiée ou redémarrée. Actualisez puis préparez une nouvelle demande.',
    'ISO8583_SIMULATOR_CAPACITY':'Capacité de la session atteinte. Réinitialisez la session démo.',
    'ISO8583_SIMULATOR_CONFLICT':'Référence déjà utilisée avec un message ou scénario différent.',
    'ISO8583_SIMULATOR_MTI':'Le moteur traite uniquement 0100, 0200, 0400, 0420 et 0800.',
    'ISO8583_SIMULATOR_ORIGINAL':'Référence d’origine inconnue de cette session.',
    'ISO8583_SIMULATOR_OPERATION_NOT_FOUND':'Décision ISO 8583 enregistrée introuvable.',
    'ISO8583_SIMULATOR_ORIGINAL_CONFLICT':'Identité DE90 déjà utilisée par une opération approuvée.',
    'ISO8583_SIMULATOR_TRANSITION':'Cette transition n’est pas autorisée dans l’état actuel.',
    'ISO8583_SIMULATOR_PREPARE':'Paramètres de préparation incompatibles avec le type de message.',
    'ISO8583_SIMULATOR_CARD':'Carte de démonstration inconnue.',
    'ISO8583_SIMULATOR_AMOUNT':'Montant EUR positif, au maximum deux décimales et 12 chiffres en centimes.',
    'ISO8583_SIMULATOR_SCENARIO':'Scénario indisponible.',
    'ISO8583_INSUFFICIENT_FUNDS_OPERATION':'Le scénario solde insuffisant est réservé à une autorisation ou un achat direct.',
}

class SimulatorError(Exception):
    def __init__(self,code,status=400):
        super().__init__(code)
        self.code,self.status=code,status

def money(minor):
    return f'{minor//100}.{minor%100:02d}'

def parse_amount(value):
    # No float, no exponent, no thousands separator; accepts French decimal comma.
    if not isinstance(value,str) or not re.fullmatch(r'[0-9]{1,10}(?:[.,][0-9]{1,2})?',value,re.ASCII):
        raise SimulatorError('ISO8583_SIMULATOR_AMOUNT')
    whole,_,fraction=value.replace(',','.').partition('.')
    amount=int(whole)*100+int(fraction.ljust(2,'0') or '0')
    if not 0<amount<=999_999_999_999:
        raise SimulatorError('ISO8583_SIMULATOR_AMOUNT')
    return amount

@dataclass
class Card:
    card_id: str
    label: str
    pan: str
    state: str
    posted: int
    reserved: int = 0

    @property
    def available(self):
        return self.posted-self.reserved

    def snapshot(self):
        known=self.state!='UNKNOWN'
        return {'cardId':self.card_id,'label':self.label,'demoPan':self.pan,
                'status':self.state,'currency':'EUR',
                'posted':money(self.posted) if known else None,
                'reserved':money(self.reserved) if known else None,
                'available':money(self.available) if known else None}

ORIGINAL_IDS='00000000001'+'00000000000'
INITIAL_BALANCES={pan:opening for _,_,pan,_,opening in CARD_DEFINITIONS}
RESPONSE_MTIS={'0100':'0110','0200':'0210','0400':'0410','0420':'0430','0800':'0810'}

def original_data(mti,fields):
    # The private profile uses fixed dummy acquirer/forwarder IDs.
    return mti+fields['11']+fields['7']+ORIGINAL_IDS

@dataclass(frozen=True)
class Transaction:
    rrn: str
    mti: str
    de90: str
    pan: str
    amount: int
    auth_code: str
    state: str
    parent_rrn: str | None = None
    capture_rrn: str | None = None
    captured: int = 0
    refunded: int = 0

    @property
    def refundable(self):
        return self.amount-self.refunded if self.mti=='0200' and self.state in {'DEBITED','PARTIALLY_REFUNDED'} else 0

    def snapshot(self):
        return {'rrn':self.rrn,'mti':self.mti,'originalData':self.de90,
                'cardId':next(row[0] for row in CARD_DEFINITIONS if row[2]==self.pan),
                'state':self.state,'amount':money(self.amount),'currency':'EUR',
                'authorizationCode':self.auth_code,'parentRrn':self.parent_rrn,
                'captureRrn':self.capture_rrn,'captured':money(self.captured),
                'refunded':money(self.refunded),'remainingRefundable':money(self.refundable),
                'reserved':money(self.amount if self.state=='AUTHORIZED' else 0)}

class ISO8583Simulator:
    def __init__(self):
        self._lock=RLock()
        self._init_session()

    def _init_session(self):
        self._session=str(uuid4())
        self._revision=0
        self._counter=0
        self._link=True
        self._cards={args[0]:Card(*args) for args in CARD_DEFINITIONS}
        self._by_pan={card.pan:card for card in self._cards.values()}
        self._replays={}
        self._transactions={}
        self._original_index={}
        self._history=[]
        self._auth_counter=0

    def _require_session(self,session_id):
        if session_id!=self._session:
            raise SimulatorError('ISO8583_SESSION_CHANGED',409)

    def _snapshot(self):
        return {'sessionId':self._session,'revision':self._revision,'persistence':'VOLATILE',
                'networkOnline':self._link,'processedCount':len(self._replays),
                'capacity':MAX_REQUESTS,'maxAmountEUR':money(MAX_AMOUNT_MINOR),
                'cards':[card.snapshot() for card in self._cards.values()],
                'scenarios':[{'id':k,'label':v} for k,v in SCENARIOS.items()],
                'transactions':[tx.snapshot() for tx in reversed(list(self._transactions.values()))],
                'recentOperations':deepcopy(self._history[-30:][::-1]),
                'simulation':True}

    def snapshot(self):
        with self._lock:
            return self._snapshot()

    def reset(self,session_id):
        with self._lock:
            self._require_session(session_id)
            self._init_session()
            return self._snapshot()

    def prepare(self,session_id,mti,card_id=None,amount=None,network_code=None,
                original_rrn=None,linked_action=None,emv_data=None):
        with self._lock:
            self._require_session(session_id)
            if mti not in RESPONSE_MTIS:
                raise SimulatorError('ISO8583_SIMULATOR_MTI')
            origin=None
            if mti=='0800':
                if any(v is not None for v in (card_id,amount,original_rrn,linked_action)) or network_code not in {'001','002','301'}:
                    raise SimulatorError('ISO8583_SIMULATOR_PREPARE')
            elif mti in {'0400','0420'} or original_rrn is not None or linked_action is not None:
                if network_code is not None or card_id is not None or not original_rrn:
                    raise SimulatorError('ISO8583_SIMULATOR_PREPARE')
                if mti=='0200' and linked_action in {'capture','refund'}:
                    minor=parse_amount(amount)
                elif mti in {'0400','0420'} and linked_action is None and amount is None:
                    pass
                else:
                    raise SimulatorError('ISO8583_SIMULATOR_PREPARE')
                origin=self._transactions.get(original_rrn)
                if origin is None:
                    raise SimulatorError('ISO8583_SIMULATOR_ORIGINAL')
                card=self._by_pan[origin.pan]
                if mti in {'0400','0420'}:
                    minor=origin.amount
            else:
                if network_code is not None or mti not in {'0100','0200'}:
                    raise SimulatorError('ISO8583_SIMULATOR_PREPARE')
                if card_id not in self._cards:
                    raise SimulatorError('ISO8583_SIMULATOR_CARD')
                card=self._cards[card_id]
                minor=parse_amount(amount)
            if emv_data is not None:
                if mti not in {"0100","0200"} or origin is not None or linked_action is not None:
                    raise codec.CodecError("EMV_DE55_OPERATION","usage",55)
                codec.validate_emv_field(mti,{3:"000000",4:f"{minor:012d}",49:"978",55:emv_data})
            if self._counter>=999_999 or len(self._replays)>=MAX_REQUESTS:
                raise SimulatorError('ISO8583_SIMULATOR_CAPACITY',409)
            while self._counter<999_999:
                self._counter+=1
                stan=f'{self._counter:06d}'
                rrn=f'DEMO{self._counter:08d}'
                timestamp=datetime.now(timezone.utc).strftime('%m%d%H%M%S')
                key=('network',timestamp,stan) if mti=='0800' else ('card',rrn)
                ref=mti+stan+timestamp+ORIGINAL_IDS
                if key not in self._replays and ref not in self._original_index: break
            else:
                raise SimulatorError('ISO8583_SIMULATOR_CAPACITY',409)
            fields=codec.example(mti)['fields']
            fields.update({'7':timestamp,'11':stan})
            if mti=='0800':
                fields['70']=network_code
            else:
                fields.update({'2':card.pan,'4':f'{minor:012d}','37':rrn})
                if origin:
                    fields['90']=origin.de90
                    if linked_action=='refund':
                        fields.update({'3':'200000','48':'DEMO-REFUND'})
                    elif mti in {'0400','0420'}:
                        fields['48']='DEMO-REVERSAL'
            if emv_data is not None:fields['55']=emv_data
            return {'sessionId':self._session,'request':codec.encode(mti,fields),'simulation':True}

    @staticmethod
    def _validate_balances(transactions,pan,posted,reserved):
        # Reconstruct the two sums from the candidate transaction register.
        txs=[t for t in transactions.values() if t.pan==pan]
        expected_reserved=sum(t.amount for t in txs if t.mti=='0100' and t.state=='AUTHORIZED')
        expected_posted=INITIAL_BALANCES[pan]-sum(t.amount-t.refunded for t in txs
                                                     if t.mti=='0200' and t.state!='REVERSED')
        if not (0<=reserved<=posted and reserved==expected_reserved and posted==expected_posted):
            raise RuntimeError('invalid internal demo balance')

    def expire(self,session_id,original_rrn):
        """Explicit simulated expiry, not a financial or network message."""
        with self._lock:
            self._require_session(session_id)
            tx=self._transactions.get(original_rrn)
            if tx is None:
                raise SimulatorError('ISO8583_SIMULATOR_ORIGINAL',404)
            if tx.state=='EXPIRED':
                return {'replayed':True,'transaction':tx.snapshot(),'session':self._snapshot(),'simulation':True}
            if tx.mti!='0100' or tx.state!='AUTHORIZED':
                raise SimulatorError('ISO8583_SIMULATOR_TRANSITION',409)
            card=self._by_pan[tx.pan]
            candidate=self._transactions.copy()
            candidate[tx.rrn]=replace(tx,state='EXPIRED')
            reserved=card.reserved-tx.amount
            self._validate_balances(candidate,card.pan,card.posted,reserved)
            self._transactions=candidate
            card.reserved=reserved
            self._revision+=1
            self._history.append({'action':'EXPIRY','rrn':tx.rrn,'originalRrn':tx.rrn,
                                  'mti':None,'amount':money(tx.amount),'responseCode':None,
                                  'effect':'RELEASE','reason':'AUTHORIZATION_EXPIRED'})
            return {'replayed':False,'transaction':candidate[tx.rrn].snapshot(),
                    'session':self._snapshot(),'simulation':True}

    def send(self,session_id,wire,scenario='normal'):
        if scenario not in SCENARIOS:
            raise SimulatorError('ISO8583_SIMULATOR_SCENARIO')
        request=codec.decode(wire)
        mti=request['mti']; f=request['fields']
        if mti not in RESPONSE_MTIS:
            raise SimulatorError('ISO8583_SIMULATOR_MTI')
        key=('network',f['7'],f['11']) if mti=='0800' else ('card',f['37'])
        signature=(request['wire'],scenario)
        with self._lock:
            self._require_session(session_id)
            recorded=self._replays.get(key)
            if recorded is not None:
                if signature!=recorded[0]:
                    raise SimulatorError('ISO8583_SIMULATOR_CONFLICT',409)
                return deepcopy(recorded[1]) | {'replayed':True,'session':self._snapshot()}
            if len(self._replays)>=MAX_REQUESTS:
                raise SimulatorError('ISO8583_SIMULATOR_CAPACITY',409)

            trace=[{'actor':'TERMINAL','detail':f'Message {mti} décodé et validé.'},
                   {'actor':'ACQUIRER','detail':'Contrôle et routage fictifs vers l’émetteur.'}]
            origin=self._transactions.get(self._original_index.get(f.get('90')))
            pan=f.get('2') or (origin.pan if origin else None)
            card=self._by_pan.get(pan)
            before=card.snapshot() if card else None
            posted=card.posted if card else 0
            reserved=card.reserved if card else 0
            online=self._link
            auth_counter=self._auth_counter
            auth_code=None
            effect='NONE'
            issuer_reached=True
            amount=int(f['4']) if mti!='0800' else 0
            candidate=self._transactions.copy()
            original_index=self._original_index.copy()
            action=('NETWORK' if mti=='0800' else 'AUTHORIZE' if mti=='0100' else
                    'REVERSAL' if mti in {'0400','0420'} else 'REFUND' if f['3']=='200000' else
                    'CAPTURE' if '90' in f else 'PURCHASE')

            if scenario=='insufficient_funds' and action not in {'AUTHORIZE','PURCHASE'}:
                raise SimulatorError('ISO8583_INSUFFICIENT_FUNDS_OPERATION')
            if scenario=='issuer_unavailable':
                rc,reason='91','ISSUER_UNAVAILABLE'
                issuer_reached=False
            elif scenario=='system_error':
                rc,reason='96','SIMULATED_SYSTEM_ERROR'
            elif mti!='0800' and not online:
                rc,reason='91','NETWORK_OFFLINE'
                issuer_reached=False
            elif scenario=='general_decline':
                rc,reason='05','SIMULATED_GENERAL_DECLINE'
            elif mti=='0800':
                if f['70']=='001':
                    rc,reason,online,effect='00','NETWORK_SIGN_ON',True,'NETWORK_ON'
                elif f['70']=='002':
                    rc,reason,online,effect='00','NETWORK_SIGN_OFF',False,'NETWORK_OFF'
                elif online:
                    rc,reason='00','NETWORK_ECHO'
                else:
                    rc,reason='91','NETWORK_OFFLINE'
                    issuer_reached=False
            elif f['49']!='978' or (action!='REFUND' and f['3']!='000000') or (action=='REFUND' and '90' not in f):
                rc,reason='12','UNSUPPORTED_TRANSACTION'
            elif action in {'CAPTURE','REFUND','REVERSAL'}:
                # The original identity, card and state are authoritative.
                if origin is None:
                    rc,reason='12','ORIGINAL_NOT_FOUND'
                elif pan!=origin.pan:
                    rc,reason='12','ORIGINAL_CARD_MISMATCH'
                elif action=='CAPTURE':
                    if origin.mti!='0100' or origin.state!='AUTHORIZED':
                        rc,reason='12','INVALID_TRANSITION'
                    elif amount>origin.amount:
                        rc,reason='13','CAPTURE_EXCEEDS_HOLD'
                    else:
                        rc,reason,effect='00','CAPTURED','CAPTURE'
                        posted-=amount
                        reserved-=origin.amount
                        auth_code=origin.auth_code
                        candidate[origin.rrn]=replace(origin,state='CAPTURED',capture_rrn=f['37'],captured=amount)
                elif action=='REFUND':
                    if origin.mti!='0200' or origin.state not in {'DEBITED','PARTIALLY_REFUNDED'}:
                        rc,reason='12','INVALID_TRANSITION'
                    elif amount>origin.refundable:
                        rc,reason='13','REFUND_EXCEEDS_BALANCE'
                    else:
                        rc,reason,effect='00','REFUNDED','CREDIT'
                        posted+=amount
                        refunded=origin.refunded+amount
                        candidate[origin.rrn]=replace(origin,refunded=refunded,
                            state='REFUNDED' if refunded==origin.amount else 'PARTIALLY_REFUNDED')
                        auth_counter+=1
                        auth_code=f'D{auth_counter:05d}'
                else:
                    if not ((origin.mti=='0100' and origin.state=='AUTHORIZED') or
                            (origin.mti=='0200' and origin.state=='DEBITED')):
                        rc,reason='12','INVALID_TRANSITION'
                    elif amount!=origin.amount:
                        rc,reason='13','REVERSAL_AMOUNT_MISMATCH'
                    else:
                        rc,reason='00','REVERSED'
                        if origin.mti=='0100':
                            reserved-=amount
                            effect='RELEASE'
                        else:
                            posted+=amount
                            effect='REVERSAL_CREDIT'
                        candidate[origin.rrn]=replace(origin,state='REVERSED')
            elif card.state=='UNKNOWN':
                rc,reason='14','UNKNOWN_CARD'
            elif card.state=='EXPIRED':
                rc,reason='54','CARD_EXPIRED'
            elif card.state=='BLOCKED':
                rc,reason='05','CARD_BLOCKED'
            elif amount>MAX_AMOUNT_MINOR:
                rc,reason='13','DEMO_AMOUNT_LIMIT'
            elif scenario=='insufficient_funds':
                rc,reason='51','SIMULATED_INSUFFICIENT_FUNDS'
            elif amount>card.available:
                rc,reason='51','INSUFFICIENT_FUNDS'
            else:
                rc,reason='00','APPROVED'
                if mti=='0100':
                    reserved+=amount
                    effect='HOLD'
                else:
                    posted-=amount
                    effect='DEBIT'
                auth_counter+=1
                auth_code=f'D{auth_counter:05d}'

            if rc=='00' and action in {'AUTHORIZE','PURCHASE','CAPTURE'}:
                ref=original_data(mti,f)
                if ref in original_index:
                    raise SimulatorError('ISO8583_SIMULATOR_ORIGINAL_CONFLICT',409)
                new_tx=Transaction(f['37'],mti,ref,card.pan,amount,auth_code,
                                   'AUTHORIZED' if mti=='0100' else 'DEBITED',
                                   parent_rrn=origin.rrn if action=='CAPTURE' else None)
                candidate[new_tx.rrn]=new_tx
                original_index[ref]=new_tx.rrn

            reply_fields=dict(f)
            # Terminal-side ICC data is NOT an issuer cryptogram or response.
            if '55' in reply_fields:
                reply_fields.pop('55')
                trace.append({'actor':'ACQUIRER','detail':'DE55 fictif contrôlé (montant/devise) ; cryptographie non vérifiée.'})
            reply_fields['39']=rc
            if rc=='00' and mti in {'0100','0200'}:
                reply_fields['38']=auth_code
            response=codec.encode(RESPONSE_MTIS[mti],reply_fields)
            if card:
                self._validate_balances(candidate,card.pan,posted,reserved)
            trace.append({'actor':'ISSUER' if issuer_reached else 'ACQUIRER',
                          'detail':f'{reason} — DE39={rc}'})
            trace.append({'actor':'ACQUIRER','detail':f'Retour {response["mti"]} validé.'})
            trace.append({'actor':'TERMINAL','detail':'Accepté (démo).' if rc=='00' else 'Refusé (démo).'})

            if card:
                card.posted,card.reserved=posted,reserved
            self._transactions,self._original_index=candidate,original_index
            self._link,self._auth_counter=online,auth_counter
            self._revision+=1
            result={'sessionId':self._session,'request':request,'response':response,
                    'responseCode':rc,'responseLabel':codec.RESPONSE_CODES[rc],
                    'decision':'APPROVED' if rc=='00' else 'DECLINED',
                    'reason':reason,'effect':effect,'before':before,
                    'after':card.snapshot() if card else None,
                    'action':action,'originalRrn':origin.rrn if origin else None,
                    'transaction':candidate[f['37']].snapshot() if mti!='0800' and f['37'] in candidate else None,
                    'originalTransaction':candidate[origin.rrn].snapshot() if origin else None,
                    'networkOnline':online,'scenario':scenario,'trace':trace,
                    'simulation':True}
            self._history.append({'action':action,'rrn':f.get('37'),'originalRrn':result['originalRrn'],
                                  'mti':mti,'amount':money(amount) if mti!='0800' else None,
                                  'responseCode':rc,'effect':effect,'reason':reason})
            self._replays[key]=(signature,deepcopy(result))
            return result | {'replayed':False,'session':self._snapshot()}
