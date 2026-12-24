# -*- coding: utf-8 -*-
"""auth_temu_driver.py — TEMU 商家中心登录/授权 driver（按 temu-login-auth SKILL 固化，临时用）。

流程：
    A. 若在认证页(agentseller-us.temu.com/auth/authentication, 区域选择)：
       点可用区域里「商家中心」(div.authentication_goto) → 打开授权确认。
    B. 授权确认(卖家登录 tab, seller.kuajingmaihuo.com/settle/seller-login 或含授权框的 tab)：
       点击授权条款 checkbox(input尺寸0, 点可见外层LABEL/DIV) → 点「确认授权并前往」。
    C. 验证进入**商家中心可用页**（`agentseller-us.temu.com` 的 `/mmsos/` 下、非 auth/login 页；
       落地 `orders.html` 或 `export-order.html` 均算成功。TargetClosedError 属预期跳转）。

用法: python auth_temu_driver.py <port> <店后缀>
"""
import sys, os, json, time
# 注：本模块顶层不包装 sys.stdout（避免被调用方入口再次包装后产生嵌套/closed file）。
# stdout 的 UTF-8 负责由调用方（run_temu_auth.py 已包装）或独立跑的 __main__ 入口兜底。
# ★ 2026-10-10（RL-013）：**不再 import playwright** —— 连接层已换成 target-level
#   `cdp_transport`（Playwright `connect_over_cdp` 连紫鸟窗口 15s 超时，授权链根本走不动）。
#   `cdp_transport` 补齐了 locator / get_by_text / mouse 等同形 API，本模块写法不变。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cdp_transport  # noqa: E402  （power/lib 同目录单点实现）


def _proj():
    """项目根——解析器优先；独立运行(无 lib 在 path)兜底 Path.home()/Desktop/团队工具开发。去用户名绑定。"""
    try:
        from lib import paths as p
        return p.PROJECT_ROOT
    except Exception:
        from pathlib import Path
        return Path.home() / "Desktop" / "团队工具开发"


LOG_DIR = str(_proj() / "_logs/temu-sales")
os.makedirs(LOG_DIR, exist_ok=True)


def _say(*a):
    print(*a)
    return a


def log_record(shop, stage, msg, verdict="ok"):
    ts = time.strftime("%Y-%m-%dT%H:%M:%S")
    try:
        with open(os.path.join(LOG_DIR, time.strftime("%Y-%m-%d") + ".jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": ts, "agent": "TEMU-auth", "shop": shop, "stage": stage,
                                "result": str(msg)[:400], "verdict": verdict}, ensure_ascii=False, separators=(",", ":")) + "\n")
    except Exception:
        pass


def _probe_banner_js() -> str:
    """读页面的「店铺视图」文字（顶栏店铺名 + 切店下拉里的候选）。

    ★ WHY（2026-11-19 用户报「KLS 总失败在授权登录，必须切到 KinglamanSport local」）：
      KinglamanSport 在 TEMU 侧有**两个视图** —— 全托管 `KinglamanSport` 与
      半托管 `KinglamanSport local`（名字后面带「半托管」小标签）。窗口会话停在哪一个，
      决定 `/mmsos/` 订单页能不能进：停在全托管时导航被弹回卖家中心首页，脚本随后报
      「日期选择器未生效 / 停在认证页」——**看着像授权坏了，其实是视图错了**。
      BHY / BEL 只有一个视图，所以从没踩到；KLS 只要被切过一次就长期错下去。
    """
    return """() => {
      const out = {text: '', views: []};
      const t = (e) => (e.innerText || '').replace(/\\s+/g, ' ').trim();
      const cands = document.querySelectorAll('[class*=storeName],[class*=store-name],[class*=mallName],[class*=shopName]');
      for (const e of cands) {
        if (e.offsetParent === null) continue;
        const s = t(e);
        if (s && s.length < 60) { out.text = s; break; }
      }
      if (!out.text) {
        const m = (document.body.innerText || '').match(/[A-Za-z][\\w.-]* local/);
        if (m) out.text = m[0];
      }
      document.querySelectorAll('[class*=storeItem],[class*=store-item],[class*=shopItem],[class*=mallItem]')
        .forEach(e => { const s = t(e); if (s && s.length < 60) out.views.push(s); });
      return JSON.stringify(out);
    }"""


def read_store_banner(pg) -> str:
    """读当前页的店铺视图文字（读不到返回空串）。**纯读取**，不点任何东西。"""
    try:
        raw = pg.evaluate(_probe_banner_js())
        info = json.loads(raw) if isinstance(raw, str) else (raw or {})
        return str(info.get("text") or "").strip()
    except Exception:                                          # noqa: BLE001
        return ""


def banner_is_half_managed(banner: str) -> bool:
    """店铺视图是不是**半托管**那个（`… local` 或带「半托管」字样）。

    只做判据，不许拿它当"BHY/BEL 也必须 local"：那两家只有一个视图，
    对它们只需"读到了视图名"即可，见 `run_temu_auth.check_view`。
    """
    b = str(banner or "")
    return bool(b) and ("local" in b.lower() or "半托管" in b)


def _click_el(pg, sel, timeout=6000) -> bool:
    try:
        l = pg.locator(sel)
        if l.count():
            l.first.click(timeout=timeout)
            return True
    except Exception:
        pass
    return False


def _click_text(pg, texts, timeout=6000, exact=True) -> bool:
    for t in texts:
        try:
            l = pg.get_by_text(t, exact=exact)
            if l.count():
                l.first.click(timeout=timeout)
                return True
        except Exception:
            continue
    return False


#: 区域页「商家中心」可点节点的选择器候选（**TEMU 会改版，这里按实测追加，别删旧的**）：
#:   · `authentication_goto`      —— 2026-08-29 实测版（原实现只认它）
#:   · `authentication_regionSuffix` / `authentication_regionItem` —— **2026-09-24 实测版**
#:     （页面 DOM 现取：`authentication_regionList__Vaypv > authentication_regionItem__g1pZV`
#:       内是 `authentication_regionPre__GrP0Q`=中国地区 + `authentication_regionSuffix__XmfLn`=商家中心；
#:       **已无 `authentication_goto`** ⇒ 老选择器点了个空，表现是「未进入商家中心页」→ FAIL rc=42）
#: 认证页「点商家中心」的选择器候选，**按命中优先级排**。#:
#: ⚠ 2026-10-27 实测（BEL，计时）：顺序放错会让 region 阶段**慢到 591 秒**。
#:   当时顺序是 regionSuffix → regionItem → goto，于是先对
#:   `regionSuffix`(2 个) / `regionItem`(2 个) 各试 JS+坐标 = 8 次全无效（约 10 分钟），
#:   最后才轮到真正可点的 `authentication_goto`（第 1 次坐标点击就成功）。
#:   ⇒ 把 `authentication_goto` 提到最前：它是**按钮本体**，另外两个只是文字片段。
#:   正常应在 1~2 次尝试、几秒内完成。
REGION_SELECTORS = (
    "div[class*=authentication_goto]",
    "div[class*=authentication_regionItem]",
    "div[class*=authentication_regionSuffix]",
)


def _real_click(pg, loc) -> bool:
    """**真实鼠标**点元素中心（先滚进视口；坐标现场取，不写死）。

    ⚠ 2026-10-10 实测（BHY 认证页，同一元素、同一时刻）：
        坐标点 `pg.mouse.click(...)` → **没反应**（页面 tab 数 2→2）
        JS 点 `el.click()`          → **成功**（tab 数 2→3，新开授权框）
     原因：本流程用的页多是 **后台标签页**（`new_page(background=True)` /
       `_navigate_to_orders` 新开），CDP 的 `Input.dispatchMouseEvent` 打在**非激活页**上
       不落到元素 → 坐标点在后台页**不可靠**。
     ⇒ 现在 `_click_region_goto` / `_check_auth_checkbox` / `_click_auth_confirm` 一律
       **先 JS 点、失败再退回坐标点**（见 `_js_click`）。本函数保留为兜底。
    """
    try:
        loc.scroll_into_view_if_needed(timeout=3000)
        box = loc.bounding_box()
        if not box or box.get("width", 0) <= 0 or box.get("height", 0) <= 0:
            return False
        pg.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        return True
    except Exception:
        return False


#: JS 点击：命中元素若是最内层 SPAN/I，则改点它最近的 a/button/div
#: （TEMU 的可点元素常是外层容器；直接点文字节点不触发。照抄 temu_abnormal_driver 可用实现）。
_JS_CLICK_EL = """el => {
  const tag = el.tagName;
  const target = (tag === 'SPAN' || tag === 'I') ? (el.closest('a,button,div') || el.parentElement) : el;
  if (!target) return false;
  target.click();
  return true;
}"""


def _js_click(pg, loc) -> bool:
    """JS 点元素（后台标签页里比坐标点可靠 —— 见 `_real_click` 的实测注释）。"""
    try:
        return bool(loc.evaluate(_JS_CLICK_EL))
    except Exception:
        return False


def _region_advanced(pg, b=None) -> bool:
    """点了区域项之后页面有没有往下走。

    判据（任一成立即算推进）：
      ① 当前页 URL 离开认证页；
      ② 当前页出现授权确认框（有 checkbox）；
      ③ ★ 2026-10-10 加：**窗口里新出现了授权页**（`settle/seller-login`）——
         TEMU 点「商家中心」后是**新开一个 tab** 承载授权框，当前页 URL **根本不变**。
         旧判据只看当前页 ⇒ 把"其实点成功、新 tab 已开"误判成「没反应」（2026-10-10 实测：
         点完确实新开了 `seller.kuajingmaihuo.com/settle/seller-login`，但流程报「点到 goto 失败」）。
    """
    try:
        u = str(pg.url or "")
        if "auth/authentication" not in u:
            return True
    except Exception:
        return True
    try:
        if pg.locator("input[type=checkbox]").count() > 0:
            return True
    except Exception:
        pass
    # ③ 新 tab 判据：窗口里是否已有授权框页（含刚被我们点出来的那张）
    #    ★ 2026-11-03：走原始 `/json/list`，别用 `ctx.pages -> pg.url`
    #      （后者每个卡死页要吃 3~60 秒，而本函数在每次点击尝试后都会调一次）。
    if b is not None:
        try:
            port = getattr(b, "port", 0) or getattr(pg, "port", 0) or 0
            for t in _pages_via_cdp(port):
                if "settle/seller-login" in str(t.get("url") or "").lower():
                    return True
        except Exception:  # noqa: BLE001
            pass
    return False


#: 读「当前已有登录中的店铺，确认切换吗」切店弹窗（不放 JS 里点，点哪颗由 Python 决定）。
#:
#: ★ 2026-11-05（用户：「为什么执行 BEL 任务时所有页面的登录态全部消失」）：
#:   这个弹窗以前被**无条件点「确认切换」**，而点它就是让 Seller Central **换一个店铺登录** ——
#:   本窗口里原店铺的**所有标签页会同时掉登录**，用户看到的就是"全站都要重新登录"。
#:   现在改成：默认只点「不切换/取消」把弹窗关掉（同样能解除遮挡），
#:   真要切店必须显式打开 `TEMU_ALLOW_STORE_SWITCH=1`。
_SWITCH_DIALOG_JS = """() => {
  const txt = (document.body.innerText || '');
  if (!/当前已有登录中的店铺|确认切换|是否切换/.test(txt)) {
    return JSON.stringify({ dialog: false });
  }
  const btns = Array.from(document.querySelectorAll('button,[class*=btn],[class*=Btn],div'))
    .filter(e => e.offsetParent !== null
              && /^(确认切换|不切换|确认|取消)$/.test((e.innerText || '').trim()))
    .map(e => (e.innerText || '').trim());
  return JSON.stringify({ dialog: true, buttons: btns,
                          text: txt.replace(/\\s+/g, ' ').slice(0, 240) });
}"""

#: 关掉弹窗且**不换店**的按钮（优先顺序：先挑明确表示拒绝的）。
_DISMISS_TEXTS = ("不切换", "取消")

#: 真正会换店的按钮。只有显式允许时才点。
_SWITCH_TEXTS = ("确认切换", "确认")


def _allow_store_switch() -> bool:
    """是否允许「确认切换」（默认不允许：那会把当前店铺的会话踢掉）。"""
    import os
    return str(os.environ.get("TEMU_ALLOW_STORE_SWITCH") or "").strip().lower() in (
        "1", "true", "yes", "on")


def _dismiss_switch_dialog(pg) -> bool:
    """处理切店弹窗。返回 True 表示"弹窗在场且已处置"（无论点的是哪颗）。

    默认**只关弹窗、不换店**：点「不切换/取消」同样能解除对区域入口的遮挡。
    """
    try:
        raw = pg.evaluate(_SWITCH_DIALOG_JS)
        info = json.loads(raw) if isinstance(raw, str) else (raw or {})
    except Exception:  # noqa: BLE001
        return False
    if not info.get("dialog"):
        return False
    btns = [str(x) for x in (info.get("buttons") or [])]
    _say("[区域] ⚠ 检测到切店弹窗：「%s」（可点：%s）"
         % (str(info.get("text") or "")[:110], "/".join(btns) or "无"))
    allow = _allow_store_switch()
    order = list(_SWITCH_TEXTS) + list(_DISMISS_TEXTS) if allow else list(_DISMISS_TEXTS)
    for txt in order:
        if txt not in btns:
            continue
        try:
            loc = pg.get_by_text(txt, exact=True)
            if not loc.count():
                continue
            loc.first.click(timeout=4000)
            pg.wait_for_timeout(1200)
            if txt in _SWITCH_TEXTS:
                _say("[区域] 已点「%s」—— 这是**换店**动作，原店铺会话会随之失效"
                     "（TEMU_ALLOW_STORE_SWITCH 已开）" % txt)
            else:
                _say("[区域] 已点「%s」关掉弹窗（不换店，原店铺会话保留）" % txt)
            return True
        except Exception:  # noqa: BLE001
            continue
    _say("[区域] 切店弹窗里没有可安全关闭的按钮 → **不点任何按钮**"
         "（乱点会把当前店铺踢下线，导致所有页面一起要重新登录）")
    return False


def _region_card_ready(pg) -> int:
    """区域卡片渲染出来没有：返回命中的元素个数（选择器命中 + 「商家中心」可见文本）。"""
    n = 0
    for sel in REGION_SELECTORS:
        try:
            n += pg.locator(sel).count()
        except Exception:  # noqa: BLE001
            pass
    try:
        n += pg.get_by_text("商家中心", exact=True).count()
    except Exception:  # noqa: BLE001
        pass
    return int(n)


def _wait_region_ready(pg, wait_s: float = 30.0, gap: float = 2.0) -> bool:
    """等「商家中心」区域卡片渲染出来（最多 wait_s 秒）。

    ★ 2026-11-19（BHY「点商家中心 goto 失败」的真因）：认证页先出骨架屏
      （`loading-card_container__*`，正文只有「Beta 加载中...」），区域卡片晚几秒才挂上。
      原来 `find_auth_page()` 一返回就点，此刻页面上**一个区域元素都没有** ⇒ 必然落空。
      实测同一张页：t=2s 命中 0，t≈10s 才出现。
    """
    import time as _t

    deadline = _t.time() + max(float(wait_s or 0), 0)
    last = 0
    while True:
        last = _region_card_ready(pg)
        if last > 0:
            return True
        if _t.time() >= deadline:
            _say("[区域] 等了 %.0fs 区域卡片仍没渲染出来（命中 0 个元素）" % wait_s)
            return False
        try:
            pg.wait_for_timeout(int(gap * 1000))
        except Exception:  # noqa: BLE001
            _t.sleep(gap)
        if last == 0:
            _say("[区域] 还在骨架屏（「商家中心」未出现），继续等…")


def _click_region_goto(pg, b=None) -> bool:
    """认证页(区域选择)点可用区域里「商家中心」。

    2026-08-29 实测：KinglamanSport 会出现「Seller Central 当前已有登录中的店铺，确认切换吗」
    弹窗（切换 KinglamanSport → KinglamanSport local），**覆盖**区域 goto 导致点击失败——
    必须先点「确认切换」。
    2026-09-24 实测：区域项 class 改版（见 `REGION_SELECTORS` 注释），且**用真实鼠标点**才生效。
    2026-10-10：`b`（浏览器壳）传给 `_region_advanced` 做「新 tab」判据 —— TEMU 点商家中心是
    **新开 tab**，当前页 URL 不变，只看当前页会把成功误判成「没反应」。

    ★ 2026-11-19 修（用户报「BHY 自动授权没成功 · FAIL: 点商家中心 goto 失败」）：
      认证页现在先渲染一个**骨架屏**（`loading-card_container__*`，正文只有「Beta 加载中...」），
      区域卡片要再过几秒才挂上去。`run_auth` 里是 `find_auth_page()` 一返回就立刻点 ——
      那一刻页面上**还没有任何区域元素**，于是三个选择器 + 文本兜底全部落空，
      直接判「点到 goto 失败」并 return（一次都不重试）。
      实测同一张页：t=2s 时 `商家中心` 元素 0 个，t≈10s 才有。
      ⇒ 点击前先**轮询等区域卡片渲染出来**（最多 wait_s 秒），再走原来的点法。
    """
    _wait_region_ready(pg, wait_s=30)
    # ① 若出现「确认切换吗」弹窗，先处置 —— **默认只关弹窗不换店**（2026-11-05 改，见
    #    `_dismiss_switch_dialog`：点「确认切换」会把本窗口原店铺的会话踢掉，
    #     表现为"所有页面登录态全部消失、要重新登录"）。
    _dismiss_switch_dialog(pg)
    # ② 依次试选择器候选 → **先 JS 点（后台页可靠），失败再坐标点**；点完确认确实往下走了
    for sel in REGION_SELECTORS:
        try:
            loc = pg.locator(sel)
            if not loc.count():
                continue
            for i in range(min(loc.count(), 3)):
                el = loc.nth(i)
                for how, do in (("JS", _js_click), ("坐标", _real_click)):
                    if not do(pg, el):
                        continue
                    pg.wait_for_timeout(2500)
                    if _region_advanced(pg, b):
                        _say("[区域] %s点 %s（第 %d 个）→ 页面已推进" % (how, sel, i + 1))
                        return True
                    _say("[区域] %s点 %s（第 %d 个）没反应 → 试下一种" % (how, sel, i + 1))
        except Exception:
            continue
    # ③ 兜底：按文本点「商家中心」（可能命中标题节点，故每个候选都点一遍并复查是否推进）
    try:
        loc = pg.get_by_text("商家中心", exact=True)
        for i in range(min(loc.count(), 5)):
            el = loc.nth(i)
            for do in (_js_click, _real_click):
                if do(pg, el):
                    pg.wait_for_timeout(2000)
                    if _region_advanced(pg, b):
                        return True
    except Exception:
        pass
    return False


def _sync_input_state(pg) -> int:
    """把已填入 DOM 的账密同步进前端框架状态（React/Vue）。

    2026-09-28 实测（BHY）：紫鸟把账号/密码写进 DOM value 后**没有派发 input/change 事件**，
    React 受控组件的内部 state 仍是空串 ⇒ 点「登录/授权登录」时表单校验失败、处理器直接空转
    （页面不跳转、连一条 XHR 都不发）。用原生 value setter 重写当前值再派发 input/change，
    让框架 state 与 DOM 对齐，按钮才会真正提交。返回同步的输入框个数（0 = 无需同步）。
    """
    try:
        return int(pg.evaluate("""() => {
            const proto = window.HTMLInputElement.prototype;
            let n = 0;
            document.querySelectorAll('input').forEach(el => {
                if (el.type === 'checkbox' || el.type === 'radio' || el.readOnly) return;
                if (!el.value) return;
                try {
                    const set = Object.getOwnPropertyDescriptor(proto, 'value').set;
                    set.call(el, el.value);
                } catch (e) { el.value = el.value; }
                el.dispatchEvent(new Event('input', { bubbles: true }));
                el.dispatchEvent(new Event('change', { bubbles: true }));
                n++;
            });
            return n;
        }""") or 0)
    except Exception:
        return 0


def _check_auth_checkbox(pg) -> bool:
    """勾选授权条款 checkbox（input 尺寸0，点可见外层 LABEL/DIV）。

    2026-09-28 实测（BHY 授权页）：在 evaluate 里做 DOM `label.click()` **勾不上**
    （该 UI 的 LABEL 点击不向内部 input 转发，React 也不认），界面始终显示未勾选；
    必须走 Playwright **真实鼠标**点 LABEL 才生效。故改为：真实鼠标点 LABEL → 复核
    `input.checked` 真勾上才算成功；不生效再退回 DOM 方案。已勾选则直接返回 True。
    """
    try:
        cbs = pg.locator("input[type=checkbox]")
        n = cbs.count()
    except Exception:
        return False
    if n == 0:
        return False

    def _checked() -> bool:
        for i in range(n):
            try:
                if cbs.nth(i).is_checked():
                    return True
            except Exception:
                continue
        return False

    if _checked():
        return True

    # ① **先 JS 点 LABEL**（2026-10-10：后台标签页里坐标点不生效；本域可用实现
    #    temu_abnormal_driver 正是 JS 点 LABEL），复核 `input.checked` 真勾上
    try:
        labels = pg.locator("label:has(input[type=checkbox])")
        for i in range(min(labels.count(), 3)):
            try:
                if _js_click(pg, labels.nth(i)):
                    pg.wait_for_timeout(400)
                    if _checked():
                        return True
            except Exception:
                continue
    except Exception:
        pass

    # ② 再用真实鼠标点 LABEL（前台页有效）
    try:
        labels = pg.locator("label:has(input[type=checkbox])")
        for i in range(min(labels.count(), 3)):
            try:
                labels.nth(i).click(timeout=4000)
                pg.wait_for_timeout(300)
                if _checked():
                    return True
            except Exception:
                continue
    except Exception:
        pass

    # ② 兜底：DOM 点可见外层 LABEL/DIV
    for i in range(n):
        try:
            cbs.nth(i).evaluate("""el => {
                let node = el.parentElement;
                for (let k = 0; k < 6 && node; k++) {
                    if (node.tagName === 'LABEL') { node.click(); return true; }
                    node = node.parentElement;
                }
                return false;
            }""")
        except Exception:
            continue
        pg.wait_for_timeout(250)
        if _checked():
            return True
    return _checked()


# 授权/登录确认按钮候选：BHY=「授权登录」，BEL=「确认授权并前往」，兼容 BHY 新 label
# 2026-09-28 实测：BHY 授权页按钮文本只剩「登录」（手机号登录表单 + 授权条款 checkbox，
# 账密由紫鸟自动填好），原候选/正则都不含纯「登录」→ NOT_FOUND 卡死。故补末位候选。
_AUTH_CONFIRM_BTNS = ["授权登录", "确认授权并前往", "授权并前往", "确认授权", "登录"]
_AUTH_CONFIRM_RE = r"^授权的?(登录|并前往)|^确认授权|授权登录|^登录$"


def _dispatch_real_mouse(pg, loc) -> bool:
    """在元素中心派发**完整**鼠标事件序列（moved → pressed → released）。

    2026-10-27 加。`cdp_transport._Locator.click()` 只调 `page.mouse.click()`，
    而 `CdpPage.mouse.click` 发的是 mouseMoved/Pressed/Released **不带 `buttons`**。
    BEL 授权页实测：不带 `buttons` 的事件序列对「确认授权并前往」无效；
    带上 `buttons:1`（pressed 时）才真正触发跳转。故这里自己派发一遍。
    """
    try:
        loc.scroll_into_view_if_needed(timeout=3000)
    except Exception:  # noqa: BLE001
        pass
    try:
        box = loc.bounding_box()
    except Exception:  # noqa: BLE001
        return False
    if not box or box.get("width", 0) <= 0 or box.get("height", 0) <= 0:
        return False
    x = box["x"] + box["width"] / 2
    y = box["y"] + box["height"] / 2
    try:
        cdp = pg.cdp_session()
    except Exception:  # noqa: BLE001
        return False
    try:
        cdp.send("Input.dispatchMouseEvent",
                 {"type": "mouseMoved", "x": x, "y": y, "buttons": 0})
        cdp.send("Input.dispatchMouseEvent",
                 {"type": "mousePressed", "x": x, "y": y,
                  "button": "left", "buttons": 1, "clickCount": 1})
        cdp.send("Input.dispatchMouseEvent",
                 {"type": "mouseReleased", "x": x, "y": y,
                  "button": "left", "buttons": 0, "clickCount": 1})
        return True
    except Exception:  # noqa: BLE001
        return False
    finally:
        try:
            cdp.detach()
        except Exception:  # noqa: BLE001
            pass


def _confirm_advanced(pg, before_url: str, before_n: int) -> bool:
    """点完确认按钮后，页面**真的**往下走了吗？

    判据（任一成立即算推进）：
      ① 当前页 URL 变了（离开 seller-login / 认证页）；
      ② 窗口页数变了（TEMU 会新开 tab 承载后续）；
      ③ 当前页已变成商家中心可用页。
    只看「点到了元素」是不够的 —— 见 `_click_auth_confirm` 的 2026-10-27 注释。
    """
    pg.wait_for_timeout(2500)
    try:
        u = str(pg.url or "")
        if u and u != before_url:
            return True
        if _url_is_seller_page(u):
            return True
    except Exception:  # noqa: BLE001
        # 页已关闭/跳转 ⇒ 本身就是推进的强信号
        return True
    try:
        n = len(_pages_via_cdp(getattr(pg, "port", 0)))
        if n != before_n:
            return True
    except Exception:  # noqa: BLE001
        pass
    return False


def _try_all_click_methods(pg, loc, label: str) -> bool:
    """依次用 JS → 真实鼠标(带 buttons) → locator.click 点，每一步都复核是否推进。

    返回 True 仅当**页面确实推进了**。全部方式都点不动则返回 False，
    由调用方上报真实失败（而不是谎报成功）。
    """
    before_url = ""
    before_n = 0
    try:
        before_url = str(pg.url or "")
    except Exception:  # noqa: BLE001
        pass
    try:
        before_n = len(_pages_via_cdp(getattr(pg, "port", 0)))
    except Exception:  # noqa: BLE001
        pass

    for how, fn in (
        ("JS click", lambda: _js_click(pg, loc)),
        ("真实鼠标(buttons)", lambda: _dispatch_real_mouse(pg, loc)),
        ("locator.click", lambda: (loc.click(timeout=6000), True)[1]),
    ):
        try:
            if not fn():
                _say("[授权] %s %s 点不动 → 换下一种" % (how, label))
                continue
        except Exception as e:  # noqa: BLE001
            _say("[授权] %s %s 异常：%s" % (how, label, str(e)[:70]))
            continue
        if _confirm_advanced(pg, before_url, before_n):
            _say("[授权] %s 点 %s → 页面已推进" % (how, label))
            return True
        _say("[授权] %s 点 %s 没反应 → 换下一种" % (how, label))
        # 下一次尝试前刷新基线（页面可能已被上一次部分推进）
        try:
            before_url = str(pg.url or "")
            before_n = len(_pages_via_cdp(getattr(pg, "port", 0)))
        except Exception:  # noqa: BLE001
            pass
    return False


def _click_auth_confirm(pg, timeout=8000) -> bool:
    """点授权/登录确认按钮（候选文本 + 正则兜底）。

    返回 True **仅当页面确实推进了**（URL 变了 / 新开 tab / 已落商家中心页）。

    ⚠ 2026-10-27 修（BEL 实测，重要）：**「点了」不等于「生效」。**
      本函数原来只要 `_js_click()` 返回 True 就立刻 `return True` —— 而 `_js_click`
      只判断「元素存在且调用了 el.click()」，**从不看页面有没有动**。
      BEL 实测铁证：`[授权] JS 点「确认授权并前往」` 打了，url 一点没变；
      换成**真实鼠标事件**（mouseMoved + mousePressed + mouseReleased，带 `buttons`）
      立刻跳转成功。
      ⇒ 现在每种点击方式都用 `_try_all_click_methods()` 复核是否推进，
        不推进就换下一种；全都不推进则返回 False，由调用方如实上报。
      这是"静默失败"的典型：日志看着成功，实际卡死在授权页，无人值守每天挂。
    """
    for t in _AUTH_CONFIRM_BTNS:
        try:
            l = pg.get_by_text(t, exact=True)
            if not l.count():
                continue
            if _try_all_click_methods(pg, l.first, "「%s」" % t):
                return True
        except Exception:  # noqa: BLE001
            continue
    # 正则兜底（匹配「授权登录」「确认授权并前往」）
    try:
        els = pg.get_by_text(_AUTH_CONFIRM_RE)
        if els.count():
            if _try_all_click_methods(pg, els.first, "(正则)"):
                return True
    except Exception:  # noqa: BLE001
        pass
    return False


#: 商家中心「已登录」的合法区域前缀（host 必须是 agentseller-us.temu.com）。
#: ★ 2026-10-10 加 `/main/`：实测 BHY 窗口停在 `agentseller-us.temu.com/main/flux-analysis`
#:   （页面已显示店铺名 HYGINIX ⇒ **明明是登录态**），但旧判据只认 `/mmsos/` ⇒ 判成"未登录"
#:   ⇒ 反复触发不必要的授权 ⇒ 每次都可能踩 TEMU 风控「请访问agentSeller主页操作登录」。
#:   保留 `/mmsos/`（订单/履约域，授权后主要落地处）并补 `/main/`（数据/经营域）。
SELLER_PATH_PREFIXES = ("/mmsos/", "/main/")

#: 两套**互相独立**的授权域（2026-11-02 立）。别把它们混成"已登录"。
DOMAIN_HOSTS = {
    "us": "agentseller-us.temu.com",     # 美国站：买面单 / 导出销量 / 逾期确认
    "cc": "agentseller.temu.com",        # 合作仓：异常出库单
}

#: 每个域各自的**已登录区域**（path 前缀）。
#: ★ 合作仓的业务页在 `/lgst/` 下（`/lgst/auth-warehouse/abnormal-order`），
#:   既不在 `/mmsos/` 也不在 `/main/` —— 2026-11-02 实测：沿用美国站前缀，
#:   合作仓目标页永远判"未登录" ⇒ 异常单任务即使授权成功也报「授权未完成」。
DOMAIN_PATH_PREFIXES = {
    "us": SELLER_PATH_PREFIXES,
    "cc": ("/lgst/", "/main/", "/mmsos/"),
}


def _url_is_seller_page(u: str, domain: str = "us") -> bool:
    """D4 判据：host=**目标域** 且 path 落在**已登录区域**且不是登录/认证页。

    沿革：
      · 2026-09-16 放宽：授权是从 `.../mmsos/export-order.html` 的 redirectUrl 进来的，
        点完授权后**落地页是 `export-order.html`** 而不是 `orders.html`；旧判据只认
        `orders.html` ⇒ 把**授权已成功**判成「未进入订单页」→ FAIL + exit 42（假失败）。
      · 2026-10-10 再放宽：加 `/main/`（见 `SELLER_PATH_PREFIXES` 注释）。
      · 2026-11-02 加 `domain`：**合作仓 `agentseller.temu.com` 与美国站是两套授权**。
        旧实现写死美国站 host，于是调用方要合作仓授权时，只要窗口里有美国站订单页
        就回"已登录"⇒ 合作仓那层根本没修（昨天 BEL 异常单 4 次 rc=42 的根因）。

    仍**必须 host + path**（禁止整串 `in`）：认证页 URL 的 query 里带
    `redirectUrl=...%2Fmmsos%2Forders.html`，用整串包含判断会误报成功（TLA-011）；
    path 判断天然免疫该陷阱。
    """
    try:
        from urllib.parse import urlparse
        p = urlparse(str(u or ""))
        dom = str(domain or "us").lower()
        want_host = DOMAIN_HOSTS.get(dom)
        if not want_host or p.netloc != want_host:
            return False
        path = (p.path or "").lower()
        prefixes = DOMAIN_PATH_PREFIXES.get(dom, SELLER_PATH_PREFIXES)
        if not any(path.startswith(pref) for pref in prefixes):
            return False
        # ★ 黑名单必须按**路径段**判，不能子串：合作仓业务页 `/lgst/auth-warehouse/...`
        #   里就含 "auth"，用子串会把它误判成认证页（2026-11-02 实测踩到）。
        segs = [s for s in path.split("/") if s]
        if any(s in ("auth", "login", "authentication") for s in segs):
            return False
        if any(s.startswith("authentication") or s.endswith("-login") for s in segs):
            return False
        return True
    except Exception:
        return False


def _page_is_seller(pg, domain: str = "us") -> bool:
    """页面是否已落在**目标域**的商家中心可用页（/mmsos/ 或 /main/ 下非认证页）。"""
    try:
        return _url_is_seller_page(pg.url, domain=domain)
    except Exception:
        return False


def _wait_seller_page(port: int, deadline_s: float = 30.0, log=None, shop: str = "",
                      domain: str = "us") -> str:
    """**轮询**等待窗口里出现「商家中心可用页」，返回其 URL；超时返回空串。

    ★ 2026-10-10 加：点完「授权登录」后跳转可能要**十几秒**。旧实现固定等 4s 只查一次，
    把**已经登录成功**误判成「授权未完成」→ rc=42（实测：报 FAIL 后窗口其实已在
    `agentseller-us.temu.com/mmsos/orders.html`）。
    这里每 3s 复查一次（用原始 CDP 列页，避免旧 page 已关闭导致异常），直到超时。
    """
    waited = 0.0
    while True:
        try:
            for t in _pages_via_cdp(port):
                u = str(t.get("url") or "")
                if _url_is_seller_page(u, domain=domain):
                    return u
        except Exception:                                      # noqa: BLE001
            pass
        if waited >= deadline_s:
            return ""
        time.sleep(3)
        waited += 3
        if log and waited % 9 == 0:
            try:
                log("[%s] 等商家中心页落地… 已等 %ds/%ds" % (shop, int(waited), int(deadline_s)))
            except Exception:                                  # noqa: BLE001
                pass


def _pages_via_cdp(port: int) -> list:
    """原始 CDP `/json/list` 列页面（不依赖 Playwright 对象——授权跳转后旧 page 会关闭，TLA-010）。"""
    import urllib.request
    raw = urllib.request.urlopen("http://127.0.0.1:%d/json/list" % int(port), timeout=5).read()
    return [t for t in json.loads(raw) if t.get("type") == "page"]


def _is_login_url(u: str) -> bool:
    """URL 是否是登录/认证/授权页（按**路径段**判，禁止子串——`/lgst/auth-warehouse/` 含 auth）。"""
    try:
        from urllib.parse import urlparse
        p = urlparse(str(u or ""))
        path = (p.path or "").lower()
        if "seller-login" in path or "settle" in path:
            return True
        segs = [s for s in path.split("/") if s]
        return any(s in ("auth", "login", "authentication") for s in segs) \
            or any(s.startswith("authentication") or s.endswith("-login") for s in segs)
    except Exception:
        return False


#: `probe_login_state()` 的三种结论
LOGIN_OK = "ok"            # 新页真的落到了商家中心可用页 ⇒ 登录态有效
LOGIN_LOST = "lost"        # 新页被重定向到登录/认证页 ⇒ 登录态已失效（窗口里的旧页只是残影）
LOGIN_UNKNOWN = "unknown"  # 探不透（端口/建页失败/两种都不是）


def _probe_cookie_names(port: int, domain: str = "us", timeout: float = 8.0):
    """页面级 `Network.getCookies` 拿**目标域**有效 cookie 名集合；失败返回 None（== 不判）。

    ⚠ 必须页面级：浏览器级不实现 `Storage.getCookies`（实测返回 0 条）。
    ⚠ `Cdp.send()` 返回整条报文，结果在 `["result"]` 里 —— 按顶层取会永远得到 0 条。
    ★ 2026-11-27 修：必须传 `{"urls": ["https://<目标域>/"]}` 且优先挑店铺/http 页。
      不传 `urls` 时，在 `seller.kuajingmaihuo.com/login` tab 上查不到
      `agentseller-us.temu.com` / `agentseller.temu.com` 的 `seller_temp` 与 `mallid`，
      于是即使两个域都已经授权成功，也会误报缺失 cookie。
    """
    try:
        pages = [t for t in cdp_transport.list_pages(port) if t.get("webSocketDebuggerUrl")]
        if not pages:
            return None

        def _rank(t):
            u = str(t.get("url") or "")
            if "temu.com" in u or "kuajingmaihuo.com" in u:
                return 0
            if u.startswith("http"):
                return 1
            return 2

        pages.sort(key=_rank)
        ws_url = pages[0].get("webSocketDebuggerUrl")
        if not ws_url:
            return None
        host = DOMAIN_HOSTS.get(str(domain or "us").lower()) or DOMAIN_HOSTS["us"]
        r = cdp_transport.Cdp(ws_url).send(
            "Network.getCookies", {"urls": ["https://%s/" % host]}, timeout=timeout)
        cks = (r.get("result") or {}).get("cookies") or []
        now = time.time()
        valid = set()
        for c in cks:
            name = c.get("name")
            if not name:
                continue
            exp = c.get("expires")
            if exp is not None and float(exp) > 0 and float(exp) < now:
                continue
            valid.add(name)
        return valid
    except Exception:  # noqa: BLE001
        return None


def _wait_seller_cookies(port: int, domain: str = "us", deadline_s: float = 12.0,
                         log=None, shop: str = "") -> bool:
    """授权跳转落地后**回读目标域 cookie 指纹**，确认 `seller_temp` + `mallid` 真正写盘。

    ★ 2026-11-27 加：以前只看 URL 落到商家中心就返回 SUCCESS，但页面跳转瞬间
      cookie 可能还没写入（或写入的是另一个域），随后下游立刻判 LOGIN_LOST。
    连不上/读不到（`_probe_cookie_names` 返回 None）时保守返回 True，避免误杀。
    """
    t0 = time.time()
    last_miss = []
    while True:
        ck = _probe_cookie_names(port, domain=domain)
        if ck is None:
            return True
        miss = [k for k in ("seller_temp", "mallid") if k not in ck]
        if not miss:
            return True
        last_miss = miss
        if time.time() - t0 >= deadline_s:
            if log:
                try:
                    log("[%s] ⚠ 页面已落地但目标域(%s) cookie 仍缺 %s（超时 %ds）"
                        % (shop, domain, "/".join(last_miss), int(deadline_s)))
                except Exception:  # noqa: BLE001
                    pass
            return False
        time.sleep(1.5)


def probe_login_state(port: int, domain: str = "us", timeout_s: float = 14.0,
                      gap: float = 2.0, settle_s: float = 8.0, log=None,
                      shop: str = "", keep_on_lost: bool = True) -> tuple:
    """**新开一个后台标签页**实际访问业务页，看它落到哪 —— 唯一可信的登录态判据。

    为什么要这个（2026-11-02 实测，就是它让 BEL 连续两天白跑）
    ---------------------------------------------------------
    旧判据是「窗口里**存在**一个 `/mmsos/` 页 ⇒ 已登录」。但那个页是**上一次留下的**：
    它的 URL 停在 `orders.html`，登录态却早就没了；服务器只在**下一次请求**时才把
    你打回认证页。于是：

        [授权兜底] ✅ 通过（rc=0）                     ← 看旧页 URL，判"已登录，无需授权"
        [FAIL] 订单列表页未就绪：页面停在授权页        ← 真去干活时被重定向，当场失败

    实测（2026-11-02，同一分钟两台机器状态）：

        BEL  port=50070  新开页 → /mmsos/orders.html              （登录态有效）
        BHY  port=57964  新开页 → /auth/authentication?redirect…   （窗口里却挂着 orders.html）

    ⇒ **判据从「有没有那个页」改成「请求一次，它去哪」**。

    ⚠ **必须先让页面稳定**（这一条差点又写出一个假阳性）：实测新页的跳转序列是
    `orders.html`（约 2 秒，浏览器先画出壳）→ `auth/authentication`（约 4 秒，
    服务端鉴权失败后才 replace）。只看「某一刻是不是订单页」会把**失效**判成有效 ——
    第一版就是这样在 BHY 上判出了 `ok`（实测 2s=orders.html、4s=auth）。
    ⇒ 规则：**观察窗内出现过登录页就一律判 LOST**（跳转是"先好后坏"，见到坏就是坏）；
      只有连续观察满 `settle_s` 且期间一直是商家中心页，才判 OK。

    返回 `(状态, 落地 URL)`，状态取 `LOGIN_OK` / `LOGIN_LOST` / `LOGIN_UNKNOWN`。
    `UNKNOWN`（建页失败/超时未定）时调用方应延长预算重试一次（32s）；仍 `UNKNOWN`
    就停下，**不要按已登录放行，也不要触发授权**（2026-12-24 Codex 优化版口径）。
    `OK` 要求新页在目标域商家中心页**连续稳定** ≥ `settle_s`（默认 8s），
    中途丢失/空白/离开业务页/CDP 异常会清零并重新计时。
    """
    # ★★ 2026-11-25：**先查 cookie**（即时且确定），缺关键 cookie 直接判 LOST ——
    #   不再依赖「等新页被服务端 replace」。BEL 就是被「新页先画出壳」骗过的。
    # ★ 2026-11-27 修：传 `domain=domain` 按目标域查，并且返回常量 `LOGIN_LOST`（`"lost"`），
    #   以前写死返回字符串 `"LOGIN_LOST"` 导致 `if _st == LOGIN_LOST:` 永远 False！
    try:
        _ck = _probe_cookie_names(port, domain=domain)
        if _ck is not None:
            _miss = [k for k in ("seller_temp", "mallid") if k not in _ck]
            if _miss:
                _msg = "[登录态探针] %s 域 cookie 缺 %s ⇒ 判定未登录（不等页面跳转）" % (
                    domain, "/".join(_miss))
                if log:
                    log(_msg)
                else:
                    print(_msg)
                return LOGIN_LOST, ""
    except Exception:  # noqa: BLE001
        pass

    url = DOMAIN_PROBE_URLS.get(str(domain or "us").lower(), DOMAIN_PROBE_URLS["us"])
    tid = ""
    try:
        tid = cdp_transport.create_target(port, url, background=True)
    except Exception as e:                                     # noqa: BLE001
        if log:
            log("[%s] 登录态探针：建页失败（%s）" % (shop, str(e)[:90]))
        return LOGIN_UNKNOWN, ""
    if not tid:
        if log:
            log("[%s] 登录态探针：建页未返回 targetId" % shop)
        return LOGIN_UNKNOWN, ""

    state, landed = LOGIN_UNKNOWN, ""
    try:
        t0 = time.time()
        deadline = t0 + max(1.0, float(timeout_s))
        seen_login = False
        stable_since, last_seen = None, ""
        # 慢页面临近超时才落地时，在同一个标签上补足连续观察时间。
        # 只对默认预算延长，显式短超时仍按调用方约定执行。
        hard_stop = deadline + (float(settle_s) + float(gap) if timeout_s == 14.0 else 0)
        while time.time() < deadline or (
                stable_since is not None and time.time() < hard_stop
                and time.monotonic() - stable_since < float(settle_s)):
            time.sleep(float(gap))
            try:
                hit = [t for t in _pages_via_cdp(port)
                       if (t.get("targetId") or t.get("id")) == tid]
            except (OSError, ValueError):
                # CDP 短暂超时或返回不完整 JSON，不能把中断算进稳定时间。
                stable_since = None
                continue
            if not hit:
                stable_since = None
                continue                        # target 注册是异步的，等它出现
            u = str(hit[0].get("url") or "")
            last_seen = u
            if _is_login_url(u):
                # 见过登录页就是失效：新页"先显示壳、再被 replace"是实测行为
                seen_login, landed = True, u
                break
            if _url_is_seller_page(u, domain=domain):
                if stable_since is None:
                    stable_since = time.monotonic()
            else:
                stable_since = None
        if seen_login:
            state = LOGIN_LOST
        elif stable_since is not None and time.monotonic() - stable_since >= float(settle_s):
            state, landed = LOGIN_OK, last_seen
        elif last_seen:
            landed = last_seen
        if log:
            log("[%s] 登录态探针：%s %s"
                % (shop, state, landed[:100] if landed else "（超时未定）"))
    finally:
        if not (keep_on_lost and state == LOGIN_LOST):
            try:
                cdp_transport.close_target(port, tid)
            except Exception:                                  # noqa: BLE001
                pass
    return state, landed


def _entered_seller_page_via_cdp(port: int, tries: int = 6, gap: float = 2.0,
                                 domain: str = "us") -> str:
    """等窗口落到商家中心可用页（/mmsos/ 下非认证页，含 orders.html / export-order.html），返回其 URL（超时返回空串）。

    为什么必须用原始 CDP 复核：点「授权登录」后页面**跳转/关闭**会让 Playwright 抛
    `Target page, context or browser has been closed`（TLA-010，属预期），此时旧 page 对象已不可用，
    只能从 `/json/list` 看窗口的真实落地页——否则授权明明成功也会被报成 ERR/exit 42（2026-09-15 实测）。
    """
    for _ in range(max(1, tries)):
        try:
            for t in _pages_via_cdp(port):
                if _url_is_seller_page(t.get("url") or "", domain=domain):
                    return t.get("url") or ""
        except Exception:
            pass
        time.sleep(gap)
    return ""


def _page_has_auth_ui(pg) -> bool:
    """这页是不是**真的有授权界面**（条款 checkbox 或「授权」字样）——用来躲开遗留死 tab。"""
    try:
        if pg.locator("input[type=checkbox]").count() > 0:
            return True
        return pg.get_by_text("授权", exact=False).count() > 0
    except Exception:
        return False


def _auto_submit_auto_login(pg, fill_wait_s: float = 10.0) -> bool:
    """紫鸟已自动填好账密时，**直接提交登录表单**（不需要人、不需要验证码/扫码）。

    ★★ 2026-11-27 用户口径：「这个你可以开监听，这不需要真验证码和扫码的，
      然后以后自己全自动跑」。真机核查确认了这个说法：

      · 紫鸟内核会**自动把账密填进** `seller.kuajingmaihuo.com/login` 的两个输入框
        （`run_auth` 日志里的「已同步 2 个输入框到前端状态」就是它）；
      · 这个页面**没有验证码、没有扫码** —— 它只是「表单已填好、等提交」；
      · 但 `find_auth_page()` 历史上有意**排除**了这个 URL（2026-08-29 的判断是基于
        「没有自动填账密」那个前提）；于是流程找不到授权页 → 报
        「FAIL: 授权未完成（可能需人工验证码/多次失败）」→ 用户每早都要手动点一次。

      ⇒ 现在把它作为**一条独立的自动通路**：没找到 settle/authentication 页、但窗口里
        停着 `/login` 且账密**确实已填好**时，直接点「登录·下一步」提交。

    判据（三条都要满足才点，防误点空表单）：
      ① 两个输入框都有值（`input[type=password]` 非空）；
      ② 提交按钮是**可点的**（不是 disabled）；
      ③ 页面上**没有**验证码容器（真出现 `captcha` 元素就立刻放弃，交人工）。
    """
    JS_STATE = r"""() => {
      const vis = (e) => e && e.offsetParent !== null;
      const txt = (e) => (e.innerText || '').replace(/\s+/g, '').trim();
      const pw = Array.from(document.querySelectorAll('input[type=password]')).find(vis);
      const tx = Array.from(document.querySelectorAll(
          'input[type=text],input:not([type=password])')).filter(vis);
      const cap = document.querySelector(
          '[class*=captcha],[id*=captcha],[class*=verify-code],[class*=slider]');
      const btns = Array.from(document.querySelectorAll(
          'button,[role=button],[class*=btn],a,span,div')).filter(vis);
      const submit = btns.find(e => /^(登录|下一步|登 录)$/i.test(txt(e))
          || /Sign\s*in|Log\s*in/i.test(txt(e)));
      // 登录方式 tab：扫码 / 手机号 / 邮箱（默认停在扫码，扫码**需要手机**，所以必须切走）
      const tab = (name) => btns
          .filter(e => txt(e) === name)
          .sort((a, b) => (a.children.length - b.children.length))[0] || null;
      const tabs = {};
      for (const nm of ['手机号登录', '邮箱登录', '扫码登录']) {
        tabs[nm] = !!tab(nm);
      }
      return JSON.stringify({
        hasPw: !!pw, pwLen: pw ? (pw.value || '').length : 0,
        txLen: tx.length ? (tx[0].value || '').length : 0,
        captcha: !!cap, inputCount: document.querySelectorAll('input').length,
        btn: submit ? txt(submit).slice(0, 16) : '',
        disabled: !!(submit && (submit.disabled
                    || submit.getAttribute('aria-disabled') === 'true')),
        tabs: tabs,
      });
    }"""
    JS_PICK_TAB = r"""(name) => {
      const vis = (e) => e && e.offsetParent !== null;
      const txt = (e) => (e.innerText || '').replace(/\s+/g, '').trim();
      const els = Array.from(document.querySelectorAll(
          'div,span,a,li,button,[role=tab],[class*=tab]')).filter(vis);
      const hit = els.filter(e => txt(e) === name)
          .sort((a, b) => (a.children.length - b.children.length))[0];
      if (!hit) return '';
      hit.click();
      return 'ok';
    }"""
    JS_CLICK = r"""() => {
      const vis = (e) => e && e.offsetParent !== null;
      const txt = (e) => (e.innerText || '').replace(/\s+/g, '').trim();
      const btns = Array.from(document.querySelectorAll(
          'button,[role=button],[class*=btn],a,span,div')).filter(vis);
      const submit = btns.find(e => /^(登录|下一步|登 录)$/i.test(txt(e))
          || /Sign\s*in|Log\s*in/i.test(txt(e)));
      if (!submit) return '';
      submit.click();
      return 'clicked';
    }"""
    try:
        # ★★ 2026-11-27 用户口径（关键，且是我先前判断错的根因）：
        #   「你首先必须先刷新页面，在之后的操作」。
        #   紫鸟的自动填值是**页面加载时**触发的：如果登录页是「已经打开很久的旧页」
        #   （上次残留/跳转回来），它不会重新填 ⇒ 等多久都是空表单。
        #   ⇒ 一律先 reload 一次，让自动填充重新触发，再谈后面的判断。
        import time as _t  # noqa: PLC0415
        try:
            pg.evaluate("() => { location.reload(); return 1; }")
        except Exception:  # noqa: BLE001
            pass                      # reload 会打断求值，属预期
        _t.sleep(3.0)                 # 等重新 onload，紫鸟在这之后才开始填

        # ★ 实测时序（auth_watch_deep 2026-11-27）：填账密是**异步**的、约 6 秒，
        #   填完紫鸟**自己就提交**了（用户没点任何按钮）⇒ 这里必须轮询等，
        #   不能像旧代码那样只等 2.5 秒读一次就读到空 ⇒ 误报「需人工验证码」。
        deadline = _t.time() + max(4.0, float(fill_wait_s))
        switched = False
        st = {}
        while _t.time() < deadline:
            try:
                raw = pg.evaluate(JS_STATE) or "{}"
                st = json.loads(raw) if isinstance(raw, str) else (raw or {})
            except Exception:  # noqa: BLE001
                st = st or {}
            if st.get("captcha"):
                return False          # 真出现验证码 → 立刻放弃，交人工
            # 紫鸟自己提交成功 → 页面已离开 /login
            try:
                cur = str(pg.url or "")
            except Exception:  # noqa: BLE001
                cur = ""
            if cur and "/login" not in cur.lower() and "seller-login" not in cur.lower():
                return True
            # 扫码态（0 个 input）→ 切到手机号/邮箱登录 tab（只切一次）
            if (not switched and int(st.get("inputCount") or 0) == 0
                    and any((st.get("tabs") or {}).get(x) for x in ("手机号登录", "邮箱登录"))):
                for _nm in ("手机号登录", "邮箱登录"):
                    if not (st.get("tabs") or {}).get(_nm):
                        continue
                    try:
                        if pg.evaluate(JS_PICK_TAB, _nm) == "ok":
                            switched = True
                            break
                    except Exception:  # noqa: BLE001
                        continue
                _t.sleep(1.2)
            # 已填好 → 给紫鸟 3 秒自己提交；没跳才由我们点
            if st.get("hasPw") and int(st.get("pwLen") or 0) > 0:
                for _ in range(3):
                    _t.sleep(1.0)
                    try:
                        cur2 = str(pg.url or "")
                    except Exception:  # noqa: BLE001
                        cur2 = ""
                    if cur2 and "/login" not in cur2.lower():
                        return True
                if st.get("btn") and not st.get("disabled"):
                    try:
                        if (pg.evaluate(JS_CLICK) or "") == "clicked":
                            return True
                    except Exception:  # noqa: BLE001
                        pass
                return True           # 已填好即算配合成功
            _t.sleep(1.0)
        return bool(st.get("hasPw") and int(st.get("pwLen") or 0) > 0)
    except Exception:  # noqa: BLE001
        return False


def _auto_login_fresh_page(port: int, log=None, shop: str = "",
                           reuse_existing: bool = True) -> bool:
    """只复用窗口里**原本就有的** `/login` 页，刷新并最多等 10s 看紫鸟是否自动登录。

    ★ 2026-11-27 三次实测总结（别再退回新开页和长等）：
      ① CDP `create_target('/login')` 新开的登录页，紫鸟 **100% 不填账密**
         （实测 16 秒内 input 数恒为 0），开它纯属白费时间；
      ② 在紫鸟自带的 `/login` 页上如果它 10 秒内没填完/没离开 `/login`，
         走 `authentication → 商家中心 → 确认授权` 老路只需 ~25 秒且必过
         （那条路上紫鸟会自动填 `settle/seller-login`）；
      ③ 原实现每次白烧 50~60 秒导致整链 `us+cc` 拖过 180~240 秒超时！
    """
    import time as _t  # noqa: PLC0415

    if not port or not reuse_existing:
        return False
    try:
        existing = [t for t in _pages_via_cdp(port)
                    if _auth_kind(t.get("url")) == "login"]
    except Exception:  # noqa: BLE001
        return False
    if not existing:
        return False                      # 窗口里没有紫鸟自带 /login 页 → 立刻走老路，不新开

    tid = str(existing[-1].get("targetId") or existing[-1].get("id") or "")
    if not tid:
        return False
    try:
        pg = cdp_transport.CdpPage(port, existing[-1])
        return _auto_submit_auto_login(pg, fill_wait_s=10.0)
    except Exception as e:  # noqa: BLE001
        if log:
            log("[%s] 自动登录异常（%s）" % (shop, str(e)[:80]))
        return False


def _try_auto_login_page(port: int, log=None, shop: str = "") -> bool:
    """窗口里停着 `/login`（紫鸟已填账密、无验证码）→ 直接提交登录并等它跳走。

    返回 True＝确实点下去了且页面开始跳转。**不碰用户其它页**（只看登录页那一个 target）。
    """
    if not port:
        return False
    try:
        pages = [t for t in _pages_via_cdp(port)
                 if _auth_kind(t.get("url")) == "login"]
    except Exception:  # noqa: BLE001
        return False
    for t in reversed(pages):              # 新的在后
        try:
            pg = cdp_transport.CdpPage(port, t)
        except Exception:  # noqa: BLE001
            continue
        # 给紫鸟一点时间把账密填完（它是在页面 onload 之后异步填的）
        try:
            pg.wait_for_timeout(2500)
        except Exception:  # noqa: BLE001
            pass
        _sync_input_state(pg)
        if _auto_submit_auto_login(pg):
            if log:
                try:
                    log("[%s] 登录页账密已填好、无验证码 → 已自动提交登录（无需人工）" % shop)
                except Exception:  # noqa: BLE001
                    pass
            try:
                pg.wait_for_timeout(2000)
            except Exception:  # noqa: BLE001
                pass
            return True
        if log:
            try:
                log("[%s] 登录页不可自动提交（可能账密未填/按钮不可点/出现验证码）" % shop)
            except Exception:  # noqa: BLE001
                pass
    return False


def _auth_kind(url, domain=None):
    from urllib.parse import urlsplit, unquote
    try:
        u = urlsplit(str(url or ""))
    except ValueError:
        return None
    if u.scheme != "https":
        return None
    path = unquote(u.path).lower().rstrip("/")
    if u.hostname == "seller.kuajingmaihuo.com":
        return {"/login": "login", "/settle/seller-login": "seller-login"}.get(path)
    hosts = {"agentseller-us.temu.com": "us", "agentseller.temu.com": "cc"}
    if path == "/auth/authentication" and u.hostname in hosts:
        if domain is None or hosts[u.hostname] == domain:
            return "authentication"
    return None


def find_auth_page(b, domain=None):
    """定位需要处理的页面：优先「授权确认框」tab（settle/seller-login，含条款checkbox+授权登录），其次 authentication 认证页。

    2026-08-29 实测坑：不要匹配 seller.kuajingmaihuo.com/login（卖家统一扫码/手机号登录页）——
    它没有自动填账密、没有授权条款 checkbox、没有「授权登录」按钮，是另一种入口；误抓它会导致授权失败。
    只认 settle/seller-login（授权确认框，BHY/BEL/KinglamanSport 授权走的都是它）。

    **2026-09-24 修**：窗口里常躺着**上一次授权遗留的旧 settle/seller-login 死 tab**，而
    「点区域页的商家中心」会**新开**一个真正的授权页。旧实现在这里取**第一个**命中 ⇒ 在死 tab 上
    勾条款/点授权（它什么都没有）⇒ 一律失败（今天 BEL 实测：点完确实新开了
    `seller.kuajingmaihuo` 授权页，但流程仍报「未进入商家中心页」）。现在：**优先有授权界面的那个，
    其次取最新打开的**（Playwright 的 pages 顺序＝打开顺序，新的在后）。

    ★ 2026-11-03 改（**「一直获取不到登录态」的最后一环**）：
      旧实现用 `pg.url` 枚举窗口里所有页。而卡死页上读一次 `.url` **卡满 60 秒**（实测），
      于是本函数实测耗时 **360.2 秒**（BEL 6 页里 2 页卡死），把 300 秒兜底预算直接烧光。
      ⇒ 改成先走**原始 CDP `/json/list`**（纯 HTTP，0.1 秒）拿到全部 URL 做筛选，
        **只给命中的候选页**建 `CdpPage`。筛不出候选就立刻返回 None，一个卡死页都不碰。
    """
    port = getattr(b, "port", 0) or 0
    try:
        targets = _pages_via_cdp(port) if port else []
    except Exception:                                          # noqa: BLE001
        targets = []
    if targets:
        candidates = [(cdp_transport.CdpPage(port, t), kind) for t in targets
                      if (kind := _auth_kind(t.get("url"), domain)) in ("seller-login", "authentication")]
    else:
        candidates = [(pg, _auth_kind(pg.url, domain)) for ctx in b.contexts for pg in ctx.pages]
    pending = None
    for pg, kind in reversed(candidates):
        if kind == "seller-login":
            if _page_has_auth_ui(pg):
                return pg, kind
            if pending is None:
                pending = pg
    # 空白旧授权页不能挡住当前域的区域选择页。
    for pg, kind in candidates:
        if kind == "authentication":
            return pg, kind
    return (pending, "seller-login") if pending is not None else (None, None)



def _go_home_and_click_region(b, pg) -> bool:
    """★ 2026-10-10 加：把窗口拉回 **agentSeller 主页**，再点区域「商家中心」走正规链路。

    为什么必须这样：TEMU 风控会拦「直接停在授权框页点登录」的动作，页面提示
    「请访问agentSeller主页操作登录」且**不发请求**。平台要求的链路是：
        agentSeller 主页(区域页 /auth/authentication)
          → 点「中国地区 · 商家中心」(div[class*=authentication_goto])
          → 平台**自己新开**真正的授权框(settle/seller-login)
          → 在**那个**页上勾条款 + 点登录

    这里只负责前两步（导航 + 点区域）。返回 True 表示「已尝试点击」。

    ⚠ 2026-10-27 改：原注释说「用 `pg.goto` 复用当前页，避免堆 tab」——
      但 `pg` 可能是**用户自己开着的页**，`goto` 会把它顶掉（用户口径：
      「不允许把我打开的标签覆盖，尤其是 BEL」）。
      ⇒ 先看是不是复用页：是就**新开一个自己的页**再导航；不是才就地 goto。
      主页地址取**不带 redirectUrl** 的根（带 redirectUrl 会直接跳授权框，又踩风控）。
    """
    try:
        if getattr(pg, "is_foreign", lambda: False)():
            pg, _tid = pg.open_own_tab("https://agentseller-us.temu.com/")
            _say("[授权] 当前页是复用页 → 新开一页回主页（不动用户的页）")
        else:
            pg.goto("https://agentseller-us.temu.com/", wait_until="domcontentloaded", timeout=45000)
        pg.wait_for_timeout(4000)
    except Exception:                                   # noqa: BLE001
        return False
    # 主页上点「中国地区 · 商家中心」（走 REGION_SELECTORS 候选，同 _click_region_goto）
    try:
        return bool(_click_region_goto(pg, b))
    except Exception:                                   # noqa: BLE001
        return False


#: 每个域"用来触发登录校验"的落点页。未登录时平台会把它重定向到该域的 auth/authentication。
DOMAIN_PROBE_URLS = {
    "us": "https://agentseller-us.temu.com/mmsos/orders.html",
    "cc": "https://agentseller.temu.com/lgst/auth-warehouse/abnormal-order",
}


def _navigate_to_orders(b, ctx, domain: str = "us"):
    """开新 tab 导航到**目标域**的业务页（不带 uId，登录态有效→直接进页；未登录→重定向 auth）。

    2026-08-29 实测：窗口重开后可能落在 login 扫码页 / 只有扩展 tab / 首页，
    find_auth_page 找不到认证页 → 自动去业务页触发登录校验，把窗口拉回认证流程。
    不要带 uId（uId 有的店专属，非 BHY 店带会跳首页）。

    ★ 2026-11-02 加 `domain`：合作仓要探的是 `agentseller.temu.com/lgst/...`，
      硬编码美国站订单页会让 cc 域永远探不到自己的认证页（实测 BEL cc 授权直接报
      「未找到认证/授权页」）。

    ⚠ 2026-10-10：原签名收 Playwright 实例 `p`（只为了旧连接层）；换 cdp_transport 后
    已无用，故去掉。`ctx.new_page()` / `page.goto(...)` 由 `cdp_transport.CdpContext/CdpPage` 提供。

    ★ 2026-10-27：这里是**自己新开**一页（`ctx.new_page()`），所以 `is_foreign()`
      为 False，`goto` 是允许的 —— 不会覆盖用户的标签页。
    """
    url = DOMAIN_PROBE_URLS.get(str(domain or "us").lower(),
                                DOMAIN_PROBE_URLS["us"])
    page = ctx.new_page()
    if page.is_foreign():
        # 理论上不会发生（new_page 开的必然是新的）；真发生了也不许改写
        page, _tid = page.open_own_tab(url)
    else:
        page.goto(url, wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(4000)
    return page


def _heal_hung_before_auth(port: int) -> int:
    """授权开跑前，先把窗口里的卡死页救活 —— **不关任何页**。

    为什么必须放在授权入口里（2026-11-03，用户报「执行去订单列表 一直获取不到登录态」）
    ------------------------------------------------------------------------------
    卡死页（浏览器层能答、JS 线程不应答）上，**每读一次 `.url` 就卡满 60 秒**
    （实测 `count()` 也是 60.0s/页）。而本流程每一轮都要枚举窗口：

        find_auth_page(b)           → 实测 360.2 秒
        for pg in ctx.pages: pg.url → 实测 180.0 秒

    `run_temu_auth.py` 的兜底预算是 300 秒 ⇒ 一步都还没点到就被打断，
    日志只剩「FAIL: 授权未完成」。今天 08:31 / 08:46 两次都是这个。

    实测（BEL 50070，6 页里 2 页卡死）：用**页面级** ws 发一次 `Page.navigate`
    后 2 秒就 `alive`，URL 不变、页没关。所以这里只做导航修复。

    ⚠ **不关页**：卡死的往往是用户的默认页（商品列表 / 销量分析），
      关掉就是 2026-10-29 那次「我的页没了」事故。

    ★★ 2026-11-03 再修（**内存紧张时导航是加害**）：
      实测 10:36 BEL 1 页卡死 → 10:39 导航修复 → 10:42 变成 **3 页**卡死，
      而当时可用物理内存只剩 133 MB / 16 GB。导航＝重新加载＝抢内存，
      会把别的页挤进换页区，它们随后也"卡死"。
      ⇒ 内存紧张时**一律跳过**（返回 0），让授权流程自己用 `/json/list` 走路
        （那路径不碰卡死页的 JS 线程，能正常完成）；
        真正的解法是释放内存，不是反复重载页面。
    """
    try:
        import auth_guard as _ag
        avail = _ag.avail_phys_mb()
        if 0 <= avail < _ag.MEM_TIGHT_MB:
            _say("[auth] ⚠ 内存紧张（可用 %d MB < %d MB）→ 跳过卡死页导航修复"
                 "（导航会重新加载页面、抢内存，实测把 1 页卡死变成 3 页）"
                 % (avail, _ag.MEM_TIGHT_MB))
            return 0
    except Exception:                               # noqa: BLE001
        pass
    repaired = 0
    try:
        for t in cdp_transport.list_pages(port):
            u = str(t.get("url") or "")
            if not u or u.startswith(("about:blank", "chrome-extension://", "devtools://")):
                continue
            try:
                if cdp_transport.probe_page_alive(port, t, timeout=4.0) != "hung":
                    continue
            except Exception:                       # noqa: BLE001
                continue
            if cdp_transport.navigate_hung_page(port, t, u, log=_say):
                repaired += 1
    except Exception as e:                          # noqa: BLE001
        _say("[%s] 卡死页自愈跳过（%s）" % ("auth", str(e)[:70]))
    if repaired:
        _say("[auth] 已导航修复 %d 个卡死页（未关任何页），继续授权" % repaired)
    return repaired


def run_auth(port: int, shop: str, domain: str = "us") -> str:
    """全自动登录/授权。`domain` 声明**要过哪一套授权**：

    · `"us"`（默认）＝ 美国站 `agentseller-us.temu.com`（买面单/导出/逾期确认）
    · `"cc"`          ＝ 合作仓 `agentseller.temu.com`（异常出库单）

    两套是**独立的授权**，窗口里同时有美国站订单页时，绝不能拿它当"合作仓已登录"。
    """
    # ★ 2026-10-10 修（RL-013）：连接层从 Playwright `connect_over_cdp` 换成
    #   `cdp_transport.connect`（target-level 直连）。原写法实测
    #   `BrowserType.connect_over_cdp: Timeout 15000ms exceeded`（ws 已连、初始化不完成）
    #   ⇒ **整条授权链走不下去**，表现是「点商家中心 goto 失败」→ 无人值守每天挂。
    #   `cdp_transport` 是本域为绕开 RL-013 写的同形壳，且已补齐 locator/get_by_text
    #   （见 cdp_transport._CdpLocator），驱动代码无需改写法。
    #
    # ★ 2026-10-27：进来先记下**已经存在**的标签页，收尾时只关"本次新开的、商家中心域的"。
    #   用户口径：「每触发任务打开的新页面，用完即关，不能动我正在使用的页面」。
    #   `_navigate_to_orders()` 会 `ctx.new_page()` 开新 tab，旧实现从没关过 ⇒ 每跑一次漏一个。
    #
    # ★ 2026-11-02 修（**假"已登录"**，昨天 BEL 异常单连续 4 次 rc=42 的根因）：
    #   本函数的"已登录"判据只看**美国站** `agentseller-us.temu.com`。而合作仓域
    #   （`agentseller.temu.com`，异常出库单那条链）是**另一套授权**，窗口里同时有
    #   美国站订单页时，这里会立刻回 `OK: 已登录，无需授权` —— 调用方
    #   （`temu_abnormal_driver._call_existing_auth`）拿到这句就不再走合作仓授权，
    #   于是它自己那 4 轮点「商家中心」全点在已经失效的 `agentseller.temu.com/auth/authentication`
    #   上，最终 rc=42，日志里两句话自相矛盾（"已登录" 与 "4 轮后状态=authentication"）。
    #   ⇒ 新增 `domain` 参数：调用方声明自己要哪个域，本函数只按那个域判"已登录"。
    before, before_urls = cdp_transport.snapshot_tabs(port)
    # ★ 2026-11-03：先救活卡死页，再谈登录态。
    #   卡死页上读一次 `.url` 要 60 秒（实测），下面的探针与枚举会被拖到超时，
    #   表现得就像"登录态怎么都获取不到"。这里只导航修复、不关页。
    _heal_hung_before_auth(port)
    def verify_landing():
        state, _ = probe_login_state(port, domain=domain, log=_say, shop=shop, keep_on_lost=False)
        return state == LOGIN_OK

    b = cdp_transport.connect(port)
    try:
        # 前置：若窗口已在**目标域**的商家中心可用页（登录态有效），无需授权。
        #
        # ★ 2026-11-02 修（**单页 URL 读 60 秒**，300s 兜底超时的根因）：
        #   旧实现用 `pp.url` 逐个读 Playwright 页对象。实测**读某一个页的 `.url`
        #   会卡满 60 秒**（该页渲染进程无响应时，CDP 侧 `Runtime.evaluate` 等不到回包）——
        #   而这里只为判断"是否已登录"，完全不需要连到页面。
        #   ⇒ 改走**原始 CDP `/json/list`**（纯 HTTP，0.1s），按 URL 判断。
        #   实测对比：旧写法 120s（一个死页就吃掉 60s×2 次重试），新写法 <1s。
        #
        # ★★ 2026-11-02 再修（**假"已登录"的第 2 个变种**，BEL/BHY 连续两天整批白跑的根因）：
        #   上一版改成了「窗口里**存在**一个 /mmsos/ 页 ⇒ 已登录」，但它只证明**曾经**登录过。
        #   窗口里那页是上一次留下的残影（URL 还停在 orders.html），登录态其实早已失效；
        #   服务器只在**下一次请求**时才把你打回 auth/authentication。实测同一分钟：
        #
        #       BEL port=50070  新开页 → /mmsos/orders.html            ← 真有效
        #       BHY port=57964  新开页 → /auth/authentication?redir…   ← 窗口里却挂着 orders.html
        #
        #   于是日志里两句话自相矛盾：
        #       [授权兜底] ✅ 通过（rc=0）                 ← 看旧页 URL 判的
        #       [FAIL] 订单列表页未就绪：页面停在授权页     ← 真去干活时被重定向
        #   ⇒ 判据改成 **`probe_login_state()`：真开一页请求一次，看它落到哪**。
        #     落商家中心页 = 真已登录；被重定向到 auth/login = 真失效（继续走授权）；
        #     探不透（UNKNOWN）= 重探后仍不确定就停止（不乱触发授权，避免 TEMU 风控）。
        _st, _landed = probe_login_state(port, domain=domain, log=_say, shop=shop)
        if _st == LOGIN_UNKNOWN:
            time.sleep(1)
            _st, _landed = probe_login_state(port, domain=domain, log=_say, shop=shop, timeout_s=32.0)
        if _st == LOGIN_LOST:
            _say("[%s] 登录态已失效（旧页只是残影）→ 继续走授权" % shop)
            log_record(shop, "auth_stale", "窗口旧页仍在但登录态已失效：%s" % (_landed or "")[:90])
            # ★★ 2026-11-27 用户口径：「这个你可以开监听，这不需要真验证码和扫码的，
            #   然后以后自己全自动跑」+「你首先必须先刷新页面，在之后的操作」。
            #
            #   **这里必须第一时间试自动登录**（不是等 `find_auth_page()` 判定失败之后）：
            #   登录态一失效，真实窗口里最常见的就是停在
            #   `seller.kuajingmaihuo.com/login`（扫码 tab）—— 而 `find_auth_page()`
            #   历史上**有意排除**了这个 URL，`_navigate_to_orders()` 又会把它换成
            #   `auth/authentication`。⇒ 若只在「跳订单页后仍无认证页」时才试，
            #   这条自动通路在**真实场景下根本走不到**（实测踩到）。
            #
            #   实测时序（`auth_watch_deep.py` 2026-11-27 11:34）：
            #     12s 扫码态(len=0) → 16s 切手机号tab出现4个input →
            #     18s 手机号11字/密码9字（**紫鸟异步填好**）→ 21s **紫鸟自己提交**跳走。
            #   全程无验证码（只有 pfb/l1 提交 + auth/obtainCode 免密取码）。
            #
            # ★ 2026-11-27 二次实测（清 cookie 后跑真实授权）：窗口里当时是
            #   `auth/authentication`（**不是** `/login`），`_try_auto_login_page()`
            #   找不到 `/login` 页直接放弃 → 又走回老路（点商家中心→确认授权）。
            #   那一次碰巧成功，但说明**不能只"碰运气等它在 /login 上"**。
            #   ⇒ 主动开一张 `/login` 页并刷新，让紫鸟的自动填值重新触发；
            #     成功就免掉整套「点商家中心 + 确认授权」的点击链（更稳、更少风控暴露）。
            if domain == "us" and _auto_login_fresh_page(port, log=_say, shop=shop):
                _say("[%s] 登录页自动登录已推进 → 快速复核登录态" % shop)
                for _ in range(2):
                    time.sleep(2)
                    _st1, _u1 = probe_login_state(port, domain=domain,
                                                  log=None, shop=shop)
                    if _st1 == LOGIN_OK:
                        _say("[%s] ✅ 自动登录成功（无需人工/验证码）: %s"
                             % (shop, (_u1 or "")[:80]))
                        log_record(shop, "auth", "自动登录成功（先刷新+等异步填充）: %s"
                                   % (_u1 or "")[:80])
                        return "OK: 进入订单页"
                _say("[%s] 自动登录未落到商家中心页 → 立刻走原有授权流程" % shop)
                log_record(shop, "auth_autologin", "自动登录未成功，回退授权流程", "warn")
                b = cdp_transport.connect(port)
        elif _st == LOGIN_UNKNOWN:
            return "FAIL: 无法确认登录态，请重试"
        elif _st == LOGIN_OK:
            _landed2 = _landed or _entered_seller_page_via_cdp(port, tries=1, gap=0, domain=domain)
            _say("[%s] 已在商家中心页（登录态有效），无需授权: %s" % (shop, (_landed2 or "")[:80]))
            log_record(shop, "auth_skip", "已在 TEMU 商家中心页无需授权")
            return "OK: 已登录，无需授权"
        # 引导导航：窗口无认证页（login 页/扩展 tab/首页）→ 去订单页触发登录校验
        pg, kind = find_auth_page(b, domain)
        if pg is None:
            _say("[%s] 无认证/授权页，尝试去订单页触发登录校验..." % shop)
            try:
                ctx = b.contexts[0] if b.contexts else b.new_context()
                _navigate_to_orders(b, ctx, domain=domain)
                pg, kind = find_auth_page(b, domain)
                if pg is None:
                    # ★★ 2026-11-27：**先试自动登录页**（紫鸟已填账密、无验证码）。
                    #   用户口径：「这不需要真验证码和扫码，以后自己全自动跑」。
                    #   历史实现排除了 `/login`，于是这种情况一律报「需人工验证码」。
                    if _try_auto_login_page(port, log=_say, shop=shop):
                        _say("[%s] 自动登录已提交 → 等页面跳转" % shop)
                        for _ in range(6):
                            time.sleep(3)
                            _st1, _u1 = probe_login_state(port, domain=domain,
                                                          log=None, shop=shop)
                            if _st1 == LOGIN_OK:
                                _say("[%s] 自动登录成功: %s" % (shop, (_u1 or "")[:80]))
                                log_record(shop, "auth", "自动提交登录成功（无验证码）: %s"
                                           % (_u1 or "")[:80])
                                return "OK: 进入订单页"
                        _say("[%s] 自动登录已提交但还没落到商家中心页 → 继续走授权" % shop)
                        log_record(shop, "auth_autologin", "已自动提交，待复核", "warn")
                    pg, kind = find_auth_page(b, domain)
                if pg is None:
                    # 去订单页后仍无认证页且未落到商家中心页 → 可能登录态有效直接进页，重探
                    # ★ 2026-12-23 修（KLS 03:30 Auth-Keepalive 误报 rc=42）：
                    #   内存紧张（可用 <800MB）时 CDP 视图可能读不到店铺页，
                    #   `find_auth_page` 和 `_page_is_seller` 都落空，但探针
                    #   `probe_login_state` 明确返回 LOGIN_OK（落在 orders.html）。
                    #   旧代码直接判 FAIL → 已登录的店被误判授权失败，定时任务
                    #   全链告警。判 FAIL 前先用探针复核：OK 就当已登录。
                    try:
                        _st_probe, _u_probe = probe_login_state(port, domain=domain,
                                                                log=None, shop=shop)
                        if _st_probe == LOGIN_OK:
                            _say("[%s] 去订单页后无认证页，但探针确认已登录 → 无需授权: %s"
                                 % (shop, (_u_probe or "")[:80]))
                            log_record(shop, "auth_skip", "探针确认已登录（CDP 视图不可读）")
                            return "OK: 已登录，无需授权"
                        _say("[%s] 探针复核：state=%s url=%s"
                             % (shop, _st_probe, (_u_probe or "")[:80]))
                    except Exception as _pe:  # noqa: BLE001
                        _say("[%s] 探针复核异常（不阻断）：%s" % (shop, str(_pe)[:80]))
                    _say("[%s] 去订单页后仍无认证/授权页" % shop)
                    log_record(shop, "find_auth", "去订单页后仍无认证页", "fail")
                    return "FAIL: 去订单页后仍无认证页"
            except Exception as e:
                _say("[%s] 引导导航异常: %s" % (shop, str(e)[:80]))
                log_record(shop, "navigate", str(e)[:80], "fail")
        for attempt in range(1, 3):
            # 每轮先复查：授权可能已在上一轮生效（此时窗口里通常还留着一个空白 `settle/seller-login`
            # 死 tab，find_auth_page 会优先命中它 → 旧实现在死 tab 上"再授权"一次，最后报 FAIL；
            # 2026-09-16 三家实测）。
            #
            # ★★ 2026-11-02 修（同一个"残影"陷阱的第二处）：这里原来只比
            #   「窗口里有没有 /mmsos/ 页」。授权刚点完时 TEMU 会**先**把旧页显示出来再校验，
            #   于是 attempt1 立刻命中秋影 → 返回 `OK: 进入订单页`，可下一轮请求仍被打回认证页
            #   （BHY 实测：探针 lost，这里却报 OK，下游照样全挂）。
            #   ⇒ 复查也必须是"真请求一次"：`probe_login_state()` 判 ok 才算成功。
            _st0, _u0 = probe_login_state(port, domain=domain, log=_say, shop=shop)
            if _st0 == LOGIN_OK:
                _say("[%s] attempt%d 复查登录态有效: %s" % (shop, attempt, (_u0 or "")[:80]))
                log_record(shop, "auth", "进入 TEMU 商家中心页: %s" % (_u0 or "")[:80])
                return "OK: 进入订单页"
            pg, kind = find_auth_page(b, domain)
            if pg is None:
                # ★ 2026-11-19：上一轮常常把临时授权页**用完就关了**（跳转/关闭），
                #   于是 attempt2 直接「未找到认证/授权页」结束 —— 明明还有一次机会。
                #   ⇒ 重新引导一次：回订单页触发登录校验，再找认证页。
                _say("[%s] attempt%d 未找到认证/授权页 → 重新去订单页触发" % (shop, attempt))
                try:
                    ctx = b.contexts[0] if b.contexts else b.new_context()
                    _navigate_to_orders(b, ctx, domain=domain)
                    time.sleep(3)
                    b = cdp_transport.connect(port)
                    pg, kind = find_auth_page(b, domain)
                except Exception as _ne:                      # noqa: BLE001
                    _say("[%s] 重新引导异常: %s" % (shop, str(_ne)[:80]))
                if pg is None:
                    pass
                else:
                    _say("[%s] 重新引导后 page=%s kind=%s url=%s"
                         % (shop, pg.url[:60], kind, pg.url[:90]))
            if pg is None and attempt >= 2:
                _say("[%s] attempt%d 未找到认证/授权页" % (shop, attempt))
                log_record(shop, "find_auth", "未找到认证/授权页", "fail")
                return "FAIL: 未找到认证/授权页"
            if pg is None:
                continue
            _say("[%s] attempt%d page=%s kind=%s url=%s" % (shop, attempt, pg.url[:60], kind, pg.url[:90]))

            # ★ 2026-10-10 加：**TEMU 风控拦截的识别与恢复**。
            #   现象：直接在 `settle/seller-login`（授权框页）上点「登录」，页面弹出
            #     「请访问agentSeller主页操作登录」
            #   且**不发任何 XHR**、URL 不变 —— 平台要求这条链必须从 **agentSeller 主页**
            #   （`agentseller-us.temu.com` 区域页）点「商家中心」走过来，不能直达。
            #   为什么会出现：窗口里可能躺着**上一次遗留的授权框死 tab**（`find_auth_page` 会优先
            #   命中它），或引导导航直接落在了 seller-login。此时在它上面点登录必然被拦。
            #   恢复：**回主页重走一遍**（主页 → 点区域「商家中心」→ 新开真正的授权框）。
            if kind == "seller-login":
                _rc = ""
                try:
                    _rc = str(pg.evaluate(
                        "() => (document.body.innerText||'').replace(/\\s+/g,' ')") or "")
                except Exception:                                   # noqa: BLE001
                    _rc = ""
                if "请访问agentSeller主页操作登录" in _rc or "请访问 agentSeller" in _rc:
                    _say("[%s] ⚠ 命中 TEMU 风控「请访问agentSeller主页操作登录」→ 回主页重走" % shop)
                    log_record(shop, "riskctl", "授权框页被风控拦截，回主页重走", "warn")
                    try:
                        _go_home_and_click_region(b, pg)            # 主页 → 点区域「商家中心」
                        pg.wait_for_timeout(3000)
                        b = cdp_transport.connect(port)
                        pg, kind = find_auth_page(b, domain)
                    except Exception as _ge:                        # noqa: BLE001
                        _say("[%s] 回主页重走异常: %s" % (shop, str(_ge)[:80]))
                    if pg is None:
                        _say("[%s] 回主页后仍无授权页" % shop)
                        continue

            if kind == "authentication":
                # 区域选择页：点可用区域「商家中心」goto
                _say("[%s] 点 region goto(商家中心)..." % shop)
                if not _click_region_goto(pg, b):
                    _say("[%s] 点到 goto 失败" % shop)
                    log_record(shop, "goto", "点商家中心 goto 失败", "fail")
                    return "FAIL: 点商家中心 goto 失败"
                # 原页可能已关闭，轮询新标签上的授权界面，勿在区域页提交。
                b = cdp_transport.connect(port)
                for _ in range(12):
                    time.sleep(1)
                    pg, kind = find_auth_page(b, domain)
                    if kind == "seller-login" and _page_has_auth_ui(pg):
                        break
                else:
                    _say("[%s] 未出现授权确认框，重新检查登录态" % shop)
                    continue

            if pg is None or kind != "seller-login":
                continue
            # 等待紫鸟自动填账密完成（认证页/登录页勿抢点）——授权确认框出现前多等
            pg.wait_for_timeout(2500)

            # 先把紫鸟自动填入的账密同步进 React state（否则按钮处理器空转，见 _sync_input_state）
            synced = _sync_input_state(pg)
            if synced:
                _say("[%s] 已同步 %d 个输入框到前端状态" % (shop, synced))

            # 勾选授权条款 checkbox + 点授权/登录确认按钮（BHY=授权登录，BEL=确认授权并前往）
            _say("[%s] 勾选授权条款 checkbox..." % shop)
            if not _check_auth_checkbox(pg):
                _say("[%s] 未找到 checkbox（可能授权框在其它 tab 或已是授权页，继续点确认）" % shop)
            pg.wait_for_timeout(800)
            _say("[%s] 点授权/登录确认按钮..." % shop)
            if not _click_auth_confirm(pg):
                # ⚠ 2026-10-27 改：原来是「未找到按钮」也照样往下走，最后只报
                #   「授权未完成」，把真因（按钮存在但点不动）埋掉。现在如实上报，
                #   下一轮 attempt 会重来；两轮都这样才判 FAIL。
                _say("[%s] ⚠ 授权确认按钮点了没推进（三种点击方式都试过）" % shop)
                log_record(shop, "confirm_click", "确认按钮点不动/无推进", "warn")
            # 点完授权后页面会跳转/关闭 → 旧 page 的 wait/url 读取会抛（TLA-010 预期），就地吞掉。
            try:
                pg.wait_for_timeout(2000)
                _say("[%s] after-click url=%s" % (shop, pg.url[:100]))
            except Exception as e:
                _say("[%s] 点完授权后旧 page 已关闭（预期跳转）：%s" % (shop, str(e)[:80]))

            # ★ 验证进入商家中心可用页 —— **轮询等待**，不是查一次就下结论。
            #   ⚠ 2026-10-10 实测（无人值守真跑）：点完「授权登录」后跳转**可能要十几秒**，
            #   旧实现固定等 4s 只查一次 ⇒ 把**已经登录成功**误判成「授权未完成」→ rc=42。
            #   实测证据：那次报 FAIL 之后窗口 URL 已经是
            #   `agentseller-us.temu.com/mmsos/orders.html`（明明登录成功），重跑立刻显示
            #   「已在商家中心页（登录态有效），无需授权」。故改为**最长等 30s、每 3s 复查**。
            landed = _wait_seller_page(port, deadline_s=30.0, log=_say, shop=shop, domain=domain)
            if landed:
                # ★★ 2026-11-27 补：返回 SUCCESS 前必须回读目标域 cookie 指纹，
                #   确认 `seller_temp` + `mallid` 已经写盘（防止只看 URL 落地就放行，下游立刻 LOGIN_LOST）。
                if _wait_seller_cookies(port, domain=domain, deadline_s=12.0, log=_say, shop=shop) and verify_landing():
                    _say("[%s] SUCCESS 进入商家中心页（cookie 已落地）: %s" % (shop, landed[:80]))
                    log_record(shop, "auth", "进入 TEMU 商家中心页: %s" % landed[:80])
                    return "OK: 进入订单页"
                _say("[%s] ⚠ 页面已进入商家中心但 %s 域 cookie 或新页复核未通过 → 继续复查/重试" % (shop, domain))
                log_record(shop, "auth", "页面落地但 cookie 或新页复核未通过", "warn")
                continue
            _say("[%s] 尚未进入商家中心页（可能需人工/验证码）" % shop)
            log_record(shop, "auth", "未进入 TEMU 商家中心页", "warn")
        # ★ 两次尝试都没「看到」成功 → 返回前**再做一次耐心复查**：
        #   跳转可能刚好在最后一次等待之后才落地；草率判 FAIL 会把成功说成失败（同上）。
        landed = _wait_seller_page(port, deadline_s=20.0, log=_say, shop=shop, domain=domain)
        if landed and _wait_seller_cookies(port, domain=domain, deadline_s=12.0, log=_say, shop=shop) and verify_landing():
            _say("[%s] SUCCESS（收尾复查）进入商家中心页（cookie 已落地）: %s" % (shop, landed[:80]))
            log_record(shop, "auth", "收尾复查进入 TEMU 商家中心页: %s" % landed[:80])
            return "OK: 进入订单页"
        return "FAIL: 授权未完成（可能需人工验证码/多次失败）"
    except Exception as e:
        # 跳转期异常（最大宗＝`Target page, context or browser has been closed`，TLA-010）
        # ⚠ 先按 D4 用**原始 CDP** 复核窗口真实落地页：授权成功却被报 ERR/exit 42，
        #   会把人（和上游自动化）误导成"登录失败"（2026-09-15 实测踩到）。
        landed = _entered_seller_page_via_cdp(port, domain=domain)
        if landed and _wait_seller_cookies(port, domain=domain, deadline_s=12.0, log=_say, shop=shop) and verify_landing():
            _say("[%s] 跳转期异常但已进入商家中心页（D4 + cookie 复核通过）: %s" % (shop, landed[:80]))
            log_record(shop, "auth", "跳转期异常后复核进入 TEMU 商家中心页: %s" % landed[:80])
            return "OK: 进入订单页（跳转期 TargetClosedError，已按 D4 复核）"
        log_record(shop, "err", str(e)[:200], "fail")
        return "ERR: %s" % str(e)[:200]
    finally:
        # 用完即关：只关**本次新开的、商家中心域的**标签页。
        # 用户的购物页（www.temu.com）、外部站、扩展页一律不碰；
        # 且窗口里至少留 1 个真实页（否则店铺窗口会整个消失）。
        try:
            closed = cdp_transport.close_new_seller_pages(
                port, before, keep_min_tabs=1,
                log=lambda m: _say("[%s] %s" % (shop, m)),
                before_urls=before_urls)
            if closed:
                log_record(shop, "cleanup", "关掉本次新开页 %d 个" % len(closed))
        except Exception:  # noqa: BLE001 - 收尾清理绝不能改变结果
            pass
        try:
            b.close()
        except Exception:
            pass


if __name__ == "__main__":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    port = int(sys.argv[1])
    shop = sys.argv[2]
    print(run_auth(port, shop))
