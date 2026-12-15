"""Offline regression tests for temu-bhy-waybill-download. No real TEMU request, buy, or shipping."""
import asyncio, contextlib, hashlib, io, json, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
HERE = Path(__file__).resolve().parent
NS = {'__file__': str(HERE.parent / 'scripts/bhy_waybill.py'), '__name__': 'waybill_under_test'}
exec(compile((HERE.parent / 'scripts/bhy_waybill.py').read_text(encoding='utf-8'), NS['__file__'], 'exec'), NS)
W = type('Waybill', (), NS)
PO = 'PO-211-13692537390711619'; TRACK = '1Z22X54JYW97414417'; PK = 'PK-1463210790092933163'


def pdf():
    import pymupdf
    d = pymupdf.open(); p = d.new_page(width=288, height=432); p.insert_text((20, 30), TRACK); b = d.tobytes(); d.close(); return b


def item(**extra):
    i = {'po': PO, 'all_orders': [PO], 'package_sn': PK, 'tracking': TRACK, 'company': 'UPS', 'label_status': 1, 'has_sent_package': False}
    i.update(extra); return i


def body(raw=None, **extra):
    label = {'package_sn': PK, 'tracking_number': TRACK, 'ship_company_name': 'UPS', 'parent_order_sn_list': [PO], 'shipping_label_url': 'https://agentseller-us.temu.com/pkg-label-u/abc/1234.pdf?signASM=redacted'}
    label.update(extra)
    return {'success': True, 'error_code': 0, 'result': {'shipping_label_info_list': [label], 'order_label_list': [{'package_sn': PK, 'tracking_number': TRACK}]}}


class OfflineWaybill(unittest.TestCase):
    def test_parse_orders_supports_newlines_spaces_commas_and_dedup(self):
        self.assertEqual(W.parse_orders(PO + ',\n' + PO + '  PO-211-10679902577270055'), [PO, 'PO-211-10679902577270055'])
        for bad in ('PO-211', '211-21875958697591480', 'PK-1463210790092933163', '', 'PO-211-1;calc'):
            with self.subTest(bad=bad), self.assertRaises(ValueError): W.parse_orders(bad)

    def test_default_is_no_transfer_and_version_exists(self):
        args = W.build_cli().parse_args(['--orders-inline', PO]); self.assertFalse(args.confirm)
        with self.assertRaises(SystemExit) as ec, contextlib.redirect_stdout(io.StringIO()): W.build_cli().parse_args(['--version'])
        self.assertEqual(ec.exception.code, 0)
        self.assertTrue((HERE.parent / 'SKILL.md').read_text(encoding='utf-8').startswith('---\nname: temu-bhy-waybill-download\ndescription:'))

    def test_plan_accepts_ready_orders_and_skips_unbought_sent(self):
        now = W.records_from_query({'success': True, 'error_code': 0, 'result': {'package_info_result_list': [{'package_sn': PK, 'tracking_number': TRACK, 'shipping_company_name': 'UPS', 'shipping_label_status': 1, 'has_sent_package': False, 'order_send_info_list': [{'parent_order_sn': PO, 'quantity': 1}]}]}})
        self.assertEqual(W.plan_only([PO], now)['packages'], 1)
        self.assertEqual(W.plan_only([PO], [])['skipped'][0]['po'], PO)
        self.assertEqual(W.plan_only([PO], [item(label_status=0)])['skipped'][0]['po'], PO)
        self.assertEqual(W.plan_only([PO], [item(has_sent_package=True)])['skipped'][0]['po'], PO)

    def test_duplicate_or_conflicting_packages_raise(self):
        with self.assertRaises(W.WaybillError): W.plan_only([PO], [item(), item()])
        with self.assertRaises(W.WaybillError): W.plan_only([PO], [item(company='SwiftX')])
        together = {'success': True, 'error_code': 0, 'result': {'package_info_result_list': [{'package_sn': PK, 'tracking_number': TRACK, 'shipping_company_name': 'UPS', 'shipping_label_status': 1, 'order_send_info_list': [{'parent_order_sn': PO}, {'parent_order_sn': 'PO-211-10679902577270055'}]}]}}
        with self.assertRaises(W.WaybillError): W.records_from_query(together, [PO, 'PO-211-10679902577270055'])
        self.assertEqual(len(W.records_from_query(together, [PO])), 1)

    def test_pdf_valid_and_rejects_html_or_multipage(self):
        b = pdf(); inf = W.pdf_info(b); self.assertEqual(inf['pages'], 1); self.assertIn(TRACK, inf['text'])
        for bad in (b'<html>login</html>', b'%PDF-1.6\n%%EOF\n', b):
            with self.assertRaises(W.WaybillError):
                if bad is b:
                    import pymupdf
                    ff = pymupdf.open();ff.new_page();ff.new_page();raw = ff.tobytes();ff.close()
                    W.pdf_info(raw)
                else: W.pdf_info(bad)

    def test_download_url_whitelist_and_pdf_transform(self):
        p = 'https://agentseller-us.temu.com/pkg-label-u/ab12/1234-12.png?signASM=abc'
        norm = W.normalize_pdf_url(p)
        from urllib.parse import urlsplit, parse_qs
        u = urlsplit(norm); self.assertEqual(u.path, '/pkg-label-u/ab12/1234-12.png'); self.assertEqual(parse_qs(u.query)['imageMogr2'], ['format/pdf']); self.assertEqual(parse_qs(u.query)['signASM'], ['abc'])
        for p in ['http://agentseller-us.temu.com/pkg-label-u/ab12/1234.pdf', 'https://evil.invalid/pkg-label-u/ab12/1234.pdf', 'https://agentseller-us.temu.com/other/1234.pdf', 'https://agentseller-us.temu.com/pkg-label-u/../../secret.pdf']:
            with self.subTest(p=p), self.assertRaises(W.WaybillError): W.normalize_pdf_url(p)

    def test_verify_same_package_and_order(self):
        b=pdf();url,info = W.verify_download_payload(body(),item(),b);self.assertIn('1234.pdf',url)
        for change in ({'package_sn':'PK-000'},{'tracking_number':'1Z22X54JYW97093916'},{'parent_order_sn_list':['PO-211-10679902577270055']}):
            with self.subTest(change=change), self.assertRaises(W.WaybillError): W.verify_download_payload(body(**change),item(),b)
        mismatch = body();mismatch['success']=False;mismatch['error_code']=80007
        with self.assertRaises(W.WaybillError): W.verify_download_payload(mismatch,item(),b)
        old = body(parent_order_sn_list=None); W.verify_download_payload(old,item(),b)

    def test_new_merged_return_and_png_transform(self):
        b=pdf();url = 'https://agentseller-us.temu.com/pkg-label-u/1/2.png?signASM=abc';payload=body(parent_order_sn_list=[PO]);payload['result']['shipping_label_info_list'][0]['shipping_label_url']=url
        u,info=W.verify_download_payload(payload,item(),b);self.assertIn('imageMogr2=format%2Fpdf',u)
        payload['result']['shipping_label_info_list'][0]['shipping_label_url']=None;payload['result']['merged_shipping_label_url']=url
        self.assertIn('2.png',W.verify_download_payload(payload,item(),b)[0])
        payload['result']['merged_shipping_label_url']='https://evil.invalid/pkg-label-u/1/2.pdf'
        with self.assertRaises(W.WaybillError): W.verify_download_payload(payload,item(),b)

    def test_archive_not_overwrite_no_temporary_left(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td); initial=pdf();dest=p/(PO+'-'+TRACK+'.pdf');dest.write_bytes(initial)
            r=W.archive_pdf(p,item(),pdf());self.assertEqual(r['status'],'exists');self.assertEqual(dest.read_bytes(),initial)
            dest.unlink();r=W.archive_pdf(p,item(),pdf());self.assertEqual(r['status'],'saved');self.assertEqual(len(list(p.iterdir())),1)
            self.assertEqual(hashlib.sha256(dest.read_bytes()).hexdigest(),r['sha256'])

    def test_fetch_has_no_transport_or_confirmation_rpc_and_uses_received_url(self):
        calls=[]
        class S:
            async def ensure_login(self): pass
            async def evaluate(self,js,arg=None):
                self.js=js
                if arg and isinstance(arg,dict) and 'package_sn_list' in arg:
                    calls.append(arg)
                    return {'status':200,'text':json.dumps(body())}
                self.urls=arg;return {'status':200,'type':'application/pdf','bytes':len(pdf()),'b64':__import__('base64').b64encode(pdf()).decode('ascii')}
        s=S();raw,info,url=asyncio.run(W.fetch_verified_label(s,item()));self.assertTrue(raw.startswith(b'%PDF-'));self.assertEqual(calls,[{'package_sn_list':[PK],'batch_event_type':2,'pdf_format':True}]);self.assertIn('/pkg-label-u/abc/',url)

    def test_80007_will_not_silently_retry(self):
        calls=[]
        class S:
            async def ensure_login(self):pass
            async def evaluate(self,js,arg=None):calls.append(arg);return {'status':200,'text':json.dumps({'success':False,'error_code':80007,'error_msg':'部分面单不符合打印规则，请返回重新勾选'})}
        with self.assertRaises(W.WaybillError): asyncio.run(W.fetch_verified_label(S(),item()))
        self.assertEqual(len(calls),1)

    def test_no_real_print_purchase_or_auth_sideeffects_in_product(self):
        import ast
        path=HERE.parent/'scripts'/'bhy_waybill.py';source=path.read_text(encoding='utf-8');tree=ast.parse(source)
        endpoints=set();calls=set()
        for node in ast.walk(tree):
            if isinstance(node,ast.Call):
                name=ast.unparse(node.func)
                calls.add(name)
                for arg in ast.walk(node):
                    if isinstance(arg,ast.Constant) and isinstance(arg.value,str):
                        for rpc in ('/batch_send','/batch_confirm_send_package','batch_query_shipping_provider','reservation/query_avail_reserve_period'):
                            if rpc in arg.value:endpoints.add(rpc)
        self.assertFalse(endpoints,endpoints)
        for prohibited in ('os.startfile','os.system','subprocess.run'):
            self.assertNotIn(prohibited,calls)
        self.assertIn('/mms/eagle/package/batch_print_shipping_label',source)

    def test_login_requires_matching_storeid_and_page(self):
        self.assertFalse(W._has_auth([{'name':'seller_temp'},{'name':'mallid','value':'other'}], W.STORE_ID))
        self.assertTrue(W._has_auth([{'name':'seller_temp'},{'name':'mallid','value':W.STORE_ID}], W.STORE_ID))

    def test_retry_ui_flow_only_after_80007_with_exact_selected_scope(self):
        b=pdf(); import base64
        class Button:
            async def wait_for(self,**kw): return True
            async def click(self,**kw): return None
        class Locator:
            async def click(self,**kw): return None
        class Expect:
            async def __aenter__(self): return self
            async def __aexit__(self,*exc): return False
            @property
            async def value(self):
                class R:
                    status=200
                    async def text(self): return json.dumps(body(parent_order_sn_list=None))
                return R()
        class Page:
            def get_by_text(self,name,exact=False): return Locator()
            def get_by_role(self,role,name='',exact=False):
                self.last_button=name
                return Button()
            def expect_response(self,fn,timeout=0): return Expect()
        class Session:
            page=Page()
            async def ensure_login(self): pass
            async def evaluate(self,js,arg=None):
                if arg and 'package_sn_list' in arg:return {'status':200,'text':json.dumps({'success':False,'error_code':80007})}
                return {'status':200,'bytes':len(b),'b64':base64.b64encode(b).decode('ascii')}
        session=Session()
        raw,info,url=asyncio.run(W.fetch_verified_label(session,item(),retry_80007=True))
        self.assertEqual(len(raw),len(b)); self.assertIn('/pkg-label-u/abc/',url)
        self.assertEqual(session.page.last_button,'确认下载')

    def test_async_cli_dry_run_never_calls_download(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            plan=Path(td)/'plan.json';out=Path(td)/'out'
            data=item();data['company']='UPS';data['label_status']=1
            plan.write_text(json.dumps({'store_id':W.STORE_ID,'orders':[PO],'records':[data],'port':1}),encoding='utf-8')
            called=[]
            async def forbidden(*a,**k):called.append(a);raise AssertionError('dry run must not download')
            orig=W.fetch_verified_label
            try:
                W.fetch_verified_label=forbidden
                args=W.build_cli().parse_args(['--orders-inline',PO,'--saved',str(plan),'--output',str(out)])
                with contextlib.redirect_stdout(io.StringIO()) as buf: rc=asyncio.run(W.async_cli(args))
                self.assertEqual(rc,0);self.assertEqual(called,[]);self.assertFalse(out.exists());self.assertEqual(json.loads(buf.getvalue())['mode'],'dry-run')
            finally:W.fetch_verified_label=orig

if __name__ == '__main__': unittest.main()
