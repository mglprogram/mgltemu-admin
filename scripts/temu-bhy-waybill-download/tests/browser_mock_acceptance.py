"""Offline browser acceptance: a real mock-only local page simulates BHY query/print/PDF. No TEMU traffic."""
import asyncio, base64, hashlib, json, os, shutil, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
import pymupdf as fitz
from playwright.sync_api import TimeoutError as PWTimeoutError, Error as PWError

HERE=Path(__file__).resolve().parents[1]
NS={'__file__':str(HERE/'scripts/bhy_waybill.py'),'__name__':'waybill_browser_test'}
exec(compile((HERE/'scripts/bhy_waybill.py').read_text(encoding='utf-8'),NS['__file__'],'exec'),NS)
W=type('W',(),NS)

def pdf():
    d=fitz.open();p=d.new_page(width=288,height=432);p.insert_text((20,30),TRACK);b=d.tobytes();d.close();return b

PO='PO-211-13692537390711619';TK='1Z22X54JYW97414417';PK='PK-1463210790092933163';TRACK=TK
DOC=pdf()
REQS=[];MODE={'error80007':False,'wrong_tracking':False}
HTML="""<!doctype html><meta charset=utf-8><title>BHY panel</title><base href="/">
<button onclick="getLabels()">批量下载物流面单</button>
<script>
window.getLabels=async()=>{
  const r=await fetch('/mms/eagle/package/batch_print_shipping_label',{method:'POST',credentials:'include',headers:{'Content-Type':'application/json'},body:JSON.stringify({package_sn_list:['PK-1463210790092933163'],download:true,merge_files:true,batch_event_type:1})});
  const j=await r.json();
  if(j.success){window.confirmLayer=1} else {document.title='error';window.err=j.error_code}
};
</script>"""
class Local(BaseHTTPRequestHandler):
    def log_message(self,*a):pass
    def do_POST(self):
        content=json.loads(self.rfile.read(int(self.headers.get('content-length',0))))
        REQS.append(content)
        if self.path.startswith('/mms/eagle/package/main_batch_query'):
            p={'package_sn':PK,'tracking_number':TK,'shipping_company_name':'UPS','shipping_label_status':1,'has_sent_package':False,'order_send_info_list':[{'parent_order_sn':PO,'product_sku_id':1,'quantity':1}]}
            j={'success':True,'error_code':0,'result':{'package_info_result_list':[p]}}
        elif self.path.split('?')[0].endswith('/batch_print_shipping_label'):
            if MODE['error80007']:
                j={'success':False,'error_code':80007,'error_msg':'部分面单不符合打印规则'};MODE['error80007']=False
            else:
                authhost=self.headers.get('Host','127.0.0.1').split(':')[0]
                u='http://'+host+'/pkg-label-u/abc/real.pdf?signASM=testsign'
                j={'success':True,'error_code':0,'result':{'shipping_label_info_list':[{'package_sn':PK,'tracking_number':'1Z22X54JYW97093916' if MODE['wrong_tracking'] else TK,'ship_company_name':'UPS','parent_order_sn_list':[PO],'shipping_label_url':u}]}}
                if 'download' in content:j['result']['merged_shipping_label_url']=u
        else:j={'ok':True}
        d=json.dumps(j).encode();self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(d)));self.end_headers();self.wfile.write(d)
    def do_GET(self):
        if self.path.startswith('/pkg-label-u/'):
            self.send_response(200);self.send_header('Content-Type','application/pdf');self.send_header('Content-Length',str(len(DOC)));self.end_headers();self.wfile.write(DOC)
        else:
            d=HTML.encode();self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Content-Length',str(len(d)));self.end_headers();self.wfile.write(d)

async def main():
    exe=Path(os.environ.get('LOCAL_CHROME_TEST',r'D:\tools\chrome-for-testing\chrome-win64\chrome.exe'))
    if not exe.is_file():
        print('脱网浏览器测试跳过：未提供独立 Chrome 可执行文件 LOCAL_CHROME_TEST');return 0
    server=ThreadingHTTPServer(('127.0.0.1',0),Local);th=threading.Thread(target=server.serve_forever,daemon=True);th.start()
    host='localhost:'+str(server.server_port);W.HOST=host
    from playwright.async_api import async_playwright
    with tempfile.TemporaryDirectory() as td,tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as prof:
        out=Path(td)
        async with async_playwright() as p:
            ctx=await p.chromium.launch_persistent_context(prof,executable_path=str(exe),headless=True,ignore_https_errors=True,args=['--remote-debugging-port=0'])
            pg=ctx.pages[0]
            # Discover our own test kernel's port from its active port file (never the assistant's real browser).
            for _ in range(20):
                f=Path(prof)/'DevToolsActivePort'
                if f.exists() and f.read_text(encoding='utf-8').splitlines()[0].isdigit():
                    port=int(f.read_text(encoding='utf-8').splitlines()[0]);break
                time.sleep(.1)
            assert port>0
            await pg.goto('http://'+host+'/mmsos/waybill.html');print('DEBUG host',host,'realed',list(ctx.pages[0].url if False else '')[:0],flush=True);await ctx.add_cookies([{'name':'seller_temp','value':'mock-not-a-credential','url':'http://'+host+'/'},{'name':'mallid','value':W.STORE_ID,'url':'http://'+host+'/'}])
            # Standard account cookie and live page get attached by the production BrowserSession; no login or restart path tested.
            W.STORE_ID=next(c['value'] for c in await ctx.cookies() if c['name']=='mallid');print('DEBUG cookies',await ctx.cookies(),flush=True);print('DEBUG list',__import__('urllib.request').request.urlopen('http://127.0.0.1:'+str(port)+'/json/list').read().decode()[:1100],flush=True); print('DEBUG guid',pg._impl_obj._guid,flush=True);print('DEBUG ctx pages',[(x.url) for x in ctx.pages],flush=True)
            async def scenario():
                async with W.BrowserSession(port) as sess:
                    order=W.parse_orders(PO)
                    records=await W.discover(sess,order);assert len(records)==1
                    plan=W.plan_only(order,records);assert len(plan['to_download'])==1 and not plan['skipped']
                    raw,info,_=await W.fetch_verified_label(sess,plan['to_download'][0]);assert raw==DOC and TK in info['text']
                    r=W.archive_pdf(out,plan['to_download'][0],raw);assert r['status']=='saved'
                    r=W.archive_pdf(out,plan['to_download'][0],raw);assert r['status']=='exists'
                return records,plan
            records,plan=await scenario()
            js=[x for x in REQS if x.get('package_sn_list')==[PK]]
            assert len(js)==1 and js[0]=={'package_sn_list':[PK],'batch_event_type':2,'pdf_format':True},REQS
            assert (out/(PO+'-'+TK+'.pdf')).exists()
            print('真实浏览器模拟验收通过：查询→1次打印GET映射→PDF→保存→重跑不覆盖，无 TEMU 流量',flush=True)
            await ctx.close()
    server.shutdown()
    return 0

if __name__=='__main__':
    try:raise SystemExit(asyncio.run(main()))
    except Exception as ex:
        import traceback;traceback.print_exc();raise SystemExit(1)
