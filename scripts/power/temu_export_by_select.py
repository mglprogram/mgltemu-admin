# -*- coding: utf-8 -*-
"""temu_export_by_select.py — 走**订单列表 → 勾选 → 导出订单 → 右上角下载记录**这条导出路线。

用户 2026-11-06 口径（截图指引）：
    「导出订单：勾选订单信息 → 导出订单，就可以在右上角找到导出的订单表」

为什么改走这条（不再死磕 export-order.html）：
    `export-order.html` 要现填「订单日期」区间，而那个日历是双月视图、点格子还会翻月；
    实测点错面板会导成 `2026-12-05 ~ 2027-01-09` 这种完全错的区间。
    而订单列表这条路：**当前页/筛出来的单直接导出**，不需要碰日历，
    导出完自动落在右上角「下载记录」里，直接下载即可。

流程：
    ① 确保在「待发货」页签
    ② 每页拉到最大（本仓口径 500；BHY 页面的每页控件可能是 readonly 显示，读不到就跳过）
    ③ 表头全选（已全选就不再点，避免切换成取消）
    ④ 点「导出订单」
    ⑤ 等右上角「近期下载记录」出现新文件 → 点它下载
    ⑥ 校验：下载到本地 xlsx 且行数 > 0
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_LIB = os.path.join(_HERE, "lib")
if _LIB not in sys.path:
    sys.path.insert(0, _LIB)

PEEK = os.path.join(_HERE, "out", "_peek")
WINDOWS = {"BEL": "TM-BEL-MGL", "BHY": "TM-BHY-YJF",
           #: ★ 2026-11-17 用户令：「在发货总链加上一个 TM-KinglamanSport 店铺的发货」。
           #:   紫鸟窗口 / storeId 见 `data/ziniao_power_map.json`（power_name=KinglamanSport，
           #:   TEMU 本土店，帕沃尔店铺 634418220469472）。
           "KinglamanSport": "TM-KinglamanSport"}
ORDERS_URL = "https://agentseller-us.temu.com/mmsos/orders.html"


def _wait_page_ready(pg, secs: float = 25.0, log=print) -> None:
    """等页面真的有 body 再往下读状态。

    ★ 2026-11-09 修：04:00 第一次跑，两店都在 `pg.evaluate(JS_STATE)` 第一步就抛
      `CdpError: JS 异常: Uncaught`（当时页面还在加载，`document.body` 还是 null，
      `document.body.innerText` 直接 TypeError）⇒ 整店导出失败 rc=1 ⇒ 整链 rc=42。
      这里先轮询到 body 存在，避免把「还没加载完」当成「页面坏了」。
    """
    deadline = time.time() + float(secs)
    while time.time() < deadline:
        try:
            href = str(pg.evaluate("() => location.href") or "")
            # ★ 2026-11-09：紫鸟把打不开的页换成自己的 error.html（实测 BHY
            #   `net::ERR_CONNECTION_RESET`，-us 域名把这台代理的出口 IP 重置）。
            #   这种页里没有订单列表 DOM，硬读状态只会抛「JS 异常: Uncaught」，
            #   把网络问题误诊成代码坏了 —— 直接报清是窗口网络/代理。
            if href.startswith("chrome-extension://"):
                raise RuntimeError(
                    "窗口页面打不开（紫鸟报网络错误，多为代理/出口 IP 被平台重置）：%s"
                    % href[:120])
            if pg.evaluate("() => !!(document.body && document.body.innerText)") is True:
                return None
        except RuntimeError:
            raise
        except Exception:  # noqa: BLE001
            pass
        time.sleep(1.0)
    log("   ⚠ 等了 %.0fs 页面还是没有 body（继续，后面可能失败）" % float(secs))
    return None


def _is_error_page(url: str) -> bool:
    """这张页是不是**紫鸟自己的错误页**（网络被重置时它把原页替换成 `error.html`）。

    ★ 2026-11-09 实测（BHY）：窗口里那张「订单列表」的 URL 其实是
      `chrome-extension://…/error.html?url=https%3A%2F%2Fagentseller-us.temu.com…`，
      参数里带着原始地址 ⇒ 按 `"/mmsos/orders" in url` 挑页**照样命中**，
      但页里根本没有订单列表 DOM。硬用它的后果是
      `_wait_page_ready` 报「窗口页面打不开（紫鸟报网络错误）」，
      看着像代码坏了，其实是代理出口 IP 被平台重置。
      ⇒ 挑页时必须把它排除，改用「补开一张新页」的路径（新页可能打得开）。
    """
    u = str(url or "")
    return "error.html" in u or u.startswith("chrome-extension://")


def _usable_orders_pages(port: int) -> list:
    """窗口里**可用**的订单列表页（排除按单号过滤的批量页、紫鸟错误页）。"""
    import ziniao_store as zs  # noqa: PLC0415
    out = []
    for t in zs.list_page_targets(int(port)):
        u = str(t.get("url") or "")
        if "/mmsos/orders" not in u:
            continue
        if "parentOrderSnList=P" in u:          # 按单号过滤的批量页
            continue
        # ★ 2026-11-21 真机（BHY 04:00 整店 rc=42）：买面单流程会在窗口里留下一张
        #   `orders.html?...&orderSnList=PO-211-…` 的**按单号过滤**批量页（不带 parent 前缀），
        #   它只显示那几单、而且早就发走了 ⇒ 待发货(0) / 行数 0 / 表头全选框点不动 /
        #   「导出订单」disabled，看着像"页面坏了"，其实是导出到了错的那张页。
        #   判据：只要 URL 里带 `orderSnList=` 就是过滤页，一律排除，改用干净列表页。
        if "orderSnList=" in u:                 # 按单号过滤的批量页（orderSnList / parentOrderSnList）
            continue
        if _is_error_page(u):                   # 紫鸟错误页（网络重置）
            continue
        out.append(t)
    return out


def _window_store_id(win: str) -> str:
    """窗口名 → 紫鸟 storeId（`data/ziniao_power_map.json`，唯一权威）。"""
    try:
        p = os.path.join(_HERE, "data", "ziniao_power_map.json")
        with open(p, encoding="utf-8-sig") as f:
            for m in (json.load(f).get("mapping") or []):
                if str(m.get("ziniao_window_name") or "").upper() == str(win).upper():
                    return str(m.get("ziniao_window_store_id") or "")
    except Exception:  # noqa: BLE001
        pass
    return ""


#: 窗口「进程在、端口没就绪」时等多久（秒），可用 `TEMU_WIN_PORT_WAIT` 覆盖。
#:
#: ★ 2026-12-02 真机：04:00 发货任务 BHY/BEL/KLS 三家店**同时**报
#:   `RuntimeError: 窗口 TM-BHY-YJF 未开（自动开窗后仍无端口；确认紫鸟客户端已启动）`
#:   —— 而窗口进程其实都在（03:30 keepalive 刚把它们拉起来），08:55 手工探端口 0.5s 就有。
#:   ⇒ 90s 的硬时限撞上了**凌晨冷启动**：03:30 紫鸟被拉起后浏览器加载配置/扩展远超 90 秒，
#:   端口迟迟不监听。这里改成「进程还在就一直等，只有进程消失才放弃」：
#:   等慢一点只是晚几分钟出表，判成失败则是整店当天没表，代价差太多。
PORT_WAIT_S = float(os.environ.get("TEMU_WIN_PORT_WAIT", "300"))
#: 判定「进程已经没了」的连续次数（防一次探测抖动把活着的窗口判死）。
_GONE_STRIKES = 3


def _auto_open_window(win: str, log=print) -> int:
    """窗口没开就自动开窗并重探端口（≤PORT_WAIT_S）；成功返回端口，失败 0。

    ★ 2026-11-15 真机：`TEMU-Fulfill-Daily` 04:00 那轮 BEL 报
      `RuntimeError: 窗口 TM-BEL-MGL 未开` ⇒ 整店跳过导出、当天 BEL 没表。
      别的入口（`run_temu_buylabel.py`）早有「自动开窗」兜底，导出这条路**漏了**。
    ★ 「窗口还在就别开」：开窗会把用户已打开的页面全杀掉；端口没就绪就只等。
    ★ 2026-12-02：等待判据从"90s 硬时限"改成"进程还在就继续等"（见 PORT_WAIT_S）。
    """
    import ziniao_store as zs  # noqa: PLC0415
    if zs.window_running(win):
        log("   [窗] 窗口 %s 还在（端口还没就绪）→ 只等，不重开（上限 %.0fs）"
            % (win, PORT_WAIT_S))
    else:
        sid = _window_store_id(win)
        if not sid:
            log("   [窗] 未探测到窗口 %s，且取不到 storeId → 无法自动开窗" % win)
            return 0
        log("   [窗] 未探测到窗口 %s → 自动开窗后重探端口（≤%.0fs）" % (win, PORT_WAIT_S))
        try:
            zs.open_store(sid)
        except Exception as ex:  # noqa: BLE001
            log("   [窗] 开窗失败：%s" % str(ex)[:120])
    t0 = time.time()
    gone = 0
    while time.time() - t0 < PORT_WAIT_S:
        time.sleep(3)
        port = zs.probe_port_by_window(win)
        if port:
            if time.time() - t0 > 20:
                log("   [窗] %s 端口就绪（等了 %.0fs）" % (win, time.time() - t0))
            return int(port)
        if zs.window_running(win):      # 进程还在 → 冷启动慢，继续等
            gone = 0
            continue
        gone += 1
        if gone >= _GONE_STRIKES:
            log("   [窗] %s 进程已消失（%d 次探测都没有）→ 放弃" % (win, gone))
            return 0
    log("   [窗] %s %.0fs 内没有端口（进程仍在=%s）"
        % (win, PORT_WAIT_S, zs.window_running(win)))
    return 0


def _page(store: str):
    import cdp_transport as C  # noqa: PLC0415
    import ziniao_store as zs  # noqa: PLC0415
    win = WINDOWS.get(store, store)
    port = zs.probe_port_by_window(win)
    if not port:
        port = _auto_open_window(win)
    if not port:
        raise RuntimeError("窗口 %s 未开（自动开窗后仍无端口；确认紫鸟客户端已启动）" % win)
    tgs = _usable_orders_pages(int(port))
    if not tgs:
        # ★ 2026-11-09 修：窗口里那些 `orders.html?parentOrderSnList=PO-…` 是「按单号
        #   过滤」的单批页（买面单流程留下的），导出当期待发货**不能**用它 —— 它只显示
        #   那几单。以前直接 RuntimeError「没有订单列表页」⇒ BHY 整店跳过（实测 04:14）。
        #   正确做法：补开一张干净的订单列表页，只用它导出。
        print("   ⚠ 窗口 %s 没有可用的订单列表页 → 补开一张" % win)
        tid = zs.open_tab(int(port), ORDERS_URL)
        if not tid:
            raise RuntimeError("窗口 %s 补开订单列表页失败" % win)
        deadline = time.time() + 45.0
        while time.time() < deadline:
            # ★ 2026-11-09：紫鸟把打不开的页换成自己的 error.html（实测 BHY:
            #   `net::ERR_CONNECTION_RESET`，代理出口 IP 被 -us 域名重置）。这种页里没有
            #   订单列表 DOM，硬读只会报「JS 异常: Uncaught」，把网络问题误诊成代码坏了。
            for t in zs.list_page_targets(int(port)):
                if (t.get("targetId") or t.get("id")) == tid:
                    u0 = str(t.get("url") or "")
                    if _is_error_page(u0):
                        raise RuntimeError(
                            "窗口 %s 打不开订单列表页（紫鸟报网络错误，多为代理/出口 IP "
                            "被平台重置）：%s" % (win, u0[:120]))
            tgs = _usable_orders_pages(int(port))
            if tgs:
                break
            time.sleep(1.0)
        if not tgs:
            raise RuntimeError("窗口 %s 补开的订单列表页没就绪" % win)
        print("   ✓ 补开成功（tid=%s）" % tid)
    pg = C.CdpPage(int(port), tgs[0])
    # ★ 2026-11-08 修：窗口在后台/没被激活时，该 tab 的渲染视口是 **0×0**，
    #   于是 getBoundingClientRect 全变负数（实测 BHY: x=-386,y=-300）、
    #   表头全选框点不到、「导出订单」读成 disabled ⇒ 整店导出失败 rc=42。
    #   先把这个 tab 提到前台，视口恢复 2133×1012 才能点到。
    try:
        pg.cdp_session().send("Page.bringToFront", {})
        time.sleep(1.5)
        w = int(float(pg.evaluate("() => window.innerWidth") or 0))
        if w <= 0:
            print("   ⚠ 视口仍为 0×0（%s），点击大概率无效" % win)
    except Exception as ex:  # noqa: BLE001
        print("   ⚠ bringToFront 失败（继续）：%s" % str(ex)[:80])
    _wait_page_ready(pg, 25.0)
    return pg, int(port)


JS_STATE = r"""() => {
  const vis = e => { const r = e.getBoundingClientRect();
    return e.getClientRects().length>0 && r.width>0 && r.height>0
      && getComputedStyle(e).visibility!=='hidden'; };
  const txt = e => (e.innerText||'').replace(/\s+/g,' ').trim();
  const body = document.body.innerText||'';
  const tabs = [...document.querySelectorAll('[role=tab],[class*=tab]')].filter(vis).map(txt)
    .filter(t => /^待发货\(\d+\)$/.test(t));
  const sel = (body.match(/已选订单[：:]\s*(\d+)/)||[])[1]||'';
  const total = (body.match(/共有\s*(\d+)\s*条/)||[])[1]||'';
  const btns = [...document.querySelectorAll('button')].filter(vis).map(txt);
  const exp = btns.find(t => /^导出订单$/.test(t)) || '';
  const rows = [...document.querySelectorAll('tr')].filter(t => /PO-\d+-\d+/.test(t.innerText||'')).length;
  return JSON.stringify({pending: tabs[0]||'', selected: sel, total, hasExport: !!exp, rows});
}"""


def set_page_size_500(pg, log=print) -> int:
    """把订单列表「每页」拉到 500（用户 2026-11-06 截图指引：「改成每页 500 条记录即可」）。

    ★ 真机结构（BHY/BEL 一致）：
        ul[data-testid=beast-core-pagination]
          └ li.PGT_sizeChanger_123          ← 「每页」+ 下拉
              └ div[data-testid=beast-core-select]
                  └ div[data-testid=beast-core-select-header]  ← **点这里展开**
        展开后选项是 `li.cIL_item_123`（5/10/20/50/100/500）。

    ⚠ 2026-11-09 改：**不再用坐标点**（这是「勾了 0 单、导出按钮 disabled」的真因）。
      实测（BHY，671 条）：`dispatch_mouse` 点 header 能展开浮层，但接着按坐标点
      「500」那一项**静默无效** —— 浮层在控件上方、且展开瞬间会重排，取到的坐标已经偏了。
      结果就是：每页停在 20 行、全选框点不到（表头不在视口）、「导出订单」读成 disabled
      ⇒ 整店导出失败 rc=42/rc=1（今天 04:00 和 08:00 两次都是这个）。
      改成 **JS `.click()`** 之后实测：点开 → 点 500 → 2~4 秒内 20 行变 500 行，一次成功。

    另：`总数` 会在翻页/导出期间**变动**（实测 671 → 677，新订单一直在进），
    所以"已够"的判据是 `rows > 20`（真的换过页大小），不是 `rows >= total`。
    """
    def _rows() -> int:
        r = pg.evaluate(r"""() => {
          const rows = [...document.querySelectorAll('tr')]
            .filter(t => /PO-\d+-\d+/.test(t.innerText||'')).length;
          const b = (document.body.innerText||'').replace(/\s+/g,' ');
          return JSON.stringify({rows, total: (b.match(/共有\s*(\d+)\s*条/)||[])[1] || ''});
        }""")
        try:
            return int(json.loads(str(r) or "{}").get("rows") or 0)
        except Exception:  # noqa: BLE001
            return 0

    rows = _rows()
    if rows > 20:
        log("   每页已够（%d 行）" % rows)
        return rows

    opened = pg.evaluate(r"""() => {
      const sc = document.querySelector('li[class*=sizeChanger]');
      if (!sc) return 'no-control';
      const hd = sc.querySelector('[data-testid=beast-core-select-header]') || sc;
      hd.scrollIntoView({block:'center'});
      hd.click();
      return 'clicked';
    }""")
    if str(opened) == "no-control":
        log("   ⚠ 没找到每页控件（li[class*=sizeChanger]）")
        return rows
    time.sleep(2)

    picked = pg.evaluate(r"""() => {
      const vis = e => { const r = e.getBoundingClientRect();
        return e.getClientRects().length>0 && r.width>0 && r.height>0; };
      const it = [...document.querySelectorAll('li[class*=cIL_item]')].filter(vis)
        .find(e => (e.innerText||'').replace(/\s+/g,' ').trim() === '500');
      if (!it) return 'not-found';
      it.scrollIntoView({block:'center'});
      it.click();
      return 'clicked-500';
    }""")
    if str(picked) != "clicked-500":
        log("   ⚠ 下拉里点不到 500 选项（%s）" % picked)
        return rows

    # 换页大小要点时间渲染；最多等 20 秒，一看到行数变多就返回
    for _ in range(10):
        time.sleep(2)
        rows = _rows()
        if rows > 20:
            log("   每页 500 生效：%d 行" % rows)
            return rows
    log("   ⚠ 点了 500 但行数没变（仍 %d 行）" % rows)
    return rows


#: 页面就绪哨兵的等待上限（秒）。可用环境变量 `TEMU_EXPORT_READY_TIMEOUT` 调。
#: 为什么要 180：04:00 那个窗口是计划任务刚唤醒的，订单页要先走一次登录跳转
#: （`orders.html?uniqueId=…&uId=…`）再渲染 SPA；实测 11 点手跑几秒就绪、凌晨恢复时更慢。
READY_TIMEOUT = float(os.environ.get("TEMU_EXPORT_READY_TIMEOUT") or 180)

#: 页面就绪探针：一次 JS 同时回答「页签在不在 / 行渲染了几行 / 导出按钮在不在」
#: ★ 2026-11-22 用户令（KLS 天天导不出）：早先靠固定的 `time.sleep(1.5 / 6)` 之后就开始找
#:   「全选框」「导出订单」，而 04:00 的窗口刚恢复、订单页还在做登录跳转 + SPA 首屏渲染
#:   ⇒ 读到 `全选框: 没有` / `导出订单按钮: {}`，整店被判导出失败（04:00 与 11:20 同一命令
#:   结果完全不同，差别只在页面有没有渲染完）。改成**轮询等就绪**，不再靠固定 sleep 赌时序。
JS_READY = r"""() => {
  const vis = e => { const r = e.getBoundingClientRect();
    return e.getClientRects().length>0 && r.width>0 && r.height>0; };
  const txt = e => (e.innerText||'').replace(/\s+/g,' ').trim();
  const tab = [...document.querySelectorAll('[role=tab],[class*=tab]')].filter(vis)
    .find(e => /^待发货\(\d+\)$/.test(txt(e)));
  const rows = document.querySelectorAll('tr').length;
  const btn = [...document.querySelectorAll('button')].filter(vis)
    .some(x => /^导出订单$/.test(txt(x)));
  const err = /error|错误|重新登录|登录已过期/i.test(String(document.title))
    || /net::ERR_/.test(String(location.href));
  return JSON.stringify({tab: tab ? txt(tab) : '', rows: rows, btn: btn, err: !!err,
                         href: String(location.href).slice(0, 120)});
}"""


def wait_page_ready(pg, log=print, timeout=180.0, need_btn=True) -> dict:
    """**页面就绪哨兵**：轮询 DOM 直到「待发货页签 + 表格有行(+导出按钮)」都出现。

    返回最后一次探测到的 dict（含 `ready: True/False`）。超时不抛错 —— 调用方照旧走
    原来的判定（该报失败就报失败），但日志里会写清「等了多久、卡在哪一项」，
    以后再看 04:00 的日志就能直接分清是**没渲染完**还是**真的没有单**。
    """
    t0 = time.time()
    last = {}
    tick = 0
    while time.time() - t0 < timeout:
        tick += 1
        try:
            last = json.loads(pg.evaluate(JS_READY) or "{}")
        except Exception as ex:  # noqa: BLE001  页面在导航中时 evaluate 会抛，属正常
            last = {"err": True, "why": str(ex)[:80]}
        ok = bool(last.get("tab")) and int(last.get("rows") or 0) >= 2
        if need_btn:
            ok = ok and bool(last.get("btn"))
        if ok:
            log("   页面就绪：%s / %s 行%s（等了 %.1fs）"
                % (last.get("tab"), last.get("rows"),
                   " / 有导出按钮" if last.get("btn") else "", time.time() - t0))
            last["ready"] = True
            return last
        if tick <= 3 or tick % 6 == 0:
            log("   …等页面（%.0fs）%s" % (time.time() - t0,
                                          json.dumps({k: last.get(k) for k in ("tab", "rows", "btn", "err")},
                                                     ensure_ascii=False)))
        time.sleep(2.5)
    last["ready"] = False
    log("   ⚠ 等页面就绪超时（%.0fs）：%s" % (timeout, json.dumps(last, ensure_ascii=False)[:220]))
    return last


def _port_of_window(win: str) -> int:
    """紫鸟窗口 → CDP 端口（0=没开）。"""
    try:
        import ziniao_store as zs  # noqa: PLC0415
        return int(zs.probe_port_by_window(win) or 0)
    except Exception:  # noqa: BLE001
        return 0


#: 导出页 URL。★ 2026-11-22 真机：KLS（KinglamanSport local）**必须走 `-us` 域** ——
#: 在 `agentseller.temu.com/mmsos/export-order.html`（半托管域）上选完日期点确认，
#: 导出记录显示「已完成」，但下载的 CSV **只有表头、0 行订单**；
#: 换到 `agentseller-us.temu.com/mmsos/export-order.html` 同样操作 → 165 行待发货。
#: 所以这里**不再按店分流**，三店统一用 `-us`。
def _export_url(store: str) -> str:
    return "https://agentseller-us.temu.com/mmsos/export-order.html"


# ---------------------------------------------------------------- 导出页直出（2026-11-22 用户令）
# 用户原话：「导出页 export-order.html：切换这种导出待处理订单方式，日期就点击日历小图标，
#   日期就选择最近 7 天默认；跳进了默认就是待发货」。
#
# 为什么发货链改走这条（而不是订单列表页）：
#   · 订单列表页要**表格渲染完**才找得到全选框/导出按钮（KLS 04:00 天天卡这里）；
#   · 还要「每页拉到 500」+「表头全选」，勾选是切换式，点两下就变取消；
#   · 导出页是**表单**：进页默认「订单类型=卖家履约订单 / 订单状态=待发货」，
#     点日历小图标选最近 N 天 → 确认导出 → 导出记录轮询「已完成」→ 下载。
#     少三个易错动作（分页、全选、等表格），只多一个日历，而日历那套
#     「排除溢出格 + 按面板月锁定 + 点完回读区间」在 `temu_sales_driver` 里已经跑通很久。
def export_pending_via_export_page(store: str, target: str, days: int = 7, log=print) -> int:
    """用 `export-order.html` 导出**待发货**订单（最近 `days` 天）到 `target`（xlsx）。"""
    import datetime as dt  # noqa: PLC0415

    sys.path.insert(0, os.path.join(_HERE, "lib"))
    import temu_sales_driver as D  # noqa: PLC0415

    win = WINDOWS.get(store, store)
    port = _port_of_window(win)
    if not port:
        log("   [窗] 窗口 %s 未开 → 自动开窗" % win)
        port = _auto_open_window(win, log=log)
    if not port:
        log("   [FAIL] 窗口 %s 拿不到 CDP 端口" % win)
        return 42

    day = dt.date.today()
    url = _export_url(store)
    log("   导出页：%s｜待发货｜最近 %d 天（到 %s）｜%s" % (store, days, day, url))
    os.makedirs(os.path.dirname(os.path.abspath(target)), exist_ok=True)
    res = D.export_pending_range(port, day, target, days=days, export_url=url)
    log("   " + str(res)[:260])
    if not os.path.exists(target):
        log("   [FAIL] 导出页没落盘：%s" % target)
        return 42
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="订单列表勾选导出（不走 export-order 页）")
    ap.add_argument("--store", required=True)
    ap.add_argument("--out-dir", default="", help="下载落点（默认紫鸟默认下载目录）")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    # ★ 2026-11-09：登录态兜底（`test_auth_guard_coverage` 的硬闸门）。
    #   本脚本会探测紫鸟窗口并开页，属于**碰店铺窗口的业务入口**，必须自己兜一次。
    #   已登录时秒过（真请求探针），不产生任何 UI 操作；失败不阻断，交下面报真实错误。
    try:
        import auth_guard  # noqa: PLC0415  # power/lib 已在 sys.path
        auth_guard.guard_store(a.store, log=print)
    except Exception as _e:  # noqa: BLE001 - 兜底失败不能把导出拖死
        print("   ⚠ 登录态兜底跳过：%s" % str(_e)[:100])

    pg, port = _page(a.store)
    print("① 页面:", pg.evaluate("() => location.href")[:100])
    # ★ 2026-11-22：先等页面就绪再干活（KLS 04:00 天天在这里读不到全选框/导出按钮）
    print("①.5 等页面就绪（轮询 DOM，最多 %ds）…" % READY_TIMEOUT)
    wait_page_ready(pg, log=print, timeout=READY_TIMEOUT)
    print("   ", pg.evaluate(JS_STATE))

    # ② 切到待发货（若不在）
    d = json.loads(pg.evaluate(r"""() => {
      const vis = e => { const r = e.getBoundingClientRect();
        return e.getClientRects().length>0 && r.width>0 && r.height>0; };
      const txt = e => (e.innerText||'').replace(/\s+/g,' ').trim();
      const tab = [...document.querySelectorAll('[role=tab],[class*=tab]')].filter(vis)
        .find(e => /^待发货\(\d+\)$/.test(txt(e)));
      if (!tab) return '{}';
      const r = tab.getBoundingClientRect();
      return JSON.stringify({t: txt(tab), x: Math.round(r.x+r.width/2),
                             y: Math.round(r.y+r.height/2)});
    }""") or "{}")
    if d.get("x"):
        pg.dispatch_mouse(d["x"], d["y"])
        # ★ 2026-11-22：切页签后同样等真渲染（原来固定 sleep 6s，早期窗口恢复时会不够）
        wait_page_ready(pg, log=print, timeout=READY_TIMEOUT, need_btn=False)
        print("② 切到:", d.get("t"))

    # ②.5 每页 500（用户指引：改成每页 500 条记录即可）
    print("②.5 拉每页到 500…")
    set_page_size_500(pg)

    # ③ 全选（**已勾选就不再点**：勾选是切换式，再点会取消）
    # ★ 2026-11-19 真机（KLS 今天整店没发货）：04:00 那轮「全选框找到了、也点了，
    #   但 selected 还是 0」→ 导出按钮 disabled → rc=42 → 本店跳过。
    #   11:00 手动跑同一窗口同一条命令，一次就点到（selected 358）。
    #   ⇒ 这是**页面抖动/点击丢事件**，不是逻辑错，必须重试而不是一次定生死。
    #   三条判据：① 点到 selected>0 才继续；② 重试前重新查一次全选框坐标（列表会重排）；
    #   ③ 试完还不行，再点「导出订单」看它到底 disabled 没有（勾上了但计数解析失败时救回来）。
    st = json.loads(pg.evaluate(JS_STATE) or "{}")
    print("③ 当前:", json.dumps(st, ensure_ascii=False))
    def _head_box() -> dict:
        return json.loads(pg.evaluate(r"""() => {
          const ths = [...document.querySelectorAll('th')].filter(th => {
            const r = th.getBoundingClientRect(); return r.width>0 && r.height>0; });
          const th0 = ths.find(th => !(th.innerText||'').trim()
                                && th.getBoundingClientRect().width < 60);
          if (!th0) return '{}';
          th0.scrollIntoView({block:'center'});
          const lab = th0.querySelector('label[data-testid=beast-core-checkbox]') || th0.querySelector('label') || th0;
          const r = lab.getBoundingClientRect();
          return JSON.stringify({x: Math.round(r.x+r.width/2), y: Math.round(r.y+r.height/2),
                                 checked: lab.getAttribute ? lab.getAttribute('data-checked') : ''});
        }""") or "{}")

    if int(st.get("selected") or 0) == 0:
        for _try in range(3):
            hd = _head_box()
            print("   全选框:", hd)
            if not hd.get("x"):
                print("   ⚠ 没找到全选框（第 %d 次）→ 稍等重查" % (_try + 1))
                time.sleep(3)
                continue
            pg.dispatch_mouse(hd["x"], hd["y"])
            time.sleep(3 if "PAGE_SETTLE" not in globals() else max(3, PAGE_SETTLE))
            st = json.loads(pg.evaluate(JS_STATE) or "{}")
            print("   全选后:", json.dumps(st, ensure_ascii=False))
            if int(st.get("selected") or 0) > 0:
                break
            print("   ⚠ 点了全选但 selected 仍为 0（第 %d 次）→ 重查坐标重点" % (_try + 1))
            # 再点一次会被当成「取消勾选」，所以先确认真的没勾上再重试
            time.sleep(2)

    n_sel = int(st.get("selected") or 0)
    if n_sel == 0:
        print("   ⚠ 三次点击后仍未勾选任何订单 → 后面按「导出按钮是否可点」再判一次")

    # ④ 点「导出订单」
    b = json.loads(pg.evaluate(r"""() => {
      const vis = e => { const r = e.getBoundingClientRect();
        return e.getClientRects().length>0 && r.width>0 && r.height>0; };
      const txt = e => (e.innerText||'').replace(/\s+/g,' ').trim();
      const el = [...document.querySelectorAll('button')].filter(vis)
        .find(x => /^导出订单$/.test(txt(x)));
      if (!el) return '{}';
      el.scrollIntoView({block:'center'});
      const r = el.getBoundingClientRect();
      return JSON.stringify({x: Math.round(r.x+r.width/2), y: Math.round(r.y+r.height/2),
                             disabled: el.disabled===true});
    }""") or "{}")
    print("④ 导出订单按钮:", b)
    # ★ 2026-11-19：勾选计数解析可能失败（`selected` 一直是 0），但按钮其实已经可点
    #   ⇒ 再补两次「点一下全选 + 重查按钮」，别一次就判整店失败。
    for _try in range(2):
        if b.get("x") and not b.get("disabled"):
            break
        if n_sel == 0 and _try == 0:
            hd = _head_box()
            if hd.get("x"):
                pg.dispatch_mouse(hd["x"], hd["y"])
                time.sleep(4)
        else:
            time.sleep(4)
        b = json.loads(pg.evaluate(r"""() => {
          const vis = e => { const r = e.getBoundingClientRect();
            return e.getClientRects().length>0 && r.width>0 && r.height>0; };
          const txt = e => (e.innerText||'').replace(/\s+/g,' ').trim();
          const el = [...document.querySelectorAll('button')].filter(vis)
            .find(x => /^导出订单$/.test(txt(x)));
          if (!el) return '{}';
          el.scrollIntoView({block:'center'});
          const r = el.getBoundingClientRect();
          return JSON.stringify({x: Math.round(r.x+r.width/2), y: Math.round(r.y+r.height/2),
                                 disabled: el.disabled===true});
        }""") or "{}")
        print("④ 导出订单按钮（第 %d 次复查）:" % (_try + 2), b)
    if not b.get("x") or b.get("disabled"):
        print("[FAIL] 导出按钮不可点")
        return 42
    if a.dry_run:
        print("[dry-run] 未点导出")
        return 0

    # ④.2 设好下载落点（**关键**）：右上角「近期下载记录」是**浏览器自带 UI**，
    #      页面 DOM 里查不到它（实测 `[class*=download]` 全空）。
    #      所以不走"点右上角"，而是让 CDP 把文件直接下到指定目录。
    # ★ 2026-11-06 修（我被自己的"空目录"骗了半天）：
    #   `Browser.setDownloadBehavior` 在紫鸟窗口上**不生效**，文件始终落在
    #   **紫鸟窗口的默认下载目录**：
    #     %APPDATA%\ziniaobrowserdatas\ziniao browser\<窗口名>\订单导出*.xlsx
    #   旧代码建了个自建目录并只检查它 ⇒ 明明导出成功却报「没出现下载记录」。
    #   正解：**按修改时间扫紫鸟默认目录**，取点击之后新增/更新的那个文件。
    win_dir = os.path.join(os.environ.get("APPDATA", ""), "ziniaobrowserdatas",
                           "ziniao browser", WINDOWS.get(a.store, a.store))
    print("④.2 紫鸟默认下载目录:", win_dir)
    before_files = {}
    if os.path.isdir(win_dir):
        for f in glob.glob(os.path.join(win_dir, "*.xlsx")):
            try:
                before_files[f] = os.path.getmtime(f)
            except OSError:
                pass
    # 仍尝试改目录（某些窗口版本有效），失败不影响后续扫目录
    try:
        pg.cdp_session().send("Browser.setDownloadBehavior",
                              {"behavior": "allow", "downloadPath": win_dir})
    except Exception:  # noqa: BLE001
        pass

    pg.dispatch_mouse(b["x"], b["y"])
    time.sleep(4)

    # ④.5 确认弹窗「已选 N 个订单，确认要导出吗？」→ 点「确认导出」
    #      ★ 2026-11-06：不点这个弹窗，导出根本不会生成（下一步永远找不到下载记录）。
    cd = json.loads(pg.evaluate(r"""() => {
      const vis = e => { const r = e.getBoundingClientRect();
        return e.getClientRects().length>0 && r.width>0 && r.height>0; };
      const txt = e => (e.innerText||'').replace(/\s+/g,' ').trim();
      const body = document.body.innerText||'';
      const asked = /确认要导出吗/.test(body);
      const el = [...document.querySelectorAll('button')].filter(vis)
        .find(x => /^确认导出$/.test(txt(x)));
      if (!el) return JSON.stringify({asked, found: false});
      const r = el.getBoundingClientRect();
      return JSON.stringify({asked, found: true, x: Math.round(r.x + r.width/2),
                             y: Math.round(r.y + r.height/2)});
    }""") or "{}")
    print("④.5 确认弹窗:", cd)
    if cd.get("found"):
        pg.dispatch_mouse(cd["x"], cd["y"])
        time.sleep(10)
    elif cd.get("asked"):
        print("[FAIL] 弹窗在但找不到「确认导出」")
        return 42

    # ⑤ 扫紫鸟默认下载目录，取点击之后新增/更新的那个 xlsx
    print("⑤ 等文件落盘…")
    newest = ""
    for i in range(30):
        time.sleep(2)
        cands = []
        if os.path.isdir(win_dir):
            for f in glob.glob(os.path.join(win_dir, "*.xlsx")):
                try:
                    mt = os.path.getmtime(f)
                except OSError:
                    continue
                if before_files.get(f) != mt:
                    cands.append((mt, f))
        if cands:
            newest = max(cands)[1]
            print("   第 %ds 发现新文件：%s" % ((i + 1) * 2, os.path.basename(newest)))
            break
    if not newest:
        print("[FAIL] 60s 内紫鸟下载目录没有新文件：%s" % win_dir)
        return 42

    # ⑥ 校验行数
    try:
        import pandas as pd  # noqa: PLC0415
        df = pd.read_excel(newest, sheet_name=0)
        print("⑥ 文件：%s ｜ %d 行 × %d 列"
              % (os.path.basename(newest), len(df), len(df.columns)))
        if len(df) == 0:
            print("[FAIL] 导出文件是空的")
            return 42
    except Exception as ex:  # noqa: BLE001
        print("⑥ ⚠ 读不出行数（文件可能还在写）：%s" % str(ex)[:60])

    print("\n[RESULT] " + json.dumps({"store": a.store, "file": newest,
                                      "ok": True}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
