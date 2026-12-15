"""BHY existing-label downloader. No buying, shipping confirmation or candidate-channel selection.

Library API:
  parse_orders / plan_only / run_plan
  BrowserSession(port) — attach to the current authenticated store page, never launch/close the store.
  discover(session, orders) — read panel query only. fetch_verified_label(session, item) — one exact label.
The CLI defaults to dry-run; download+archive occurs only with --confirm.
"""
from __future__ import annotations
import asyncio, base64, datetime, hashlib, json, os, re, sys, tempfile, time
import argparse, asyncio, base64, datetime, hashlib, io, json, os, re, sys, tempfile, time
from collections import Counter
from dataclasses import dataclass, asdict, field
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
SKILL = Path(__file__).resolve().parent.parent
HOST = 'agentseller-us.temu.com'
WAYBILL = 'https://agentseller-us.temu.com/mmsos/waybill.html?uniqueId=eyJ1IjoiZW9xdDQ0a3BiME5ZU3ZlZ09UT3FrZz09IiwidiI6MX0%3D&uId=29968335287587'
STORE_ID = '27697436126374'
STORE = 'TM-BHY-YJF'
DEFAULT_OUTPUT = Path.home() / 'AppData/Roaming/ziniaobrowserdatas/ziniao browser/面单'
LABEL_ENDPOINT = '/mms/eagle/package/batch_print_shipping_label?is_back=1'
QUERY_ENDPOINT = '/mms/eagle/package/main_batch_query?is_back=1'
VERSION = '1.0.0'


class WaybillError(RuntimeError):
    pass


def parse_orders(text):
    """Only full PO IDs; short prefixes (PO-211) are not orders. Keep input order, de-duplicate."""
    result = []
    for line in re.split(r'[\s,，]+', text):
        value = line.strip().strip('"\'').strip()
        if value: pass
        # PO-211-… is a marketplace prefix, not a calendar date; validate only ASCII order suffix.
        suffix = value[7:]
        if not (value.startswith('PO-211-') and suffix.isascii() and suffix.isdigit() and len(suffix) >= 17):
            raise ValueError('不是完整订单号: ' + repr(value))
        if value not in result: result.append(value)
    if not result: raise ValueError('没有可查询的完整订单号')
    return result


def read_order_list(path=None):
    if path is None:
        text = sys.stdin.read() if not sys.stdin.isatty() else ''
    elif str(path) == '-': text = sys.stdin.read()
    else: text = Path(path).read_text(encoding='utf-8-sig')
    return parse_orders(text)


def now():
    return datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def save_json(path, obj):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(tmp, path)


def printable_file_name(kind, payload=None):
    """Filename format from user convention; do not derive names from signed asset URLs."""
    if kind != 'label' or not payload: return None
    return f'{payload["po"]}-{payload["tracking"]}.pdf'


def pdf_info(raw):
    """Reject fake/HTML files. Use optional PyMuPDF for page count and verifiable embedded text."""
    if not raw.startswith(b'%PDF-') or b'%%EOF' not in raw[-160:]:
        raise WaybillError('不是完整 PDF: 缺少有效的头/尾标记')
    if len(raw) > 24 * 1024 * 1024:
        raise WaybillError('PDF 超过 24MB 上限')
    try:
        import pymupdf as fitz
    except ImportError as e:
        raise WaybillError('需要 PyMuPDF (pip install pymupdf) 校验下载的 PDF') from e
    try: doc = fitz.open(stream=raw, filetype='pdf')
    except Exception as e: raise WaybillError('PDF 打不开: ' + str(e)[:120]) from e
    if len(doc) != 1: raise WaybillError(f'应是一张单页 PDF，实际 {len(doc)} 页')
    page = doc[0]
    if page.rect.is_empty: raise WaybillError('PDF 空白页')
    return {'pages': 1, 'text': page.get_text(), 'width': round(page.rect.width, 1), 'height': round(page.rect.height, 1), 'rotation': page.rotation}


def normalize_pdf_url(url, host=HOST):
    """Temu newer labels are signed PDFs; older valid labels return a signed PNG needing the PDF transform."""
    if not isinstance(url, str): raise WaybillError('面单下载地址缺失')
    try: u = urlsplit(url)
    except ValueError as e: raise WaybillError('无效面单地址') from e
    if u.scheme != 'https' or u.netloc != host or not re.fullmatch(r'/pkg-label-u/[a-z0-9]+/[a-f0-9-]+\.(?:pdf|png)', u.path, re.I):
        raise WaybillError('未允许的面单地址（只接受当前美国站签名面单）')
    if u.path.lower().endswith('.png'):
        q = dict(parse_qsl(u.query, keep_blank_values=True))
        q['imageMogr2'] = 'format/pdf'
        url = urlunsplit((u.scheme, u.netloc, u.path, urlencode(q), ''))
    return url


def verify_download_payload(payload, item, raw, host=HOST):
    """Bind response package/tracking/order to the requested item; then validate the actual PDF bytes."""
    if not isinstance(payload, dict): raise WaybillError('接口返回不是 JSON 对象')
    if payload.get('success') is not True or payload.get('error_code') != 0:
        raise WaybillError(f'平台未返回可用面单: {payload.get("error_code")} {payload.get("error_msg", "")}'.strip())
    result = payload.get('result')
    if not isinstance(result, dict): raise WaybillError('接口缺少 result')
    items = result.get('shipping_label_info_list')
    if not isinstance(items, list) or len(items) != 1: raise WaybillError('返回面单数量与单个已选包裹不一致')
    label = items[0]
    # The 80007-era download JSON uses order_label_list[].tracking_number+package_sn, while printing uses shipping_label_info_list[].tracking_number.
    if 'tracking_number' not in label:
        paired = result.get('order_label_list') or []
        if len(paired) != 1 or paired[0].get('package_sn') != label.get('package_sn'):
            raise WaybillError('响应缺少独立可绑定包裹的运单信息')
        label = {**label, 'tracking_number': paired[0].get('tracking_number')}
    for fieldname in ('package_sn', 'tracking_number'):
        if label.get(fieldname) != item.get('tracking' if fieldname == 'tracking_number' else fieldname): raise WaybillError(f'返回的 {fieldname} 与预览订单不一致')
    orders = label.get('parent_order_sn_list')
    if orders is not None and orders != [item['po']]:
        # 80007-style legacy formats may omit parent_order_sn_list; when present it must bind uniquely.
        if item.get('all_orders') != orders: raise WaybillError('返回的订单号与目标订单不一致')
        if len(set(orders or [])) != 1:
            raise WaybillError('返回的面单包含多个订单号；不能默默归给一个订单，请人工确认复合命名')
    url_candidate = label.get('shipping_label_url') or (result.get('merged_shipping_label_url') if result.get('merged_shipping_label_url') and len(items) == 1 else None)
    if not url_candidate:
        raise WaybillError('平台响应缺少实际面单文件地址')
    url = normalize_pdf_url(url_candidate, host=host)
    info = pdf_info(raw)
    # Text-editable templates must expose the same tracking number; add a company verification when available.
    text = info['text']
    if text:
        squash = lambda s: re.sub(r'[^A-Z0-9]', '', s.upper())
        if squash(item['tracking']) not in squash(text):
            raise WaybillError('PDF 正文未见目标运单号，未归档')
        if 'batch_event_type' in item and item['batch_event_type'] == 2:
            allowed = {'UPS', 'SwiftX', 'GOFO'}
            if label.get('ship_company_name') != item.get('company') or label.get('packaging_company_name', label.get('ship_company_name')) not in allowed:
                raise WaybillError('返回的承运商与预览不一致或不在 BHY 已支持的白名单内')
            if item.get('company_id') is not None and label.get('ship_company_id') not in (None, item['company_id']):
                raise WaybillError('返回的承运商 ID 与预览不一致')
    return url, info


def archive_pdf(directory, item, raw, verification_url=None):
    """Never overwrite another file. Only publish verified single-page PDF atomically as PO-tracking.pdf."""
    directory = Path(directory); directory.mkdir(parents=True, exist_ok=True)
    name = printable_file_name('label', item)
    if not name: raise WaybillError('缺少订单号/运单号')
    dest = directory / name
    if dest.exists():
        info = pdf_info(dest.read_bytes())
        return {'status': 'exists', 'path': str(dest), 'bytes': dest.stat().st_size, 'sha256': hashlib.sha256(dest.read_bytes()).hexdigest(), **{k: info[k] for k in ('pages', 'width', 'height')}}
    info = pdf_info(raw)
    fd, tmpname = tempfile.mkstemp(prefix='.waybill-', suffix='.part', dir=directory)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(raw); f.flush(); os.fsync(f.fileno())
        if dest.exists(): raise WaybillError('归档目标在下载期间出现同名文件，未覆盖')
        os.replace(tmpname, dest)
    finally:
        if os.path.exists(tmpname): os.unlink(tmpname)
    return {'status': 'saved', 'path': str(dest), 'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest(), **{k: info[k] for k in ('pages', 'width', 'height')}}


def records_from_query(body, wanted=None):
    if not isinstance(body, dict) or body.get('success') is not True or body.get('error_code') != 0:
        raise WaybillError('面单列表接口失败: ' + str(body.get('error_code') if isinstance(body, dict) else 'unknown'))
    result = body.get('result') or {}
    records = result.get('package_info_result_list')
    if not isinstance(records, list): raise WaybillError('列表响应缺少 package_info_result_list')
    wanted = set(wanted or [])
    answer = []
    for p in records:
        orders = [o.get('parent_order_sn') for o in p.get('order_send_info_list', [])]
        po_matches = [o for o in orders if not wanted or o in wanted]
        if not po_matches: continue
        if len(po_matches) != 1:
            raise WaybillError('一个包裹关联了多个目标订单，请人工核对复合命名: ' + str(po_matches))
        po = po_matches[0]
        answer.append({
            'po': po, 'all_orders': orders, 'package_sn': p.get('package_sn'), 'tracking': p.get('tracking_number'),
            'company': p.get('shipping_company_name'), 'company_id': p.get('ship_company_id'), 'service': p.get('ship_product_name'),
            'label_status': p.get('shipping_label_status'), 'has_sent_package': p.get('has_sent_package'),
            'file_name': f'{po}-{p.get("tracking_number")}.pdf',
            'items': [{'sku_id': o.get('product_sku_id'), 'quantity': o.get('quantity')} for o in p.get('order_send_info_list', [])],
        })
    return answer


def plan_only(orders, records):
    """Dry-run plan. Existing orders must have label ready, exact PO mapping, unsent, single package; no RPC."""
    by_po = {r['po']: r for r in records}
    duplicates = [po for po, n in Counter(r['po'] for r in records).items() if n > 1]
    if duplicates: raise WaybillError('同一订单对应多个包裹：' + ', '.join(duplicates) + '，请人工确认命名')
    planned = []; skipped = []
    for po in orders:
        item = by_po.get(po)
        if item is None:
            skipped.append({'po': po, 'reason': '未查出该订单在已选时间范围/尚未下单的面单；不买面单'}); continue
        if item.get('label_status') != 1: skipped.append({'po': po, 'reason': '面单未下单，不下单/不确认发货，label_status=' + str(item.get('label_status'))}); continue
        if item.get('has_sent_package'): skipped.append({'po': po, 'reason': '包裹已发货，需要时走历史下载入口，不能按普通待发货标重下'}); continue
        if not item.get('package_sn') or not item.get('tracking'): raise WaybillError('包裹号或运单号缺失: ' + po)
        if not re.fullmatch(r'[A-Z0-9]+', item['tracking']): raise WaybillError('运单号含不安全字符: ' + po)
        if item.get('company') == 'SwiftX' and item['tracking'].startswith('1Z'):
            raise WaybillError('列表承运商与运单号冲突，请刷新当前面单页后复查: ' + po)  # 列表可以滞后；不能直接当打印返回。
        planned.append({**item, 'already_printed': '已打印物流面单' in str(item.get('ui_mark', ''))})
    return {'orders': len(orders), 'packages': len(planned), 'to_download': planned, 'skipped': skipped}


def _has_auth(cookies, store_id):
    # Values are never logged or passed to third-party endpoints.
    return any(c.get('name') == 'seller_temp' for c in cookies) and any(c.get('name') == 'mallid' and str(c.get('value')) == str(store_id) for c in cookies)


def query_payload(orders):
    return {'logistics_create_time': [1704067200000, 4102444800000], 'parent_order_sn_list': ' '.join(orders), 'page_number': 1, 'page_size': 50, 'sort_type': 1, 'po_sn_list': orders, 'call_begin_time': 1704067200, 'call_end_time': 4102444800}


class BrowserSession:
    """Connect to the *already running* browser target and borrow the pre-authenticated page. Never opens/closes tabs or restarts window."""
    def __init__(self, port, *, runner=None, pw=None, page=None):
        self.port = int(port);self._runner = runner;self._pw = pw;self.page = page;self._owns = False
    async def __aenter__(self):
        if self.page is not None: return self
        from playwright.async_api import async_playwright
        if self._runner is None: self._runner = await async_playwright().start()
        # /json/version exposes the kernel's CDP browser endpoint. No global proxy changes.
        for i in range(3):
            try:
                res = await asyncio.to_thread(urlopen, f'http://127.0.0.1:{self.port}/json/version', None, 3)
                ver = json.load(res)
                break
            except Exception as e:
                if i == 2: raise WaybillError(f'BHY 调试端点 {self.port} 连不上；不自动重启窗口，请现场重探端口') from e
                await asyncio.sleep(1)
        browser = await self._runner.chromium.connect_over_cdp(ver['webSocketDebuggerUrl'], timeout=5000)
        self.browser = browser
        # Host alone is not enough: BHY and another store share the same host. Require matching cookie in this kernel.
        pages = []
        desired = urlsplit('https://' + HOST + '/')
        for context in browser.contexts:
            if not context.pages: continue
            # Match only in this kernel context. Do not enumerate browser.top-level pages from other contexts.
            scheme = urlsplit(context.pages[0].url).scheme or 'https'
            ck = await context.cookies(scheme + '://' + HOST + '/')
            if not _has_auth(ck, STORE_ID): continue
            for candidate in context.pages:
                sess = await context.new_cdp_session(candidate)
                try:
                    info = (await sess.send('Target.getTargetInfo')).get('targetInfo', {})
                    u = urlsplit(info.get('url', ''))
                    if u.hostname != desired.hostname or u.path != '/mmsos/waybill.html' or (u.port or None) != (desired.port or None): continue
                    # Candidate has the authenticated context's cookie, same kernel and exact URL; do not query renderer JS.
                    pages.append(candidate)
                except Exception: continue
                finally:
                    try: await sess.detach()
                    except Exception: pass
            if pages: break
        if not pages: raise WaybillError('BHY 没有已打开的美国站面单页；不改写其他店铺/标签，先由店铺窗口打开目标页')
        self.page = pages[0];self._owns = True
        return self
    async def ensure_login(self):
        cookies = await self.page.context.cookies(urlsplit(self.page.url).scheme + '://' + HOST + '/')
        if not _has_auth(cookies, STORE_ID):
            raise WaybillError('未验证到 BHY 美国站登录态；停止，不越域切换、不重启登录')
        if '/auth/' in urlsplit(self.page.url).path or '/seller-login' in urlsplit(self.page.url).path:
            raise WaybillError('页面在登录/授权页；先由用户授权，再运行下载')
    async def evaluate(self, js, arg=None):
        return await self.page.evaluate(js, arg) if arg is not None else await self.page.evaluate(js)
    async def __aexit__(self, *exc):
        # Only terminate the Playwright driver started here. Do NOT send Browser.close to the live store.
        try:
            if self._owns and self._runner is not None:
                transport = getattr(getattr(self._runner, '_impl_obj', None), '_connection', None)
                transport = getattr(transport, '_transport', None)
                proc = getattr(transport, '_proc', None)
                if proc is not None and proc.returncode is None: proc.terminate()
        finally:
            if self._owns and self._runner is not None: await self._runner.stop()


async def reload_same_page(session):
    """User-authorized narrow refresh for the same BHY panel. Revalidate identity and reload login-bound RPCs."""
    if session.page is None: raise WaybillError('没有已登录 BHY 页面，不能自动刷新')
    await session.ensure_login()
    current = urlsplit(session.page.url)
    desired = urlsplit(WAYBILL)
    if current.netloc != desired.netloc or current.path != desired.path:
        raise WaybillError('当前不是 BHY 美国站面单页，拒绝跨店刷新')
    try:
        result = await asyncio.wait_for(session.page.reload(wait_until='domcontentloaded', timeout=15000), 22)
        if result is not None and not result.ok: raise WaybillError('刷新后 HTTP ' + str(result.status))
        await session.ensure_login()
    except WaybillError: raise
    except Exception as ex:
        raise WaybillError('BHY 原面单页刷新或登录复核失败: ' + type(ex).__name__) from ex
    return True


async def reselect_current_scope(session, item):
    """Query same original PO, check exact package and download the freshly issued PDF from panel UI."""
    import time as _time
    if session.page is None: raise WaybillError('没有 BHY 页面，不能重选')
    await session.ensure_login()
    target=urlsplit(session.page.url)
    if target.netloc != urlsplit(WAYBILL).netloc or target.path != urlsplit(WAYBILL).path:
        raise WaybillError('不是 BHY 美国站面单标签，拒绝重选')
    pg=session.page
    # 80007 may show a stale confirmation; cancel only that dialog on target tab, not the whole page/browser.
    cancel=pg.get_by_role('button',name='暂不下载',exact=True)
    if await cancel.count() and await cancel.first.is_visible(): await cancel.first.click(timeout=1200)
    rows=await discover(session,[item['po']])
    if len(rows)!=1 or rows[0]['package_sn']!=item['package_sn'] or rows[0]['tracking']!=item['tracking']:
        raise WaybillError('刷新重查未唯一匹配原包裹')
    fresh=rows[0]
    if fresh.get('has_sent_package') or fresh.get('label_status')!=1:
        raise WaybillError('原包裹状态不再是已下单待下载')
    inp=pg.locator('input[placeholder="多个以空格，逗号分隔"]')
    if await inp.count()!=3:
        ex=[x for x in await pg.get_by_text('展开',exact=True).all() if await x.is_visible()]
        if not ex: raise WaybillError('筛选区没有展开入口')
        await ex[-1].click(timeout=1500)
        if await inp.count()!=3: raise WaybillError('展开筛选区仍找不到订单号输入')
    await inp.nth(1).fill(item['po'])
    async with pg.expect_response(lambda r:urlsplit(r.url).path=='/mms/eagle/package/main_batch_query' and r.request.method=='POST',timeout=12000) as r0:
        await pg.get_by_role('button',name='查询',exact=True).click(timeout=2000)
    response0=await r0.value
    if response0.status!=200: raise WaybillError('筛选后列表查询失败')
    listed=records_from_query(await response0.json(),[item['po']])
    if len(listed)!=1 or (listed[0]['package_sn'],listed[0]['tracking'])!=(item['package_sn'],item['tracking']): raise WaybillError('刷新后筛选返回的原包裹不一致')
    row=pg.locator('tbody tr').filter(has_text=item['tracking']).filter(has_text=item['po']).filter(has_text=item['package_sn'])
    if await row.count()!=1: raise WaybillError('当前筛选表不是唯一的原目标面单')
    box=row.first.locator('label[data-testid="beast-core-checkbox"]').first
    await box.wait_for(state='visible',timeout=1800)
    if await box.get_attribute('data-checked')!='true': await box.click(timeout=1800)
    btn=pg.get_by_role('button',name='确认下载',exact=True)
    trigger=None
    menu=pg.get_by_text('批量下载物流面单',exact=True).filter(has_not_text='批量打印')
    if not (await btn.count() and await btn.first.is_visible()):
        await pg.get_by_role('button',name='批量打印物流单据',exact=True).click(timeout=2000)
        await menu.first.wait_for(state='visible',timeout=2500)
    async with pg.expect_response(lambda r:urlsplit(r.url).path=='/mms/eagle/package/batch_print_shipping_label' and r.request.method=='POST',timeout=12000) as got:
        if not (await btn.count() and await btn.first.is_visible()): await menu.last.click(timeout=1800)
        await btn.first.wait_for(state='visible',timeout=2500)
        dlg=pg.locator('.TB_modal,[role=dialog]').filter(has_text='确认要下载物流面单')
        if await dlg.count():
            content=await dlg.last.inner_text()
            if not all(x in content for x in (item['po'],item['package_sn'],item['tracking'])):
                raise WaybillError('确认下载弹窗与原始包裹不一致')
        async with pg.expect_response(lambda r:urlsplit(r.url).path.startswith('/pkg-label-u/') and r.request.method=='GET',timeout=15000) as r1:
            await btn.first.click(timeout=2000)
            res=await got.value
    if res.status!=200: raise WaybillError('刷新后下载接口状态码 '+str(res.status))
    payload=await res.json()
    merged=(payload.get('result') or {}).get('merged_shipping_label_url')
    if payload.get('success') is not True or payload.get('error_code')!=0:
        raise WaybillError('刷新重选后平台仍拒绝: '+str(payload.get('error_code')))
    if not merged: raise WaybillError('刷新后下载响应缺新地址')
    url=normalize_pdf_url(merged,host=target.netloc)
    # Bind returned metadata to exact original package/order before using the freshly issued PDF URL.
    try:
        asset=await r1.value
        if asset.status!=200 or (asset.headers.get('content-type') or '').split(';')[0]!='application/pdf':
            raise WaybillError('刷新后的下载不是 PDF: HTTP '+str(asset.status))
        raw=await asset.body()
    except WaybillError: raise
    except Exception:
        # The download may have moved to a blob or completed beyond Chromium's network buffer.
        # Fetch only the newly issued PDF URL, against the exact backend metadata, never replay the print endpoint.
        raw,info,_=await fetch_pdf_bytes_for_label(session,payload,item,url)
        return raw,info,url
    _,info=verify_download_payload(payload,item,raw,host=target.netloc)
    return raw,info,url


async def fetch_pdf_bytes_for_label(session,payload,item,url):
    await session.ensure_login()
    host=urlsplit(session.page.url).netloc
    normalize_pdf_url(url,host=host)
    await session.evaluate("""async (u) => {window.__bhyFreshPdfFetch=u;}""",url)
    raw=await fetch_pdf_in_main_world(session.page,url)
    _,info=verify_download_payload(payload,item,raw,host=host)
    return raw,info,url


async def fetch_pdf_in_main_world(page,url):
    encoded=base64.b64encode(url.encode('utf-8')).decode('ascii')
    obj=await page.evaluate("""async (enc) => {
       const u=atob(enc);
       const r=await fetch(u,{credentials:'same-origin',cache:'no-store'});const b=new Uint8Array(await r.arrayBuffer());
       if(b.length>24*1024*1024)throw new Error('PDF oversized');let s='';for(let i=0;i<b.length;i+=32768)s+=String.fromCharCode(...b.subarray(i,i+32768));
       return {status:r.status,type:r.headers.get('content-type'),b64:btoa(s)};
    }""",encoded)
    if obj.get('status')!=200 or not obj.get('b64') or (obj.get('type') or '').split(';')[0]!='application/pdf':
        raise WaybillError('本轮面单 PDF 下载失败: '+str(obj.get('status')))
    return base64.b64decode(obj['b64'],validate=True)


async def recover_failed(session, items, *, retry_80007=False):
    """Bounded user-authorized same-tab recovery. Never buys, switches store, ships, or overwrites files."""
    for item in items:
        original = dict(item)
        last_error = '刷新后恢复失败'
        rounds = getattr(session, '_recovery_rounds', 0)
        while rounds < 3:
            rounds += 1; session._recovery_rounds = rounds
            if rounds > 1: await asyncio.sleep(1)
            refresh = getattr(session, 'refresh_page', None)
            if refresh is not None:
                try:
                    did_refresh = await refresh()
                    if did_refresh is False: raise WaybillError('刷新操作未成功')
                except Exception as ex:
                    last_error = str(ex)[:150]
                    if rounds == 3: break
                    continue
            # Real recovery always calls the first-party selector helper; test-only session can supply it.
            try:
                chooser = getattr(session,'reselect_page',None) if getattr(session,'_injected_reselect',False) else None
                if chooser is None: chooser = lambda x: reselect_current_scope(session,x)
                raw, info, url = await chooser(original)
                if not isinstance(raw,bytes) or not raw.startswith(b'%PDF-'): raise WaybillError('重试返回非 PDF')
                return raw, info, url, rounds
            except Exception as ex:
                last_error = str(ex)[:150]
                # 80007/超时/500 靠有限轮次兜底；身份、交易状态、权限不匹配直接停。
                if any(x in last_error for x in ('发生变化', '不一致', '未唯一', '不再', '登录', '授权', '不再支持', '禁止','确认下载弹窗')):
                    break
                continue
        raise WaybillError(f'自动刷新重试已停止（未完成）: {last_error}')
    raise WaybillError('没有可恢复的原包裹')


async def discover(session, orders):
    await session.ensure_login(); records = {}
    for pos in (orders[i:i+10] for i in range(0, len(orders), 10)):
        body = query_payload(pos)
        js = """async (p) => {
          const r=await fetch('/mms/eagle/package/main_batch_query?is_back=1',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json;charset=UTF-8'},body:JSON.stringify(p)});
          return {status:r.status,text:await r.text()};
        }"""
        rr = await session.evaluate(js, body)
        if rr.get('status') != 200: raise WaybillError(f'面单列表查询 HTTP {rr.get("status")}')
        for row in records_from_query(json.loads(rr.get('text', '')), pos): records[row['po']] = row
    return [records[po] for po in orders if po in records]


async def fetch_verified_label(session, item, verify=True, retry_80007=False):
    """Generate/download the already-purchased label. Never confirms shipping.
    With retry_80007, 80007 triggers the authorized same-page refresh and reselect of the exact original package.
    """
    await session.ensure_login()
    payload = {'package_sn_list': [item['package_sn']], 'batch_event_type': 2, 'pdf_format': True}
    js_req = """async (b) => {
      const r=await fetch('/mms/eagle/package/batch_print_shipping_label?is_back=1',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json;charset=UTF-8'},body:JSON.stringify(b)});
      return {status:r.status,text:await r.text()};
    }"""
    rr = await session.evaluate(js_req, payload)
    if rr.get('status') != 200: raise WaybillError(f'生成面单 HTTP {rr.get("status")}；不循环重试')
    body = json.loads(rr.get('text', ''));code = body.get('error_code')
    if body.get('success') is not True and code == 80007:
        # 80007 is bound to the server's selected-label state, not just a missing request field.
        if not retry_80007:
            raise WaybillError('80007 面单打印选择失效；允许自动恢复时刷新原页并重选原包裹')
        if hasattr(session,'_injected_reselect') and getattr(session,'_injected_reselect',False):
            return await session.reselect_page(item)
        # A real session refreshes the same BHY tab rather than retrying an expired selection on the stale DOM.
        if session.page is None: raise WaybillError('没有 BHY 页面，不能自动恢复')
        for attempt in range(1,4):
            if attempt>1: await asyncio.sleep(1)
            await reload_same_page(session)
            try:
                return await reselect_current_scope(session,item)
            except Exception as ex:
                # Retry 80007 and single HTTP/read failures; stop immediately on wrong identity or login/lost tab.
                code = str(ex)
                if any(x in code for x in ('不一致','未唯一','不再','登录','授权','不再支持','禁止','不允许')):
                    raise WaybillError('恢复停止，不换单: '+code[:160]) from ex
                if attempt==3: raise WaybillError(f'刷新自动重选 {attempt} 轮后仍未成功: '+code[:150]) from ex
        raise WaybillError('面单自动恢复未完成')
    if body.get('success') is not True or body.get('error_code') != 0:
        raise WaybillError(f'重选后仍失败: {code} {body.get("error_msg", "")}'.strip())
    label = (body.get('result') or {}).get('shipping_label_info_list')
    if not isinstance(label, list) or len(label) != 1:
        raise WaybillError(f'面单生成未成功: {code} {body.get("error_msg", "")}'.strip())
    label = label[0]
    if label.get('package_sn') != item['package_sn'] or label.get('tracking_number') != item['tracking']:
        raise WaybillError('返回的包裹/运单号与所选包裹不一致')
    if label.get('parent_order_sn_list') is not None and label.get('parent_order_sn_list') != [item['po']]:
        raise WaybillError('返回的订单与目标订单不一致')
    candidate_url = label.get('shipping_label_url') or (body.get('result') or {}).get('merged_shipping_label_url')
    if not candidate_url:
        raise WaybillError('面单响应缺少 PDF 地址（可能被平台拦截，停止未重复下载）')
    url = normalize_pdf_url(candidate_url)
    js_file = """async (u) => {
      const r=await fetch(u,{credentials:'same-origin',cache:'no-store'});
      if(!r.ok)return {status:r.status};
      const n=Number(r.headers.get('content-length')||0);
      if(n>24*1024*1024)return {status:r.status,error:'exceeds size cap'};
      const buf=new Uint8Array(await r.arrayBuffer());if(buf.length>24*1024*1024)return {status:r.status,error:'PDF exceeds 24MB'};
      const piece=32768;let s='';for(let i=0;i<buf.length;i+=piece)s+=String.fromCharCode(...buf.subarray(i,i+piece));
      return {status:r.status,type:r.headers.get('content-type'),bytes:buf.length,b64:btoa(s)};
    }"""
    fr = await session.evaluate(js_file, url)
    if fr.get('status') != 200 or fr.get('error') or not fr.get('b64'):
        raise WaybillError('面单 PDF 请求失败: ' + str(fr.get('status')) + ' ' + str(fr.get('error', '')))
    raw = base64.b64decode(fr['b64'], validate=True)
    _, info = verify_download_payload(body, item, raw)
    return raw, info, url


def build_cli():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--orders', help='订单清单文件（每行/空格/逗号一个完整 PO-211…）；- 表示 stdin；无文件用 stdin')
    ap.add_argument('--orders-inline', help='直接给订单号，空格或逗号分隔；不能与 --orders 一起用')
    ap.add_argument('--output', default=str(DEFAULT_OUTPUT), help='保存文件夹；只接受显式指定，默认用户已确认的 BHY 面单目录')
    ap.add_argument('--confirm', action='store_true', help='确认执行已下物流面单的实际生成/下载并归档；默认仅预览、不下载')
    ap.add_argument('--port', type=int, default=0, help='BHY 当前 CDP 端口（每次开窗/重开都会变，必须现场探测）')
    ap.add_argument('--saved', help='读取已探测好的发现清单，便于预览后确认')
    ap.add_argument('--resume', action='store_true', help='仅跳过已有且可验证的文件，保留原字节，不覆盖')
    ap.add_argument('--audit-note', help='可选审计记录路径，只保持订单号、运单号、接口结果，不记录凭证或签名 URL')
    ap.add_argument('--reselect-expired', action='store_true', help='卡住/HTTP失败/80007 时自动刷新原 BHY 面单页重查并重新勾选原包裹，最多3轮（用户已授权，默认建议开启）')
    ap.add_argument('--plan-out', help='将本次查询出的包裹清单/端口保存为 JSON，用于核对后 --saved --confirm')
    ap.add_argument('--version', action='version', version=VERSION)
    return ap


def probe_bhy_port():
    sys.path.insert(0, str(ROOT / 'lib'))
    import ziniao_store as z
    if not z.window_running(STORE):
        raise WaybillError('BHY 窗口进程不存在；不自动重开用户窗口')
    port = z.probe_port_by_window(STORE)
    if not port: raise WaybillError('现场探测不到 BHY CDP；先只读确认窗口状态，不用历史端口也不自动重启')
    return port


async def async_cli(args):
    orders = parse_orders(args.orders_inline) if args.orders_inline else read_order_list(args.orders)
    if args.orders and args.orders_inline: raise WaybillError('订单来源只能二选一')
    existing = {}
    output = Path(args.output).expanduser()
    if output.exists() and not output.is_dir(): raise WaybillError('归档目标不是文件夹')
    if output.resolve() == Path(output.resolve().anchor): raise WaybillError('不能直接归档到磁盘根目录')
    if args.port and args.port < 1024: raise WaybillError('端口无效，应使用紫鸟内核现场分配的 CDP 端口')
    if args.port and args.port in (9480, 9481, 9097, 7897): raise WaybillError('不是紫鸟内核 CDP 端口')
    if args.port and int(args.port) >= 65536: raise WaybillError('CDP 端口超出范围')
    if args.saved:
        state = json.loads(Path(args.saved).read_text(encoding='utf-8'))
        if state.get('store_id') != STORE_ID or state.get('orders') != orders: raise WaybillError('预览清单不是当前 BHY/订单集合，不能复用')
        items = state['records'];outport = state.get('port')
    else:
        outport = args.port or probe_bhy_port()
        async with BrowserSession(outport) as sess: items = await discover(sess, orders)
        if args.plan_out:
            save_json(Path(args.plan_out), {'store_id': STORE_ID, 'orders': orders, 'records': items, 'port': outport, 'at': now()})
    analysis = plan_only(orders, items)
    for item in analysis['to_download']:
        filename = printable_file_name('label', item);p = output / filename
        has_existing = p.exists() and args.resume
        if has_existing:
            info = pdf_info(p.read_bytes()); analysis.setdefault('existing', []).append({'po': item['po'], 'name': filename, 'bytes': p.stat().st_size, 'pages': info['pages']})
        item.pop('already_printed', None)
        item['dest_exists'] = has_existing;item['dest'] = str(p)
    print(json.dumps({'store': STORE_ID, 'mode': 'confirm' if args.confirm else 'dry-run', 'output': str(output), 'port': outport, 'plan': analysis}, ensure_ascii=False, indent=2))
    if not args.confirm: return 0
    port = args.port or probe_bhy_port()
    if not port: raise WaybillError('确认下载需现场探测端口；不能用预览端口盲连')
    from playwright.async_api import TimeoutError as PWTimeoutError, Error as PWError
    audit = []
    async with BrowserSession(port) as sess:
        for item in analysis['to_download']:
            if item.get('dest_exists') and args.resume:
                audit.append({'status': 'skipped-existing', 'po': item['po'], 'tracking': item['tracking'], 'path': item['dest']});continue
            rounds = 0
            try:
                while rounds < 3:
                    rounds += 1
                    if rounds > 1:
                        await asyncio.sleep(1)
                        try: await reload_same_page(sess)
                        except Exception as ex:
                            item_error = str(ex)[:150];continue
                    try:
                        raw, info, _ = await fetch_verified_label(sess, item, retry_80007=args.reselect_expired)
                        break
                    except (WaybillError, PWTimeoutError, PWError, OSError, ValueError) as ex:
                        item_error = str(ex)[:220]
                        if not args.reselect_expired: raise
                        if any(x in item_error for x in ('发生变化', '不一致', '未唯一', '不再', '登录', '授权', '不再支持', '禁止', '确认下载弹窗')):
                            raise WaybillError(item_error) from ex
                        raw = None
                if raw is None: raise WaybillError(item_error)
                report = archive_pdf(output, item, raw)
                report.update(po=item['po'], tracking=item['tracking'], service=item['company'], dest=item['dest'], recovery_rounds=rounds)
                audit.append(report);print(json.dumps(report, ensure_ascii=False))
            except Exception as ex:
                entry = {'status': 'failed', 'po': item['po'], 'tracking': item['tracking'], 'error': str(ex)[:300], 'recovery_rounds': rounds};audit.append(entry);print(json.dumps(entry, ensure_ascii=False))
    if args.audit_note and audit:
        save_json(Path(args.audit_note), {'store': STORE_ID, 'at': now(), 'records': audit})
    return 0 if audit and all(r['status'] in ('saved', 'exists', 'skipped-existing') for r in audit) else 2


def main(argv=None):
    if hasattr(sys.stdout, 'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
    args = build_cli().parse_args(argv)
    try:return asyncio.run(async_cli(args))
    except (WaybillError, ValueError, OSError) as ex:
        print('ERROR: ' + str(ex), file=sys.stderr);return 2


if __name__ == '__main__':raise SystemExit(main())
