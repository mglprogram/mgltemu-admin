# -*- coding: utf-8 -*-
"""从 pw_browser 的 Chrome profile 刷新帕沃尔 cookie.txt（2026-12-30）。

背景：帕沃尔 login.php 新增滑动验证码（页面提示「请先完成滑动验证」），
HTTP 账号密码登录不再可用；只能依赖浏览器会话的 cookie。
- `document.cookie` 只能拿到非 HttpOnly 的 5 个键（且很快过期）；
- 用 CDP `Network.getAllCookies` 可以拿到全量（含 ECS[remember] 等 9 个键，约 1858 字符）。

本模块：pw_browser.ensure() 复用/启动 9333 无头 Chrome profile → 确认已登录 →
CDP Network.getAllCookies → 过滤 powerwarehouse.net → 写回 powerwarehouse-ops/scripts/cookie.txt。
"""
from __future__ import annotations

import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

#: 自动刷新失败飞书告警的冷却（秒）——同一故障 30 分钟内只推一条，避免每次登录失败都刷屏。
ALERT_COOLDOWN_SEC = 1800
_ALERT_STATE_ENV = "PW_COOKIE_ALERT_STATE"


def default_cookie_file() -> str:
    return os.environ.get("PW_COOKIE_FILE") or os.path.join(
        os.path.expanduser("~"), ".agents", "skills", "powerwarehouse-ops",
        "scripts", "cookie.txt")


def _alert_state_path() -> str:
    env = os.environ.get(_ALERT_STATE_ENV)
    if env:
        return env
    root = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
    return os.path.join(root, "_logs", "pw-cookie-alert.json")


def _alert_refresh_failed(reason: str, log=None) -> None:
    """cookie 自动刷新失败 → 推 TEMU 机器人群（30 分钟冷却；绝不抛异常）。2026-12-30 用户令。"""
    try:
        state = _alert_state_path()
        now = time.time()
        last = 0.0
        try:
            with open(state, encoding="utf-8") as fh:
                last = float(json.load(fh).get("last") or 0)
        except Exception:  # noqa: BLE001
            last = 0.0
        if now - last < ALERT_COOLDOWN_SEC:
            return
        scripts = os.path.dirname(os.path.dirname(HERE))
        if scripts not in sys.path:
            sys.path.insert(0, scripts)
        import notify_push  # noqa: PLC0415
        title = "TEMU 帕沃尔 cookie 自动刷新失败"
        msg = ("帕沃尔 cookie.txt 自动刷新失败，帕沃尔相关任务会登录失败。\n"
               "原因：%s\n"
               "处理：打开 powerwarehouse.net 过一次滑块验证并登录（博盈通豪2 / 14450），"
               "然后等下一轮任务自动刷新 cookie.txt。" % str(reason)[:200])
        ok, info = notify_push.push_group(title, msg)
        try:
            os.makedirs(os.path.dirname(state), exist_ok=True)
            with open(state, "w", encoding="utf-8") as fh:
                json.dump({"last": now, "reason": str(reason)[:200], "ok": bool(ok)},
                          fh, ensure_ascii=False)
        except Exception:  # noqa: BLE001
            pass
        if log is not None:
            try:
                log("[pw-cookie] 飞书告警：%s %s" % ("OK" if ok else "失败", str(info)[:80]))
            except Exception:  # noqa: BLE001
                pass
    except Exception:  # noqa: BLE001
        pass


def refresh_cookie_file(cookie_file: str = "", log=None) -> bool:
    """用 pw_browser 的 Chrome profile 全量 cookie 覆盖 cookie.txt。成功返回 True。"""
    def _say(msg: str) -> None:
        if log is not None:
            try:
                log(msg)
            except Exception:  # noqa: BLE001
                pass

    cookie_file = cookie_file or default_cookie_file()
    try:
        import pw_browser  # noqa: PLC0415
        pg, _created = pw_browser.ensure(log=log or (lambda m: None))
        if pg is None:
            _say("[pw-cookie] 无法获取 pw_browser 页面")
            _alert_refresh_failed("无法获取 pw_browser 页面（pw_browser.ensure 返回 None）", log)
            return False
        if not pw_browser.is_logged_in(pg):
            _say("[pw-cookie] Chrome profile 已不在登录态（需要人工过滑块验证后重登）")
            _alert_refresh_failed("Chrome profile 已不在登录态（需要人工过滑块验证重登）", log)
            return False
        cdp = pg.cdp_session()
        res = cdp.send("Network.getAllCookies", {})
        cookies = ((res or {}).get("result") or {}).get("cookies") or []
        pick = [c for c in cookies
                if "powerwarehouse.net" in (c.get("domain") or "") and c.get("name")]
        seen = {}
        for c in pick:
            k = c["name"]
            if k not in seen or (c.get("path") == "/" and seen[k].get("path") != "/"):
                seen[k] = c
        header = "; ".join("%s=%s" % (c["name"], c["value"])
                           for c in sorted(seen.values(), key=lambda x: x["name"]))
        if "ECS[user_id]" not in header or "ECS_ID" not in header:
            _say("[pw-cookie] Chrome profile 里没有帕沃尔登录 cookie")
            _alert_refresh_failed("Chrome profile 里没有帕沃尔登录 cookie", log)
            return False
        tmp = cookie_file + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="") as fh:
            fh.write(header + "\n")
        os.replace(tmp, cookie_file)
        _say("[pw-cookie] 已写回 %s（%d 字符 / %d 个键）" % (cookie_file, len(header), len(seen)))
        return True
    except Exception as e:  # noqa: BLE001
        _say("[pw-cookie] 刷新失败：%s" % str(e)[:140])
        _alert_refresh_failed(str(e), log)
        return False
