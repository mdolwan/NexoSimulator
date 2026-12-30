"""Private lifecycle: exact cents, original references, invariants, atomicity and API."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import httpx
from tests import _db_env
import main
from app.services import iso8583_codec as codec
from app.services.iso8583_simulator import ISO8583Simulator, SimulatorError
from app.storage import Database
from app.services.persistent_iso8583 import PersistentISO8583Simulator

class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.sim=ISO8583Simulator();self.sid=self.sim.snapshot()['sessionId']

    def prepare(self,mti,**kw):
        return self.sim.prepare(self.sid,mti,**kw)['request']

    def send(self,mti,scenario='normal',**kw):
        p=self.prepare(mti,**kw)
        r=self.sim.send(self.sid,p['wire'],scenario)
        self.assertEqual(r['request'],codec.decode(p['wire']))
        self.assertEqual(r['response'],codec.decode(r['response']['wire']))
        self.assertEqual(r['responseCode'],r['response']['fields']['39'])
        return r

    def auth(self,amount='100.00',card='DEMO-ACTIVE'):
        r=self.send('0100',card_id=card,amount=amount)
        self.assertEqual(r['responseCode'],'00')
        return r['transaction']

    def buy(self,amount='100.00',card='DEMO-ACTIVE'):
        r=self.send('0200',card_id=card,amount=amount)
        self.assertEqual(r['responseCode'],'00')
        return r['transaction']

    def capture(self,tx,amount='100.00',**kw):
        return self.send('0200',original_rrn=tx['rrn'],linked_action='capture',amount=amount,**kw)

    def refund(self,tx,amount,**kw):
        return self.send('0200',original_rrn=tx['rrn'],linked_action='refund',amount=amount,**kw)

    def reverse(self,tx,mti='0400',**kw):
        return self.send(mti,original_rrn=tx['rrn'],**kw)

    def balances(self,posted,reserved,available,card='DEMO-ACTIVE'):
        c=next(x for x in self.sim.snapshot()['cards'] if x['cardId']==card)
        self.assertEqual((c['posted'],c['reserved'],c['available']),(posted,reserved,available))

    def test_prepare_linked_no_effect_and_de90(self):
        tx=self.auth()
        before=self.sim.snapshot()
        p=self.prepare('0200',amount='80',original_rrn=tx['rrn'],linked_action='capture')
        self.assertEqual(before,self.sim.snapshot())
        self.assertEqual(p['fields']['90'],tx['originalData'])
        self.assertEqual(len(p['fields']['90']),42)
        self.assertTrue(p['secondaryBitmap'])
        self.assertNotEqual(p['fields']['37'],tx['rrn'])

    def test_full_capture_preserves_available_and_links_reference(self):
        a=self.auth()
        r=self.capture(a)
        self.assertEqual(r['responseCode'],'00')
        self.assertEqual(r['action'],'CAPTURE')
        self.assertEqual(r['response']['mti'],'0210')
        self.assertEqual(r['response']['fields']['38'],a['authorizationCode'])
        self.assertEqual(r['originalTransaction']['state'],'CAPTURED')
        self.assertEqual(r['originalTransaction']['captured'],'100.00')
        self.assertEqual(r['transaction']['parentRrn'],a['rrn'])
        self.assertEqual(r['originalTransaction']['captureRrn'],r['transaction']['rrn'])
        self.balances('400.00','0.00','400.00')

    def test_partial_final_capture_releases_entire_hold(self):
        a=self.auth()
        b=self.capture(a,'80.00')
        self.assertEqual(b['responseCode'],'00')
        self.balances('420.00','0.00','420.00')
        self.assertEqual(self.capture(a,'20.00')['reason'],'INVALID_TRANSITION')
        self.balances('420.00','0.00','420.00')

    def test_capture_exceeds_hold_no_change(self):
        a=self.auth()
        r=self.capture(a,'100.01')
        self.assertEqual((r['responseCode'],r['reason']),('13','CAPTURE_EXCEEDS_HOLD'))
        self.assertEqual(r['before'],r['after'])
        self.assertEqual(r['originalTransaction']['state'],'AUTHORIZED')
        self.balances('500.00','100.00','400.00')

    def test_direct_purchase_then_partial_and_full_refund(self):
        b=self.buy('100')
        r=self.refund(b,'25.50')
        self.assertEqual(r['responseCode'],'00')
        self.assertEqual(r['request']['fields']['3'],'200000')
        self.assertEqual(r['originalTransaction']['state'],'PARTIALLY_REFUNDED')
        self.assertEqual(r['originalTransaction']['remainingRefundable'],'74.50')
        self.balances('425.50','0.00','425.50')
        r=self.refund(b,'74.50')
        self.assertEqual(r['originalTransaction']['state'],'REFUNDED')
        self.assertEqual(r['originalTransaction']['remainingRefundable'],'0.00')
        self.balances('500.00','0.00','500.00')

    def test_overrefund_rejects_full_requested_amount(self):
        b=self.buy('25.50')
        r=self.refund(b,'100.00')
        self.assertEqual((r['responseCode'],r['reason']),('13','REFUND_EXCEEDS_BALANCE'))
        self.assertEqual(r['originalTransaction']['refunded'],'0.00')
        self.assertEqual(r['originalTransaction']['remainingRefundable'],'25.50')
        self.balances('474.50','0.00','474.50')

    def test_partial_refund_then_excess_and_exact_remaining(self):
        b=self.buy('25.50')
        self.refund(b,'10.20')
        r=self.refund(b,'15.31')
        self.assertEqual(r['responseCode'],'13')
        self.assertEqual(r['originalTransaction']['remainingRefundable'],'15.30')
        self.assertEqual(self.refund(b,'15.30')['responseCode'],'00')
        self.balances('500.00','0.00','500.00')
        self.assertEqual(self.refund(b,'0.01')['reason'],'INVALID_TRANSITION')

    def test_refund_capture_not_authorization(self):
        a=self.auth()
        self.assertEqual(self.refund(a,'20')['reason'],'INVALID_TRANSITION')
        b=self.capture(a,'80')['transaction']
        r=self.refund(b,'50')
        self.assertEqual(r['responseCode'],'00')
        self.assertEqual(r['originalTransaction']['remainingRefundable'],'30.00')
        self.balances('470.00','0.00','470.00')

    def test_void_hold_and_second_reversal_rejected(self):
        a=self.auth()
        r=self.reverse(a)
        self.assertEqual(r['response']['mti'],'0410')
        self.assertEqual(r['effect'],'RELEASE')
        self.assertEqual(r['originalTransaction']['state'],'REVERSED')
        self.balances('500.00','0.00','500.00')
        self.assertEqual(self.reverse(a,'0420')['responseCode'],'12')
        self.assertEqual(self.capture(a)['responseCode'],'12')

    def test_reversal_advice_of_purchase(self):
        b=self.buy('25.50')
        r=self.reverse(b,'0420')
        self.assertEqual(r['response']['mti'],'0430')
        self.assertEqual(r['effect'],'REVERSAL_CREDIT')
        self.assertEqual(r['originalTransaction']['state'],'REVERSED')
        self.assertEqual(r['originalTransaction']['remainingRefundable'],'0.00')
        self.balances('500.00','0.00','500.00')
        self.assertEqual(self.refund(b,'1')['responseCode'],'12')

    def test_reversal_after_refund_rejected(self):
        b=self.buy()
        self.refund(b,'25')
        r=self.reverse(b)
        self.assertEqual(r['reason'],'INVALID_TRANSITION')
        self.balances('425.00','0.00','425.00')

    def test_reverse_capture_not_original_auth(self):
        a=self.auth()
        b=self.capture(a,'70')['transaction']
        self.assertEqual(self.reverse(a)['reason'],'INVALID_TRANSITION')
        self.assertEqual(self.reverse(b)['responseCode'],'00')
        self.balances('500.00','0.00','500.00')

    def test_reversal_mismatched_amount_raw(self):
        a=self.auth()
        p=self.prepare('0400',original_rrn=a['rrn'])
        p['fields']['4']='000000000001'
        r=self.sim.send(self.sid,codec.encode('0400',p['fields'])['wire'])
        self.assertEqual(r['reason'],'REVERSAL_AMOUNT_MISMATCH')
        self.balances('500.00','100.00','400.00')

    def test_reversal_without_pan_uses_original(self):
        a=self.auth()
        p=self.prepare('0400',original_rrn=a['rrn'])
        del p['fields']['2']
        r=self.sim.send(self.sid,codec.encode('0400',p['fields'])['wire'])
        self.assertEqual(r['responseCode'],'00')
        self.balances('500.00','0.00','500.00')

    def test_wrong_card_and_unknown_original(self):
        a=self.auth()
        p=self.prepare('0200',amount='100',original_rrn=a['rrn'],linked_action='capture')
        fields=deepcopy(p['fields']);fields['2']=codec.DEMO_PANS[1]
        r=self.sim.send(self.sid,codec.encode('0200',fields)['wire'])
        self.assertEqual(r['reason'],'ORIGINAL_CARD_MISMATCH')
        p=self.prepare('0200',amount='100',original_rrn=a['rrn'],linked_action='capture')
        fields=p['fields'];fields['90']=fields['90'][:4]+'999999'+fields['90'][10:]
        r=self.sim.send(self.sid,codec.encode('0200',fields)['wire'])
        self.assertEqual(r['reason'],'ORIGINAL_NOT_FOUND')
        self.balances('500.00','100.00','400.00')
        self.balances('30.00','0.00','30.00','DEMO-LOW')

    def test_ambiguous_original_identity_rejected_before_commit(self):
        p=self.prepare('0100',card_id='DEMO-ACTIVE',amount='100')
        self.sim.send(self.sid,p['wire'])
        f=deepcopy(p['fields']);f['37']='DEMO99999999'
        with self.assertRaises(SimulatorError) as err:
            self.sim.send(self.sid,codec.encode('0100',f)['wire'])
        self.assertEqual(err.exception.code,'ISO8583_SIMULATOR_ORIGINAL_CONFLICT')
        self.balances('500.00','100.00','400.00')

    def test_declined_linked_operation_does_not_change_original(self):
        a=self.auth()
        r=self.capture(a,scenario='issuer_unavailable')
        self.assertEqual(r['responseCode'],'91')
        self.assertEqual(r['originalTransaction']['state'],'AUTHORIZED')
        self.balances('500.00','100.00','400.00')

    def test_replayed_capture_returns_original_and_current_snapshot(self):
        a=self.auth()
        p=self.prepare('0200',amount='80',original_rrn=a['rrn'],linked_action='capture')
        r=self.sim.send(self.sid,p['wire'])
        self.refund(r['transaction'],'20')
        b=self.sim.send(self.sid,p['wire'])
        self.assertTrue(b['replayed'])
        self.assertEqual(b['response'],r['response'])
        self.assertEqual(b['after'],r['after'])
        self.assertEqual(b['transaction']['state'],'DEBITED')
        self.balances('440.00','0.00','440.00')
        self.assertEqual(b['session']['processedCount'],3)

    def test_concurrent_distinct_captures_only_one_approved(self):
        a=self.auth()
        wires=[self.prepare('0200',amount='80',original_rrn=a['rrn'],linked_action='capture')['wire'] for _ in range(2)]
        with ThreadPoolExecutor(max_workers=2) as pool:
            rs=list(pool.map(lambda w:self.sim.send(self.sid,w),wires))
        self.assertEqual(sorted(r['responseCode'] for r in rs),['00','12'])
        self.balances('420.00','0.00','420.00')

    def test_concurrent_distinct_refunds_cannot_exceed_amount(self):
        b=self.buy()
        wires=[self.prepare('0200',amount='80',original_rrn=b['rrn'],linked_action='refund')['wire'] for _ in range(2)]
        with ThreadPoolExecutor(max_workers=2) as pool:
            rs=list(pool.map(lambda w:self.sim.send(self.sid,w),wires))
        self.assertEqual(sorted(r['responseCode'] for r in rs),['00','13'])
        self.balances('480.00','0.00','480.00')

    def test_concurrent_exact_refund_replay_once(self):
        b=self.buy()
        p=self.prepare('0200',amount='25',original_rrn=b['rrn'],linked_action='refund')
        with ThreadPoolExecutor(max_workers=6) as pool:
            rs=list(pool.map(lambda _:self.sim.send(self.sid,p['wire']),range(12)))
        self.assertEqual(sum(not r['replayed'] for r in rs),1)
        self.balances('425.00','0.00','425.00')

    def test_expiry_idempotent_and_capture_rejected(self):
        a=self.auth()
        r=self.sim.expire(self.sid,a['rrn'])
        self.assertEqual(r['transaction']['state'],'EXPIRED')
        self.assertFalse(r['replayed'])
        before=self.sim.snapshot()
        self.assertTrue(self.sim.expire(self.sid,a['rrn'])['replayed'])
        self.assertEqual(before,self.sim.snapshot())
        self.balances('500.00','0.00','500.00')
        self.assertEqual(self.capture(a)['responseCode'],'12')

    def test_expiry_invalid_state(self):
        b=self.buy()
        with self.assertRaises(SimulatorError) as er:self.sim.expire(self.sid,b['rrn'])
        self.assertEqual(er.exception.code,'ISO8583_SIMULATOR_TRANSITION')
        with self.assertRaises(SimulatorError) as er:self.sim.expire(self.sid,'DEMO99999999')
        self.assertEqual(er.exception.status,404)

    def test_response_encoding_error_atomic_in_capture(self):
        a=self.auth()
        p=self.prepare('0200',amount='80',original_rrn=a['rrn'],linked_action='capture')
        before=self.sim.snapshot()
        with patch.object(codec,'encode',side_effect=RuntimeError('test')):
            with self.assertRaises(RuntimeError):self.sim.send(self.sid,p['wire'])
        self.assertEqual(before,self.sim.snapshot())

    def test_reset_erases_register_and_invalidates_old_expiry(self):
        a=self.auth()
        self.sim.reset(self.sid)
        self.assertEqual(self.sim.snapshot()['transactions'],[])
        self.assertEqual(self.sim.snapshot()['recentOperations'],[])
        self.balances('500.00','0.00','500.00')
        with self.assertRaises(SimulatorError) as err:self.sim.expire(self.sid,a['rrn'])
        self.assertEqual(err.exception.code,'ISO8583_SESSION_CHANGED')

    def test_multiple_holds_and_other_cards_isolated(self):
        a=self.auth('100');b=self.auth('40')
        low=self.auth('10','DEMO-LOW')
        self.capture(a,'80')
        self.balances('420.00','40.00','380.00')
        self.balances('30.00','10.00','20.00','DEMO-LOW')
        self.reverse(b)
        self.sim.expire(self.sid,low['rrn'])
        self.balances('420.00','0.00','420.00')
        self.balances('30.00','0.00','30.00','DEMO-LOW')

class LifecycleApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=TemporaryDirectory();self.db=Database(Path(self.tmp.name)/'test.db')
        self.sim=PersistentISO8583Simulator(self.db)
        self.patches=[patch.object(main,'database',self.db),patch.object(main,'iso8583_simulator',self.sim)]
        for p in self.patches:p.start()
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url='http://localhost')
        self.url='/api/iso8583/simulator';self.sid=self.sim.snapshot()['sessionId']

    async def asyncTearDown(self):
        await self.client.aclose()
        for p in reversed(self.patches):p.stop()
        self.tmp.cleanup()

    async def prepare(self,**kw):
        r=await self.client.post(self.url+'/prepare',json={'sessionId':self.sid}|kw)
        self.assertEqual(r.status_code,200,r.text)
        return {'sessionId':self.sid,'wire':r.json()['request']['wire'],'scenario':'normal'}

    async def send(self,**kw):
        p=await self.prepare(**kw)
        r=await self.client.post(self.url+'/send',json=p)
        self.assertEqual(r.status_code,200,r.text)
        return r.json()

    async def test_api_capture_refund_and_db_isolation(self):
        before=self.db.overview()
        a=await self.send(mti='0100',cardId='DEMO-ACTIVE',amount='100')
        b=await self.send(mti='0200',originalRrn=a['transaction']['rrn'],linkedAction='capture',amount='80')
        r=await self.send(mti='0200',originalRrn=b['transaction']['rrn'],linkedAction='refund',amount='100')
        self.assertEqual(r['responseCode'],'13')
        r=await self.send(mti='0200',originalRrn=b['transaction']['rrn'],linkedAction='refund',amount='80')
        self.assertEqual(r['originalTransaction']['state'],'REFUNDED')
        self.assertEqual(r['after']['posted'],'500.00')
        after=self.db.overview()
        for key in ('accounts','recentNexoPayments','recentIsoFlows'):self.assertEqual(before[key],after[key])
        counts=before['counts'].copy();counts['audit_events']+=8;counts['iso8583_transactions']+=2;counts['iso8583_operations']+=4
        self.assertEqual(counts,after['counts'])
        self.assertNotIn(codec.DEMO_PAN,str(after['recentAuditEvents']))

    async def test_expire_api_confirmation_and_stale_session(self):
        a=await self.send(mti='0100',cardId='DEMO-ACTIVE',amount='100')
        payload={'sessionId':self.sid,'originalRrn':a['transaction']['rrn']}
        for confirm in [False,1,'true']:
            r=await self.client.post(self.url+'/expire',json=payload|{'confirm':confirm})
            self.assertEqual(r.status_code,400)
        r=await self.client.post(self.url+'/expire',json=payload|{'confirm':True})
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.json()['transaction']['state'],'EXPIRED')
        r=await self.client.post(self.url+'/expire',json=payload|{'confirm':True})
        self.assertTrue(r.json()['replayed'])
        await self.client.post(self.url+'/reset',json={'sessionId':self.sid,'confirm':True})
        r=await self.client.post(self.url+'/expire',json=payload|{'confirm':True})
        self.assertEqual(r.status_code,409)

    async def test_invalid_prepare_and_openapi(self):
        for body in [
            {'mti':'0200','amount':'10','linkedAction':'capture'},
            {'mti':'0200','amount':'10','linkedAction':'refund','originalRrn':'DEMO99999999'},
            {'mti':'0400','cardId':'DEMO-ACTIVE','amount':'10'},
            {'mti':'0100','amount':'10','linkedAction':'capture','originalRrn':'DEMO00000001'}
        ]:
            r=await self.client.post(self.url+'/prepare',json={'sessionId':self.sid}|body)
            self.assertEqual(r.status_code,400,r.text)
        doc=(await self.client.get('/openapi.json')).json()
        self.assertIn('requestBody',doc['paths'][self.url+'/expire']['post'])
        profile=(await self.client.get('/api/iso8583/profile')).json()
        self.assertEqual(profile['revision'],4)
        mti=next(x for x in profile['mtis'] if x['mti']=='0200')
        self.assertIn(90,mti['optional'])
