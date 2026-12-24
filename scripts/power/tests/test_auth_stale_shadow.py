# -*- coding: utf-8 -*-
"""test_auth_stale_shadow.py — 「窗口里挂着订单页 ≠ 已登录」的回归测试。

来历（2026-11-02 实测，BHY/BEL 连续两天整批白跑）
--------------------------------------------------
日志里两句话自相矛盾：

    [授权兜底] ✅ 通过（rc=0）                    ← 看窗口里的旧页 URL 判的"已登录"
    [FAIL] action=pending 失败：订单列表页未就绪：页面停在授权页

根因：判据是「窗口里**存在**一个 `/mmsos/` 页 ⇒ 已登录」。那页是上一次留下的
**残影**（URL 还停在 orders.html），登录态早失效；服务器只在**下一次请求**时
才把你打回认证页。同一分钟实测：

    BEL  port=50070  新开页 → /mmsos/orders.html              （真有效）
    BHY  port=57964  新开页 → /auth/authentication?redirect…   （窗口里却挂着 orders.html）

修法：`probe_login_state()` —— 真开一页请求一次，看它落到哪。

⚠ 还有一个差点又写错的细节：新页的跳转是**先好后坏**
（约 2s 显示 orders.html 的壳，约 4s 才被服务端 replace 成 auth）。
第一版「见到订单页就返回 ok」因此在 BHY 上判出假阳性（实测 2s=orders、4s=auth）。
⇒ 规则：**观察窗内出现过登录页就一律 LOST**；只有观察满 settle_s 且始终是商家中心页才 OK。

运行: python -m pytest scripts/power/tests/test_auth_stale_shadow.py -q
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_POWER = os.path.dirname(_HERE)
for _p in (os.path.join(_POWER, "lib"), _POWER):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import auth_temu_driver as atd  # noqa: E402

US_ORDERS = "https://agentseller-us.temu.com/mmsos/orders.html"
US_AUTH = ("https://agentseller-us.temu.com/auth/authentication"
           "?redirectUrl=https%3A%2F%2Fagentseller-us.temu.com%2Fmmsos%2Forders.html")
SELLER_LOGIN = "https://seller.kuajingmaihuo.com/settle/seller-login"


# ---------------------------------------------------------------- URL 判定
def test_login_url_detection_covers_both_families():
    """认证页与授权框页都算"未登录"，别只认其中一种。"""
    assert atd._is_login_url(US_AUTH) is True
    assert atd._is_login_url(SELLER_LOGIN) is True
    assert atd._is_login_url(US_ORDERS) is False


def test_login_url_detection_is_segment_based_not_substring():
    """合作仓业务页 `/lgst/auth-warehouse/...` 含 "auth" 但不是登录页。

    子串判会把合作仓所有业务页判成"未登录" ⇒ 永远重授权（2026-11-02 踩过）。
    """
    assert atd._is_login_url(
        "https://agentseller.temu.com/lgst/auth-warehouse/abnormal-order") is False


# ---------------------------------------------------------------- 探针主逻辑
class _FakeCdp:
    """把 create_target / list_pages / close_target 换成一个可控的"页面跳转剧本"。"""

    def __init__(self, urls, tid="TID-1"):
        self.urls = list(urls)          # 每次 list_pages 依次返回的 URL（最后一项保持）
        self.tid = tid
        self.i = 0
        self.closed = []

    def create_target(self, port, url="about:blank", background=True):
        return self.tid

    def list_pages(self, port):
        u = self.urls[min(self.i, len(self.urls) - 1)]
        self.i += 1
        return [] if u is None else [{"id": self.tid, "url": u, "type": "page"}]

    def close_target(self, port, tid):
        self.closed.append(tid)
        return True


def _patch(monkeypatch, fake, sleeps=None):
    monkeypatch.setattr(atd.cdp_transport, "create_target", fake.create_target)
    monkeypatch.setattr(atd, "_pages_via_cdp", lambda port: fake.list_pages(port))
    monkeypatch.setattr(atd.cdp_transport, "close_target", fake.close_target)
    rec = []
    monkeypatch.setattr(atd.time, "sleep", lambda s: rec.append(s))


def test_stale_window_page_alone_is_not_enough(monkeypatch):
    """核心回归：新页先给 orders.html 的壳、随后被 replace 成 auth ⇒ 必须判 LOST。

    第一版就是在这里判出了假阳性（`ok`），然后下游整批失败。
    """
    fake = _FakeCdp([US_ORDERS, US_ORDERS, US_AUTH, US_AUTH])
    _patch(monkeypatch, fake)
    state, url = atd.probe_login_state(57964, gap=0.01, timeout_s=1.0, settle_s=0.05)
    assert state == atd.LOGIN_LOST, "见到登录页就必须判失效（先好后坏）"
    assert "authentication" in url


def test_real_login_stays_on_seller_page_and_is_ok(monkeypatch):
    fake = _FakeCdp([US_ORDERS] * 6)
    _patch(monkeypatch, fake)
    state, url = atd.probe_login_state(50070, gap=0.01, timeout_s=1.0, settle_s=0.0)
    assert state == atd.LOGIN_OK
    assert url == US_ORDERS


def test_probe_unknown_never_blocks(monkeypatch):
    """建页失败 ⇒ UNKNOWN（调用方按"已登录"保守处理，不乱触发授权）。"""
    def boom(*a, **kw):
        raise RuntimeError("CDP 挂了")

    monkeypatch.setattr(atd.cdp_transport, "create_target", boom)
    state, url = atd.probe_login_state(1)
    assert state == atd.LOGIN_UNKNOWN and url == ""


def test_probe_closes_its_own_tab_when_login_is_valid(monkeypatch):
    """探针页用完即关（用户口径：不要留孤儿标签页）。"""
    fake = _FakeCdp([US_ORDERS] * 4)
    _patch(monkeypatch, fake)
    atd.probe_login_state(50070, gap=0.01, timeout_s=1.0, settle_s=0.0)
    assert fake.closed == ["TID-1"]


def test_probe_keeps_the_login_tab_on_lost_for_auth_flow(monkeypatch):
    """判失效时那一页正好是认证页，留着给授权流程用（省一次导航）。"""
    fake = _FakeCdp([US_AUTH] * 3)
    _patch(monkeypatch, fake)
    atd.probe_login_state(57964, gap=0.01, timeout_s=1.0, keep_on_lost=True)
    assert fake.closed == []


# ---------------------------------------------------------------- 调用方契约
def test_run_auth_consults_the_probe_before_declaring_logged_in():
    """`run_auth` 判"已登录"之前必须经过探针，不能只看窗口里有没有那个页。"""
    src = open(os.path.join(_POWER, "lib", "auth_temu_driver.py"), encoding="utf-8").read()
    seg = src.split("def run_auth", 1)[1].split("for attempt in range", 1)[0]
    assert "probe_login_state(" in seg, "前置登录检查必须调用探针"
    assert "LOGIN_LOST" in seg, "探针判失效时必须继续走授权而不是返回已登录"


def test_buylabel_self_heals_once_on_auth_redirect():
    """被重定向到授权页时，订单页就绪检查必须**当场补一次授权**，而不是整批抛错。

    2026-11-02：BEL/BHY 每天都是「0 单 + rc=2」，修一次授权就能继续。
    自愈只能一次（`_auth_healed`），第二次仍不行要如实报错，不能无限重试。
    """
    src = open(os.path.join(_POWER, "lib", "temu_buylabel_driver.py"),
               encoding="utf-8").read()
    seg = src.split("def _orders_page_ready", 1)[1].split("def set_list_page_size", 1)[0]
    assert "call_auth_entry(" in seg, "订单页被重定向时必须调用唯一授权实现"
    assert "_auth_healed" in seg, "自愈必须只做一次（防无限重试）"
    assert "raise RuntimeError" in seg, "自愈失败后仍要如实抛错，不能静默吞掉"


# ---------------------------------------------------------------- 2026-11-27 回归：cookie 按域传 urls + 返回值常量 + SUCCESS 前回读
def test_probe_cookie_names_passes_domain_urls_and_skips_expired(monkeypatch):
    """`_probe_cookie_names` 必须给 `Network.getCookies` 传目标域 `urls` 且跳过已过期 cookie。"""
    import time as _t
    calls = []

    class _Cdp:
        def __init__(self, ws):
            self.ws = ws

        def send(self, method, params, timeout=8.0):
            calls.append((self.ws, method, params))
            return {"result": {"cookies": [
                {"name": "seller_temp", "expires": _t.time() + 3600},
                {"name": "mallid", "expires": -1},
                {"name": "stale_ck", "expires": _t.time() - 10},
            ]}}

    monkeypatch.setattr(atd.cdp_transport, "list_pages", lambda p: [
        {"url": "chrome-extension://xxx/error.html", "webSocketDebuggerUrl": "ws://ext"},
        {"url": "https://seller.kuajingmaihuo.com/login", "webSocketDebuggerUrl": "ws://login"},
    ])
    monkeypatch.setattr(atd.cdp_transport, "Cdp", _Cdp)

    got_us = atd._probe_cookie_names(59379, domain="us")
    got_cc = atd._probe_cookie_names(59379, domain="cc")
    assert got_us == {"seller_temp", "mallid"}
    assert "stale_ck" not in got_us
    assert calls[0] == ("ws://login", "Network.getCookies", {"urls": ["https://agentseller-us.temu.com/"]})
    assert calls[1] == ("ws://login", "Network.getCookies", {"urls": ["https://agentseller.temu.com/"]})


def test_probe_login_state_returns_constant_login_lost_on_missing_cookie(monkeypatch):
    """缺失关键 cookie 时必须返回 `atd.LOGIN_LOST`（`"lost"`），不能返回字面量 `"LOGIN_LOST"`。"""
    monkeypatch.setattr(atd, "_probe_cookie_names", lambda port, domain="us": {"sessionType"})
    st, url = atd.probe_login_state(59379, domain="cc")
    assert st == atd.LOGIN_LOST and st == "lost" and url == ""


def test_run_auth_checks_cookie_before_declaring_success():
    """`run_auth` 在每次宣称授权进入可用页之前，必须用 `_wait_seller_cookies` 回读目标域 cookie。"""
    src = open(os.path.join(_POWER, "lib", "auth_temu_driver.py"), encoding="utf-8").read()
    body = src.split("def run_auth", 1)[1].split("finally:", 1)[0]
    attempt_part = body.split("for attempt in range", 1)[1]
    assert attempt_part.count("_wait_seller_cookies(") >= 3, (
        "attempt 内成功、收尾复查、except 复核三处都必须回读目标域 cookie 落地")


# ---------------------------------------------------------------- 2026-11-27 自动登录（用户实测时序）
def test_auto_login_reloads_page_first():
    """★★ 用户 2026-11-27 口径：「你首先必须先刷新页面，在之后的操作」。

    这是「需人工验证码」误报的真正根因之一：紫鸟的自动填值是**页面加载时**触发的，
    登录页若是"打开很久的旧页"，它不会重新填 ⇒ 等多久都是空表单。
    """
    import inspect
    src = inspect.getsource(atd._auto_submit_auto_login)
    assert "location.reload()" in src, "必须先刷新页面（用户明确要求）"
    reload_at = src.find("location.reload()")
    # reload 必须排在任何 JS_STATE 读取之前
    first_state_read = src.find("pg.evaluate(JS_STATE)")
    assert 0 < reload_at < first_state_read, (
        "reload 必须在读取表单状态之前 —— 否则还是在读旧页面的空表单")


def test_auto_login_polls_for_async_fill_instead_of_single_read():
    """紫鸟填账密是**异步**的（实测约 6 秒），且填完**自己提交**。

    旧代码只等 2.5 秒读一次，读到空就 return False ⇒ 上游报
    「FAIL: 授权未完成（可能需人工验证码/多次失败）」，而其实再等几秒就好。
    守：必须有轮询循环 + 观察 URL 是否已自己跳走。
    """
    import inspect
    src = inspect.getsource(atd._auto_submit_auto_login)
    assert "deadline" in src and "while" in src, "必须轮询等待填充，不能只读一次"
    assert "/login" in src and "pg.url" in src, "必须观察紫鸟是否自己提交并跳走"
    assert "captcha" in src, "真出现验证码时仍要放弃（那是唯一真需要人的情况）"
    # 旧的 2.5 秒单次等待不许回来
    assert "wait_for_timeout(2500)" not in src, "不许退回「只等 2.5 秒读一次」的旧写法"


def test_auto_login_switches_off_qr_tab():
    """登录页默认停在**扫码 tab**（实测 0 个 input，只有 1 个 button，需要手机拍）。"""
    import inspect
    src = inspect.getsource(atd._auto_submit_auto_login)
    assert "手机号登录" in src and "邮箱登录" in src, "必须能切离扫码 tab"
    assert "JS_PICK_TAB" in src




def test_interrupted_seller_stay_is_unknown(monkeypatch):
    for urls in ([US_ORDERS, None, US_ORDERS], [US_ORDERS, "about:blank"], ["about:blank", US_ORDERS]):
        _patch(monkeypatch, _FakeCdp(urls))
        monkeypatch.setattr(atd, "_probe_cookie_names", lambda *a, **kw: None)
        clock = [0]
        monkeypatch.setattr(atd.time, "time", lambda: clock[0])
        monkeypatch.setattr(atd.time, "monotonic", lambda: clock[0])
        monkeypatch.setattr(atd.time, "sleep", lambda n: clock.__setitem__(0, clock[0]+n))
        assert atd.probe_login_state(1, gap=1, timeout_s=3, settle_s=2)[0] == atd.LOGIN_UNKNOWN


def test_auth_target_ignores_redirects_and_other_domain():
    assert atd._auth_kind(US_AUTH, "us") == "authentication"
    assert atd._auth_kind(US_AUTH, "cc") is None
    assert atd._auth_kind("https://example.org/login?redirect=" + SELLER_LOGIN) is None
    assert atd._auth_kind(SELLER_LOGIN) == "seller-login"


def test_empty_login_does_not_hide_region(monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(atd, "_pages_via_cdp", lambda port: [{"url": SELLER_LOGIN}, {"url": US_AUTH}])
    monkeypatch.setattr(atd.cdp_transport, "CdpPage", lambda port, t: t["url"])
    monkeypatch.setattr(atd, "_page_has_auth_ui", lambda pg: False)
    assert atd.find_auth_page(SimpleNamespace(port=1), "us") == (US_AUTH, "authentication")


def test_expired_session_waits_for_delayed_confirmation(monkeypatch):
    from unittest.mock import Mock
    cdp = Mock()
    cdp.snapshot_tabs.return_value = (set(), {})
    cdp.close_new_seller_pages.return_value = []
    monkeypatch.setattr(atd, "cdp_transport", cdp)
    monkeypatch.setattr(atd.time, "sleep", lambda n: None)
    region = (Mock(url=US_AUTH), "authentication")
    login = (Mock(url=SELLER_LOGIN), "seller-login")
    find = Mock(side_effect=[region, region, region, (None, None), login])
    monkeypatch.setattr(atd, "find_auth_page", find)
    probe = Mock(side_effect=[(atd.LOGIN_LOST, US_AUTH)] * 2 + [(atd.LOGIN_OK, US_ORDERS)])
    monkeypatch.setattr(atd, "probe_login_state", probe)
    for name, value in dict(_heal_hung_before_auth=0, _auto_login_fresh_page=False,
                            _click_region_goto=True, _page_has_auth_ui=True, log_record=None,
                            _sync_input_state=0, _check_auth_checkbox=True, _click_auth_confirm=True,
                            _wait_seller_page=US_ORDERS, _wait_seller_cookies=True).items():
        monkeypatch.setattr(atd, name, Mock(return_value=value))
    assert atd.run_auth(1, "test").startswith("OK")
    atd._click_auth_confirm.assert_called_once_with(login[0])
    assert probe.call_count == 3


def test_slow_landing_gets_full_observation(monkeypatch):
    fake = _FakeCdp([None] * 6 + [US_ORDERS])
    _patch(monkeypatch, fake)
    monkeypatch.setattr(atd, "_probe_cookie_names", lambda *a, **kw: None)
    clock = [0]
    monkeypatch.setattr(atd.time, "time", lambda: clock[0])
    monkeypatch.setattr(atd.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(atd.time, "sleep", lambda n: clock.__setitem__(0, clock[0]+n))
    assert atd.probe_login_state(1)[0] == atd.LOGIN_OK
    assert clock[0] == 22


def test_guard_retries_unknown_then_authorizes_expired_domain(monkeypatch):
    import auth_guard as guard
    import sys
    from unittest.mock import Mock
    monkeypatch.setitem(sys.modules, "ziniao_store", Mock(probe_port_by_window=lambda win: 1))
    monkeypatch.setitem(sys.modules, "login_state", Mock(fingerprint=lambda *a, **kw: {}))
    monkeypatch.setitem(sys.modules, "auth_temu_driver", atd)
    monkeypatch.setattr(guard, "heal_own_hung_pages", lambda port, **kw: port)
    probe = Mock(side_effect=[(atd.LOGIN_UNKNOWN, ""), (atd.LOGIN_LOST, "")])
    monkeypatch.setattr(atd, "probe_login_state", probe)
    auth = Mock(return_value={"ok": True})
    monkeypatch.setattr(guard, "ensure_auth", auth)
    assert guard.guard_store("BEL", domain="cc", window="test")["ok"]
    assert probe.call_count == 2
    assert auth.call_args.kwargs["extra_args"] == ["--domain", "cc"]
