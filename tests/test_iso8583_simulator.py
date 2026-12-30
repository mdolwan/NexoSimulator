"""In-memory issuer/acquirer decisions, isolation, replay and API contracts."""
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
from app.services.iso8583_simulator import ISO8583Simulator, SimulatorError, parse_amount
from app.storage import Database
from app.services.persistent_iso8583 import PersistentISO8583Simulator

class SimulatorTests(unittest.TestCase):
    def setUp(self):
        self.sim=ISO8583Simulator()
        self.sid=self.sim.snapshot()['sessionId']

    def prepare(self,mti='0100',card='DEMO-ACTIVE',amount='100.00',network=None):
        return self.sim.prepare(self.sid,mti,card if mti!='0800' else None,
                                amount if mti!='0800' else None,network)['request']

    def send(self,mti='0100',card='DEMO-ACTIVE',amount='100.00',scenario='normal',network=None):
        p=self.prepare(mti,card,amount,network)
        result=self.sim.send(self.sid,p['wire'],scenario)
        self.assertEqual(result['request'],codec.decode(p['wire']))
        self.assertEqual(result['response'],codec.decode(result['response']['wire']))
        self.assertEqual(result['response']['fields']['39'],result['responseCode'])
        return result

    def card(self,card='DEMO-ACTIVE'):
        return next(c for c in self.sim.snapshot()['cards'] if c['cardId']==card)

    def test_prepare_no_effect(self):
        before=self.sim.snapshot()
        a=self.prepare();b=self.prepare()
        self.assertNotEqual(a['fields']['37'],b['fields']['37'])
        self.assertNotEqual(a['fields']['11'],b['fields']['11'])
        self.assertEqual(before,self.sim.snapshot())

    def test_authorize_holds_without_debit(self):
        r=self.send()
        self.assertEqual(r['response']['mti'],'0110')
        self.assertEqual(r['responseCode'],'00')
        self.assertEqual(r['effect'],'HOLD')
        self.assertEqual(r['after']['posted'],'500.00')
        self.assertEqual(r['after']['reserved'],'100.00')
        self.assertEqual(r['after']['available'],'400.00')
        self.assertEqual(r['before']['available'],'500.00')
        self.assertIn('38',r['response']['fields'])
        for key in ('7','11','37','4','41','49'):
            self.assertEqual(r['request']['fields'][key],r['response']['fields'][key])

    def test_independent_financial_operation_does_not_consume_hold(self):
        self.send()
        r=self.send('0200',amount='25,50')
        self.assertEqual(r['response']['mti'],'0210')
        self.assertEqual(r['effect'],'DEBIT')
        self.assertEqual(r['after']['posted'],'474.50')
        self.assertEqual(r['after']['reserved'],'100.00')
        self.assertEqual(r['after']['available'],'374.50')

    def test_exact_balance_and_insufficient_funds(self):
        approved=self.send(amount='500.00')
        self.assertEqual(approved['responseCode'],'00')
        declined=self.send('0200',amount='0.01')
        self.assertEqual(declined['responseCode'],'51')
        self.assertEqual(declined['before'],declined['after'])
        self.assertNotIn('38',declined['response']['fields'])
        self.assertEqual(self.card()['available'],'0.00')

    def test_low_balance_card(self):
        r=self.send(card='DEMO-LOW')
        self.assertEqual(r['responseCode'],'51')
        self.assertEqual(r['after']['available'],'30.00')

    def test_card_status_decisions(self):
        for card,code,reasons in [('DEMO-EXPIRED','54','CARD_EXPIRED'),('DEMO-BLOCKED','05','CARD_BLOCKED'),
                                  ('DEMO-UNKNOWN','14','UNKNOWN_CARD')]:
            with self.subTest(card=card):
                r=self.send(card=card)
                self.assertEqual((r['responseCode'],r['reason']),(code,reasons))
                self.assertEqual(r['before'],r['after'])
                self.assertNotIn('38',r['response']['fields'])

    def test_amount_limit_response(self):
        r=self.send(amount='5000.01')
        self.assertEqual(r['responseCode'],'13')
        self.assertEqual(r['before'],r['after'])

    def test_processing_code_currency_not_supported(self):
        for key,value in [('3','200000'),('49','840')]:
            p=self.prepare()
            p['fields'][key]=value
            r=self.sim.send(self.sid,codec.encode(p['mti'],p['fields'])['wire'])
            self.assertEqual(r['responseCode'],'12')
            self.assertEqual(r['before'],r['after'])

    def test_forced_scenarios_no_effect(self):
        for scenario,code in [('general_decline','05'),('issuer_unavailable','91'),('system_error','96'),('insufficient_funds','51')]:
            r=self.send('0200',scenario=scenario)
            self.assertEqual(r['responseCode'],code)
            self.assertEqual(r['before'],r['after'])
            self.assertEqual(r['effect'],'NONE')
        self.assertEqual(self.card()['available'],'500.00')

    def test_insufficient_funds_authorization_and_scope(self):
        r=self.send("0100",amount="1",scenario="insufficient_funds")
        self.assertEqual((r["responseCode"],r["reason"],r["effect"]),("51","SIMULATED_INSUFFICIENT_FUNDS","NONE"))
        self.assertEqual(r["before"],r["after"])
        p=self.prepare("0800",network="001")
        before=self.sim.snapshot()
        with self.assertRaises(SimulatorError) as err:self.sim.send(self.sid,p["wire"],"insufficient_funds")
        self.assertEqual(err.exception.code,"ISO8583_INSUFFICIENT_FUNDS_OPERATION")
        self.assertEqual(self.sim.snapshot(),before)
        self.assertEqual(self.send("0200",card="DEMO-EXPIRED",scenario="insufficient_funds")["responseCode"],"54")
        self.send("0800",network="002")
        self.assertEqual(self.send("0200",scenario="insufficient_funds")["responseCode"],"91")

    def test_network_sign_off_echo_sign_on(self):
        off=self.send('0800',network='002')
        self.assertEqual(off['response']['mti'],'0810')
        self.assertEqual(off['response']['secondaryBitmap'],'0400000000000000')
        self.assertEqual(off['responseCode'],'00')
        self.assertFalse(self.sim.snapshot()['networkOnline'])
        self.assertEqual(self.send()['responseCode'],'91')
        self.assertEqual(self.send('0800',network='301')['responseCode'],'91')
        on=self.send('0800',network='001')
        self.assertEqual(on['responseCode'],'00')
        self.assertTrue(self.sim.snapshot()['networkOnline'])
        self.assertEqual(self.send('0800',network='301')['responseCode'],'00')
        self.assertEqual(self.send()['responseCode'],'00')

    def test_replay_does_not_apply_again_and_reports_current_session(self):
        p=self.prepare('0200')
        original=self.sim.send(self.sid,p['wire'])
        self.send(amount='50')
        replay=self.sim.send(self.sid,p['wire'])
        self.assertTrue(replay['replayed'])
        self.assertEqual(replay['response'],original['response'])
        self.assertEqual(replay['after'],original['after'])
        self.assertEqual(replay['session']['processedCount'],2)
        self.assertEqual(self.card()['posted'],'400.00')
        self.assertEqual(self.card()['available'],'350.00')

    def test_replay_declined_does_not_redecide(self):
        p=self.prepare()
        a=self.sim.send(self.sid,p['wire'],'issuer_unavailable')
        b=self.sim.send(self.sid,p['wire'],'issuer_unavailable')
        self.assertTrue(b['replayed'])
        self.assertEqual(a['response'],b['response'])
        self.assertEqual(self.card()['available'],'500.00')

    def test_conflict_amount_scenario_or_mti(self):
        p=self.prepare()
        self.sim.send(self.sid,p['wire'])
        altered=deepcopy(p['fields']);altered['4']='000000000001'
        for wire,scenario in [(codec.encode('0100',altered)['wire'],'normal'),
                              (p['wire'],'general_decline'),
                              (codec.encode('0200',p['fields'])['wire'],'normal')]:
            with self.assertRaises(SimulatorError) as err:
                self.sim.send(self.sid,wire,scenario)
            self.assertEqual(err.exception.code,'ISO8583_SIMULATOR_CONFLICT')
        self.assertEqual(self.card()['reserved'],'100.00')

    def test_concurrent_replay_once(self):
        w=self.prepare('0200')['wire']
        with ThreadPoolExecutor(max_workers=8) as pool:
            rs=list(pool.map(lambda _:self.sim.send(self.sid,w),range(16)))
        self.assertEqual(sum(not r['replayed'] for r in rs),1)
        self.assertEqual(self.card()['posted'],'400.00')

    def test_concurrent_distinct_operations_cannot_overspend(self):
        wires=[self.prepare('0200',amount='300')['wire'] for _ in range(2)]
        with ThreadPoolExecutor(max_workers=2) as pool:
            rs=list(pool.map(lambda w:self.sim.send(self.sid,w),wires))
        self.assertEqual(sorted(r['responseCode'] for r in rs),['00','51'])
        self.assertEqual(self.card()['posted'],'200.00')

    def test_reset_and_stale_session(self):
        p=self.prepare()
        self.sim.send(self.sid,p['wire'])
        new=self.sim.reset(self.sid)
        self.assertNotEqual(new['sessionId'],self.sid)
        self.assertEqual(self.card()['reserved'],'0.00')
        for action,args in [(self.sim.send,(self.sid,p['wire'])),(self.sim.reset,(self.sid,)),
                            (self.sim.prepare,(self.sid,'0100','DEMO-ACTIVE','1'))]:
            with self.assertRaises(SimulatorError) as err: action(*args)
            self.assertEqual(err.exception.code,'ISO8583_SESSION_CHANGED')

    def test_capacity_fails_closed_but_allows_replay(self):
        p=self.prepare()
        with patch('app.services.iso8583_simulator.MAX_REQUESTS',1):
            self.sim.send(self.sid,p['wire'])
            self.assertTrue(self.sim.send(self.sid,p['wire'])['replayed'])
            with self.assertRaises(SimulatorError): self.prepare()
            altered=codec.example('0100')
            altered['fields']['37']='DEMO99999999'
            with self.assertRaises(SimulatorError):
                self.sim.send(self.sid,codec.encode(**altered)['wire'])

    def test_parse_amount_exact_and_invalid(self):
        for text,minor in [('1',100),('0,01',1),('25.5',2550),('25.50',2550),('9999999999.99',999999999999)]:
            self.assertEqual(parse_amount(text),minor)
        for text in ['0','0.00','-1','1e2','1.001','1,000','NaN',' 1','+1','10000000000.00',1]:
            with self.assertRaises(SimulatorError): parse_amount(text)

    def test_invalid_wire_or_mti_no_state_change(self):
        before=self.sim.snapshot()
        with self.assertRaises(codec.CodecError): self.sim.send(self.sid,'not a valid wire')
        with self.assertRaises(SimulatorError) as err:
            self.sim.send(self.sid,codec.encode(**codec.example('0410'))['wire'])
        self.assertEqual(err.exception.code,'ISO8583_SIMULATOR_MTI')
        self.assertEqual(before,self.sim.snapshot())

    def test_pans_closed_allowlist(self):
        self.assertEqual(len(set(codec.DEMO_PANS)),5)
        for pan in codec.DEMO_PANS:
            s=sum(int(c) if i%2 else (int(c)*2 if int(c)<5 else int(c)*2-9) for i,c in enumerate(pan))
            self.assertNotEqual(s%10,0)
            p=codec.example('0100');p['fields']['2']=pan
            self.assertEqual(codec.decode(codec.encode(**p)['wire'])['fields']['2'],pan)
        p=codec.example('0100');p['fields']['2']='9999990000000006'
        with self.assertRaises(codec.CodecError): codec.encode(**p)

    def test_response_encoding_error_atomic(self):
        p=self.prepare()
        before=self.sim.snapshot()
        with patch.object(codec,'encode',side_effect=RuntimeError('test error')):
            with self.assertRaises(RuntimeError): self.sim.send(self.sid,p['wire'])
        self.assertEqual(before,self.sim.snapshot())

class SimulatorApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=TemporaryDirectory()
        self.db=Database(Path(self.tmp.name)/'test.db')
        self.sim=PersistentISO8583Simulator(self.db)
        self.patches=[patch.object(main,'database',self.db),patch.object(main,'iso8583_simulator',self.sim)]
        for p in self.patches:p.start()
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url='http://localhost')
        self.url='/api/iso8583/simulator';self.sid=self.sim.snapshot()['sessionId']

    async def asyncTearDown(self):
        await self.client.aclose()
        for p in reversed(self.patches):p.stop()
        self.tmp.cleanup()

    async def prepare(self, **kw):
        payload={'sessionId':self.sid,'mti':'0100','cardId':'DEMO-ACTIVE','amount':'100.00'}|kw
        r=await self.client.post(self.url+'/prepare',json=payload)
        self.assertEqual(r.status_code,200,r.text)
        return {'sessionId':self.sid,'wire':r.json()['request']['wire'],'scenario':'normal'}

    async def test_roundtrip_and_audit_only(self):
        before=self.db.overview()
        state=(await self.client.get(self.url)).json()
        self.assertEqual(state['persistence'],'SQLITE')
        p=await self.prepare()
        a=await self.client.post(self.url+'/send',json=p);self.assertEqual(a.status_code,200)
        self.assertEqual(a.json()['responseCode'],'00')
        self.assertEqual(a.json()['after']['available'],'400.00')
        b=await self.client.post(self.url+'/send',json=p);self.assertTrue(b.json()['replayed'])
        after=self.db.overview()
        for key in ('accounts','recentNexoPayments','recentIsoFlows'):self.assertEqual(before[key],after[key])
        counts=before['counts'].copy();counts['audit_events']+=3;counts['iso8583_transactions']+=1;counts['iso8583_operations']+=1
        self.assertEqual(counts,after['counts'])
        self.assertIn('DECISION_00',str(after['recentAuditEvents']))
        self.assertNotIn(codec.DEMO_PAN,str(after['recentAuditEvents']))

    async def test_approval_distinct_from_http_success(self):
        p=await self.prepare(cardId='DEMO-LOW')
        r=await self.client.post(self.url+'/send',json=p)
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.json()['responseCode'],'51')

    async def test_reset_confirm_and_session_conflict(self):
        p=await self.prepare()
        for confirm in [False,1,'true']:
            r=await self.client.post(self.url+'/reset',json={'sessionId':self.sid,'confirm':confirm})
            self.assertEqual(r.status_code,400)
        r=await self.client.post(self.url+'/reset',json={'sessionId':self.sid,'confirm':True})
        self.assertEqual(r.status_code,200)
        r=await self.client.post(self.url+'/send',json=p)
        self.assertEqual(r.status_code,409)
        self.assertEqual(r.json()['code'],'ISO8583_SESSION_CHANGED')

    async def test_reject_unsafe_wire_and_invalid_envelope(self):
        payload=codec.example('0100')
        valid=codec.encode(**payload)['wire']
        unsafe=valid.replace(codec.DEMO_PAN,'1111111111111111')
        r=await self.client.post(self.url+'/send',json={'sessionId':self.sid,'wire':unsafe})
        self.assertEqual(r.status_code,400)
        self.assertNotIn('1111111111111111',r.text)
        self.assertNotIn('1111111111111111',str(self.db.overview()))
        r=await self.client.post(self.url+'/prepare',json={'sessionId':self.sid,'mti':'0100','cardId':'DEMO-ACTIVE','amount':100})
        self.assertEqual(r.status_code,400)

    async def test_duplicate_keys_and_invalid_media_type(self):
        r=await self.client.post(self.url+'/send',content='{"sessionId":"x","wire":"x","wire":"y"}',headers={'content-type':'application/json'})
        self.assertEqual(r.status_code,400);self.assertEqual(r.json()['code'],'INVALID_JSON')
        r=await self.client.post(self.url+'/prepare',content='x')
        self.assertEqual(r.status_code,415)

    async def test_openapi_and_cross_origin_guard(self):
        doc=(await self.client.get('/openapi.json')).json()
        for action in ['prepare','send','reset']:
            self.assertIn('requestBody',doc['paths'][self.url+'/'+action]['post'])
        r=await self.client.post(self.url+'/reset',headers={'Origin':'https://example.org'},json={'sessionId':self.sid,'confirm':True})
        self.assertEqual(r.status_code,403)
        self.assertEqual(self.sim.snapshot()['sessionId'],self.sid)
