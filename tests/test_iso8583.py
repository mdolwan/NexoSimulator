"""Private ASCII profile: independent fixtures, rejection, API and regression."""
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import httpx
from tests import _db_env
import main
from app.services import iso8583_codec as c
from app.storage import Database

class CodecTests(unittest.TestCase):
    def reject(self, code, fn, *args, field=None):
        with self.assertRaises(c.CodecError) as ctx:
            fn(*args)
        self.assertEqual(ctx.exception.code, code)
        if field is not None:
            self.assertEqual(ctx.exception.field,field)

    def test_all_ten_types_round_trip(self):
        self.assertEqual(set(c.MTIS),{'0100','0110','0200','0210','0400','0410','0420','0430','0800','0810'})
        for mti in c.MTIS:
            with self.subTest(mti=mti):
                result=c.encode(**c.example(mti))
                self.assertEqual(result,c.decode(result['wire']))
                self.assertEqual(result['byteLength'],len(result['wire'].encode('ascii')))
                self.assertEqual(result['fields'],c.example(mti)['fields'])

    def test_primary_independent_fixture(self):
        result=c.encode(**c.example('0100'))
        self.assertEqual(result['primaryBitmap'],'7220000108818000')
        self.assertIsNone(result['secondaryBitmap'])
        self.assertEqual(result['activeFields'],[2,3,4,7,11,32,37,41,48,49])
        expected=('0100'+'7220000108818000'+'16'+'9999990000000001'+'000000'
                  +'000000010000'+'1230143000'+'000001'+'01'+'1'+'DEMO00000001'
                  +'DEMO0001'+'013'+'DEMO-PURCHASE'+'978')
        self.assertEqual(result['wire'],expected)
        self.assertEqual(c.decode(expected)['fields'],c.example('0100')['fields'])

    def test_secondary_independent_fixture(self):
        expected='0800'+'8220000000000000'+'0400000000000000'+'1230143000'+'000001'+'301'
        result=c.decode(expected)
        self.assertEqual(result['primaryBitmap'],'8220000000000000')
        self.assertEqual(result['secondaryBitmap'],'0400000000000000')
        self.assertEqual(result['activeFields'],[7,11,70])
        self.assertEqual(result,c.encode(**c.example('0800')))

    def test_canonical_field_order(self):
        payload=c.example('0100')
        expected=c.encode(**payload)
        payload['fields']=dict(reversed(list(payload['fields'].items())))
        self.assertEqual(c.encode(**payload),expected)

    def test_invalid_mti(self):
        self.reject('ISO8583_INVALID_MTI',c.encode,'9999',{})

    def test_invalid_fields(self):
        self.reject('ISO8583_INVALID_FIELDS',c.encode,'0100',[])
        for key in ('1','02','65','129','54','52','abc'):
            p=c.example('0100');p['fields'][key]='1'
            self.reject('ISO8583_UNKNOWN_FIELD',c.encode,p['mti'],p['fields'])

    def test_structure_wrong_type_and_length(self):
        for v in (10000,'10000','00000001000X','０００００００１００００'):
            p=c.example('0100');p['fields']['4']=v
            self.reject('ISO8583_FIELD_FORMAT',c.encode,p['mti'],p['fields'],field=4)

    def test_required_and_forbidden(self):
        p=c.example('0100');del p['fields']['4']
        self.reject('ISO8583_REQUIRED_FIELD',c.encode,p['mti'],p['fields'],field=4)
        p=c.example('0800');p['fields']['4']='000000010000'
        self.reject('ISO8583_FIELD_NOT_ALLOWED',c.encode,p['mti'],p['fields'],field=4)

    def test_usage_rules(self):
        for mti,number,value,code in [
            ('0100','4','000000000000','INVALID_AMOUNT'),
            ('0100','49','000','INVALID_CURRENCY'),
            ('0100','3','123456','INVALID_PROCESSING_CODE'),
            ('0100','7','0230143000','INVALID_TIMESTAMP'),
            ('0100','7','1230253000','INVALID_TIMESTAMP'),
            ('0100','2','1111111111111111','DEMO_VALUE_ONLY'),
            ('0100','41','SECRET01','DEMO_VALUE_ONLY'),
            ('0100','48','UNSAFE','DEMO_VALUE_ONLY'),
            ('0110','39','99','INVALID_RESPONSE_CODE'),
            ('0800','70','999','INVALID_NETWORK_CODE'),
            ('0400','90','0'*42,'INVALID_ORIGINAL_DATA'),
        ]:
            with self.subTest(mti=mti,field=number,value=value):
                p=c.example(mti);p['fields'][number]=value
                self.reject('ISO8583_'+code,c.encode,mti,p['fields'],field=int(number))

    def test_responses_conditional_auth(self):
        p=c.example('0110');del p['fields']['38']
        self.reject('ISO8583_INVALID_AUTH_CODE',c.encode,p['mti'],p['fields'],field=38)
        p['fields']['39']='51'
        self.assertEqual(c.encode(**p)['fields']['39'],'51')
        p['fields']['38']='D00001'
        self.reject('ISO8583_INVALID_AUTH_CODE',c.encode,p['mti'],p['fields'],field=38)

    def test_truncated_and_trailing(self):
        wire=c.encode(**c.example('0100'))['wire']
        for w in ('0100',wire[:-1],wire[:21],wire[:37]):
            self.reject('ISO8583_TRUNCATED',c.decode,w)
        self.reject('ISO8583_TRAILING_DATA',c.decode,wire+'0')
        self.reject('ISO8583_WIRE_FORMAT',c.decode,wire.lower())
        self.reject('ISO8583_WIRE_FORMAT',c.decode,'A'*2049)

    def test_bad_variable_prefix(self):
        wire=c.encode(**c.example('0100'))['wire']
        for prefix in ('AA','00','20'):
            self.reject('ISO8583_FIELD_FORMAT',c.decode,wire[:20]+prefix+wire[22:],field=2)
        idx=wire.index('013DEMO-PURCHASE')
        self.reject('ISO8583_FIELD_FORMAT',c.decode,wire[:idx]+'041'+wire[idx+3:],field=48)

    def test_unknown_bitmap_bits(self):
        self.reject('ISO8583_UNKNOWN_FIELD',c.decode,'0100'+'0000000000000001')
        self.reject('ISO8583_UNKNOWN_FIELD',c.decode,'0800'+'8000000000000000'+'8000000000000000')
        self.reject('ISO8583_BITMAP_NONCANONICAL',c.decode,'0800'+'8000000000000000'+'0'*16)

    def test_decode_usage_not_only_structure(self):
        wire=c.encode(**c.example('0100'))['wire']
        self.reject('ISO8583_INVALID_AMOUNT',c.decode,wire[:44]+'0'*12+wire[56:],field=4)

class ApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=TemporaryDirectory()
        self.db=Database(Path(self.tmp.name)/'test.db')
        self.patch=patch.object(main,'database',self.db); self.patch.start()
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url='http://localhost')

    async def asyncTearDown(self):
        await self.client.aclose();self.patch.stop();self.tmp.cleanup()

    async def test_profile_and_openapi(self):
        r=await self.client.get('/api/iso8583/profile')
        self.assertEqual(r.status_code,200)
        self.assertEqual(len(r.json()['mtis']),10)
        self.assertEqual(len(r.json()['fields']),16)
        self.assertTrue(r.json()['simulation'])
        schema=(await self.client.get('/openapi.json')).json()
        for action in ('encode','decode'):
            op=schema['paths']['/api/iso8583/'+action]['post']
            self.assertIn('example',op['requestBody']['content']['application/json'])

    async def test_api_roundtrip_and_persistence_isolation(self):
        before=self.db.overview()
        r=await self.client.post('/api/iso8583/encode',json=c.example('0200'))
        self.assertEqual(r.status_code,200,r.text)
        data=r.json();self.assertEqual(data['validation'],{'structure':'PASS','usage':'PASS'})
        d=await self.client.post('/api/iso8583/decode',json={'wire':data['wire']})
        self.assertEqual(d.status_code,200,d.text)
        self.assertEqual(d.json()['fields'],data['fields'])
        after=self.db.overview()
        self.assertEqual(before['accounts'],after['accounts'])
        self.assertEqual(before['recentNexoPayments'],after['recentNexoPayments'])
        self.assertEqual(before['recentIsoFlows'],after['recentIsoFlows'])
        expected=before['counts'].copy();expected['audit_events']+=2
        self.assertEqual(after['counts'],expected)

    async def test_no_invalid_payload_echo(self):
        p=c.example('0100');p['fields']['2']='1111111111111111'
        r=await self.client.post('/api/iso8583/encode',json=p)
        self.assertEqual(r.status_code,400)
        self.assertEqual(r.json()['code'],'ISO8583_DEMO_VALUE_ONLY')
        self.assertEqual(r.json()['errors'],[{'stage':'usage','field':2}])
        self.assertNotIn(p['fields']['2'],r.text)
        self.assertNotIn(p['fields']['2'],str(self.db.overview()))

    async def test_duplicate_keys(self):
        r=await self.client.post('/api/iso8583/encode',content='{"mti":"0100","fields":{"2":"1","2":"2"}}',headers={'content-type':'application/json'})
        self.assertEqual(r.status_code,400)
        self.assertEqual(r.json()['code'],'INVALID_JSON')

    async def test_envelope_validation(self):
        for body in ({'mti':'0100','fields':{'4':100}}, {'mti':'0100','fields':{},'secret':'NOT_RETURNED'}):
            r=await self.client.post('/api/iso8583/encode',json=body)
            self.assertEqual(r.status_code,400)
            self.assertNotIn('NOT_RETURNED',r.text)

    async def test_media_type_and_size(self):
        r=await self.client.post('/api/iso8583/decode',content='0800')
        self.assertEqual(r.status_code,415)
        r=await self.client.post('/api/iso8583/decode',json={'wire':'0'*2049})
        self.assertEqual(r.status_code,400)

if __name__=='__main__':
    unittest.main()
