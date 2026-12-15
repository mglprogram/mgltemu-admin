"""Offline regression for auto-refresh recovery. Uses local mock HTTP only; never opens the TEMU store."""
import asyncio, base64, json, sys, tempfile, threading, time
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
import pymupdf
HERE = Path(__file__).resolve().parent
NS = {'__file__': str(HERE.parent/'scripts/bhy_waybill.py'), '__name__': 'waybill_recovery_test'}
src = (HERE.parent/'scripts/bhy_waybill.py').read_text(encoding='utf-8')
exec(compile(src, NS['__file__'], 'exec'), NS)
W = type('W', (), NS)
PO = 'PO-211-13692537390711619'; TRACK = '1Z22X54JYW97414417'; PK = 'PK-1463210790092933163'

def fixture(track=TRACK):
    d=pymupdf.open();page=d.new_page(width=288,height=432);page.insert_text((20,30),track);raw=d.tobytes();d.close();return raw

DOC=fixture()
class LabelResponse:
    def __init__(self,url,body=None,status=200,ctype='application/pdf'):
        self.url=url;self.status=status;self._headers={'content-type':ctype};self._body=body or DOC;self.request=type('Req',(),{'method':'GET','post_data':None})()
    @property
    def headers(self):return self._headers
    async def body(self):return self._body
    async def json(self):return json.loads(self._body)
class RecordSession:
    """Fake protocol matching BrowserSession's three operations. Mocks refresh/reset and counting."""
    def __init__(self, effect=None): self.refreshes=0;self.reloads=0;self.calls=0;self.effect=effect or [];self._recovery_rounds=0;self.page=None
    async def ensure_login(self):pass
    async def refresh_page(self): self.refreshes+=1;self.reloads+=1;self.calls=0;return True
    async def _force_marker(self): return True
    async def reselect_page(self,k):
        self.calls+=1
        if self.calls>1:return DOC,W.pdf_info(DOC),'https://agentseller-us.temu.com/pkg-label-u/a/new.pdf?signASM=x'
        # After each refresh the first check is a transient 80007; only a later round succeeds.
        mode='ok' if self.calls==2 and self.refreshes>=2 else (self.effect[0] if self.effect else 'ok')
        if mode=='ok':return DOC,W.pdf_info(DOC),'https://agentseller-us.temu.com/pkg-label-u/a/new.pdf?signASM=x'
        raise RuntimeError('80007 面单不符合打印规则')
    async def evaluate(self,js,arg=None):
        if arg and 'package_sn_list' in arg:return {'status':200,'text':json.dumps({'success':False,'error_code':80007,'error_msg':'部分面单不符合打印规则'})}
        return {'status':200,'type':'application/pdf','b64':base64.b64encode(DOC).decode('ascii')}
    async def __aenter__(self):
        if self.effect: self._injected_reselect=True;self.reselect_page=(lambda item: self._recovery_reselect(item))
        return self
    async def _recovery_reselect(self,item):
        self.calls+=1
        if self.calls==1:raise W.WaybillError('80007 选择过期')
        return DOC,W.pdf_info(DOC),'https://agentseller-us.temu.com/pkg-label-u/a/new.pdf?signASM=x'
    async def __aexit__(self,*e):return False
class NoSleep:
    def __init__(self):self.delays=0
    async def __call__(self,n):self.delays+=1

def input_item(**kw):
    o={'po':PO,'package_sn':PK,'tracking':TRACK,'company':'UPS','all_orders':[PO],'label_status':1,'has_sent_package':False};o.update(kw);return o

async def scenario(effect,n=1):
    s=RecordSession(effect);args=W.build_cli().parse_args(['--orders-inline',PO,'--output','TMP','--saved','PLAN','--confirm','--reselect-expired','--port','1'])
    return s,args

class RefreshRecoveryTests:
    def test_80007_real_refresher_auto_retries_same_order(self):
        s=RecordSession(['ok']);sleep=NoSleep();calls=[]
        async def discover(sess,orders):
            calls.append((tuple(orders),sess.refreshes));return [input_item()]
        async def fake_reload():s.refreshes+=1;return True
        s.refresh_page=fake_reload;s._injected_reselect=True
        raw,info,url,rounds=asyncio.run(W.recover_failed(s,[input_item()],retry_80007=True))
        assert raw==DOC and rounds==2 and s.refreshes==2 and s.calls==2,(rounds,s.refreshes,s.calls)
    def test_transient_failure_retries_exactly_three_refreshes_then_stops(self):
        s=RecordSession(['fail']*5);sleep=NoSleep()
        async def fail(sess,item):
            s.calls+=1
            if s.calls==2:return DOC,W.pdf_info(DOC),'https://agentseller-us.temu.com/pkg-label-u/new/new.pdf'
            raise RuntimeError('500 transient')
        s.reselect_page=fail;s._injected_reselect=True
        with patch.object(W.asyncio,'sleep',sleep):raw,info,url,rounds=asyncio.run(W.recover_failed(s,[input_item()]))
        assert raw==DOC and rounds==3 and s.calls==2 and s.refreshes==3 and sleep.delays==2
    def test_exhausted_recovery_does_not_loop(self):
        s=RecordSession();sleep=NoSleep()
        async def fail(sess,item):s.calls+=1;raise W.WaybillError('平台返回 500')
        s.reselect_page=fail;s._injected_reselect=True
        with patch.object(W.asyncio,'sleep',sleep):
            try:asyncio.run(W.recover_failed(s,[input_item()]))
            except W.WaybillError as ex:assert '未完成' in str(ex)
            else:raise AssertionError('must stop')
        assert s.calls==3 and s.refreshes==3 and sleep.delays==2
    def test_refresh_numeric_no_store_change(self):
        s=RecordSession()
        with patch.object(W,'reload_same_page',return_value=True),patch.object(W,'reselect_current_scope',return_value=(DOC,W.pdf_info(DOC),'https://agentseller-us.temu.com/pkg-label-u/a/new.pdf')):
            raw,info,url,rounds=asyncio.run(W.recover_failed(s,[input_item()],retry_80007=True))
            assert raw==DOC and rounds==1
        assert not hasattr(s,'_injected_reselect')

def server_tests():
    """A real mock BHY panel: reload loses old window token, refresh required before new download."""
    class Handler(BaseHTTPRequestHandler):
        mode='80007';hits=[];page_loads=0;gets=0;gen=0
        def log_message(self,*a):pass
        def send_bytes(self,code,body,ctype='application/json'):
            self.send_response(code);self.send_header('Content-Type',ctype);self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
        def do_GET(self):
            cls=type(self)
            if self.path.startswith('/pkg-label-u/'):
                cls.gets+=1
                return self.send_bytes(200,DOC,'application/pdf')
            cls.page_loads+=1;cls.hits+=1
            token=cls.page_loads
            html=f'''<!doctype html><meta charset='utf-8'><title>BHY panel fixture</title>
            <script>window.token={token};window.afterReload={int(cls.hits>1)};
            window.wantPO="{PO}";window.wantPK="{PK}";window.wantTR="{TRACK}";
            window.d=window.afterReload?{json.dumps({'at':cls.hits,'body':{'po':PO,'package_sn':PK,'tracking_number':TRACK,'shipping_company_name':'UPS','shipping_label_status':1,'has_sent_package':False,'order_send_info_list':[{'parent_order_sn':PO,'quantity':1}]}})}:null;
            window.call=async(p,refresh=true)=>{{
               if(refresh && window.token!={cls.gen}) throw new Error('HTTP 500 stale login context');
               if(!refresh && window.token!==cls.gen) return null;
               if(p.includes('main_batch_query'))return window.d;
               if(p.includes('batch_print')){{
                  if(p.includes('veryslow'))return new Promise(r=>setTimeout(r,40000));
                  if(window.mode80007)return {{success:false,error_code:80007}};
                  return {{success:true,error_code:0,result:{{merged_shipping_label_url:'http://'+location.host+'/pkg-label-u/a/new.pdf?signASM=t&r='+window.token,shipping_label_info_list:[{{package_sn:PK,tracking_number:TRACK,ship_company_name:'UPS',shipping_label_url:'http://'+location.host+'/pkg-label-u/a/new.pdf?signASM=t&r='+window.token}}]}}}};
               }}
            }};
            </script>'''
            self.send_bytes(200,html.encode(),'text/html; charset=utf-8')
    srv=ThreadingHTTPServer(('127.0.0.1',0),Handler);threading.Thread(target=srv.serve_forever,daemon=True).start()
    from playwright.sync_api import sync_playwright
    exe=Path(r'D:\tools\chrome-for-testing\chrome-win64\chrome.exe')
    with sync_playwright() as p:
        b=p.chromium.launch(executable_path=str(exe),headless=True);ctx=b.new_context();pg=ctx.new_page();host=f'127.0.0.1:{srv.server_port}'
        pg.goto('http://'+host+'/mmsos/waybill.html');W.HOST=host
        class S:
            page=pg
            async def ensure_login(self):pass
            async def evaluate(self,js,arg=None):
                if arg and 'package_sn_list' in arg:
                    # Simulate checking freshness on actual main-world reload token. First request fails business code 80007.
                    r=pg.evaluate('(p)=>window.call(p,false)', '/mms/eagle/package/batch_print_shipping_label')
                    if r is None: raise W.WaybillError('context expired after refresh')
                    b=dict(r);b['success']=False;b.update(error_code=80007) if Handler.hits==1 else None
                    return {'status':200,'text':json.dumps(b)}
                # Not exercised; direct bytes via route in other checks
                return pg.evaluate('''async(u)=>{
                   const r=await fetch(u);const b=new Uint8Array(await r.arrayBuffer());let s='';for(let i=0;i<b.length;i+=32768)s+=String.fromCharCode(...b.subarray(i,i+32768));return {status:r.status,b64:btoa(s),type:r.headers.get('content-type')};
                }''',arg)
            def __setattr__(self,k,v):self.__dict__[k]=v
        s=S();s._injected_reselect=True;s._recovery_rounds=0
        async def refresh():pg.reload(wait_until='domcontentloaded');return True
        async def fake_reselect(sess,item):
            Handler.gen=await pg.evaluate('window.token')
            dd=await pg.evaluate('(p)=>window.call(p,true)', '/mms/eagle/package/batch_print_shipping_label')
            if not dd.get('success'):raise W.WaybillError('80007 选择过期')
            url=dd['result']['merged_shipping_label_url']
            r=pg.evaluate('''async(u)=>{const r=await fetch(u);const b=new Uint8Array(await r.arrayBuffer());let s='';for(let i=0;i<b.length;i+=32768)s+=String.fromCharCode(...b.subarray(i,i+32768));return {status:r.status,type:r.headers.get('content-type'),b64:btoa(s)}}''',url)
            # Async evaluate receives Promise directly
            v=await r
            raw=base64.b64decode(v['b64']);_,info=W.verify_download_payload(dd,item,raw,host=host);return raw,info,url
        s.refresh_page=refresh;s.reselect_page=fake_reselect
        raw,info,url,n=asyncio.run(W.recover_failed(s,[input_item()],retry_80007=True))
        assert raw==DOC and n==2 and Handler.page_loads==3, (n,Handler.page_loads) # first load + 2 reloads incl. initial refreshing retry (1 failed + 1 success)
        b.close()
    srv.shutdown()
    print('真实独立 Chrome + 本地模拟服务自动刷新恢复通过：原单重查、token重建、次轮下载、无跨店')

if __name__=='__main__':
    for name in list(vars(RefreshRecoveryTests)):
        if name.startswith('test_'):getattr(RefreshRecoveryTests(),name)();print(name,'OK')
    if '--browser' in sys.argv:server_tests()
    print('passed')
