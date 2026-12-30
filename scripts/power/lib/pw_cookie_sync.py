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

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)


def default_cookie_file() -> str:
    return os.environ.get("PW_COOKIE_FILE") or os.path.join(
        os.path.expanduser("~"), ".agents", "skills", "powerwarehouse-ops",
        "scripts", "cookie.txt")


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
            return False
        if not pw_browser.is_logged_in(pg):
            _say("[pw-cookie] Chrome profile 已不在登录态（需要人工过滑块验证后重登）")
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
            return False
        tmp = cookie_file + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="") as fh:
            fh.write(header + "\n")
        os.replace(tmp, cookie_file)
        _say("[pw-cookie] 已写回 %s（%d 字符 / %d 个键）" % (cookie_file, len(header), len(seen)))
        return True
    except Exception as e:  # noqa: BLE001
        _say("[pw-cookie] 刷新失败：%s" % str(e)[:140])
        return False
