# -*- coding: utf-8 -*-
"""SHEIN 白名单「按主体加白」守卫（2026-12-02 用户报「每个店铺对应主体的 IP 白名单」）。

故障现象
--------
BD / BAN / BE 三个 SHEIN 店的开放接口一律 401：

    {"msg":"IP is not in the whitelist: 116.4.96.170","code":"openapi00002"}

而同一台机器、同一出口 IP，TELALEO（BS 店）却是 `code=0` 正常。

根因
----
SHEIN 的 IP 白名单是**按应用分开**的，每个应用挂在各自的开放平台后台账号下
（`config.json → shein_openapi_portal.accounts`: TELALEO / BD / BAN / BE）。
自动自愈 `_auto_whitelist_current_ip()` 当初**不传 `--account`**，
`shein_whitelist.py` 于是退回默认账号（TELALEO 那套）——

  ⇒ 把 IP 加进了 **TELALEO** 的白名单；
  ⇒ BD/BAN/BE 照旧 401；
  ⇒ 而日志打印「白名单自愈 ✅ 全部已在白名单」，**假成功**。

「假成功」比不修更坏：下一次排查会以为白名单已经对了，去查密钥、查网络。
所以这里把两件事钉死：
  ① 加白必须带本店主体；
  ② 拿不到主体时**宁可不加**并明确报错，绝不回落到别的账号。
"""
from __future__ import annotations

import os
import re
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_POWER = os.path.join(os.path.dirname(_HERE), "power")
if _POWER not in sys.path:
    sys.path.insert(0, _POWER)

_SRC = os.path.join(_POWER, "run_temu_fulfill.py")


def _src() -> str:
    with open(_SRC, encoding="utf-8") as f:
        return f.read()


def _fn_body(name: str) -> str:
    """取某个顶层函数的源码片段（到下一个顶层 def 为止）。"""
    src = _src()
    m = re.search(r"^def %s\(.*?(?=^def )" % re.escape(name), src, re.S | re.M)
    assert m, "找不到函数 %s" % name
    return m.group(0)


def test_whitelist_helper_accepts_subject():
    """`_auto_whitelist_current_ip` 必须收 `subject` 参数（按主体加白的入口）。"""
    body = _fn_body("_auto_whitelist_current_ip")
    assert "subject" in body.split(")")[0], "签名里没有 subject：又退回单账号加白了"


def test_whitelist_passes_account_flag():
    """必须把 `--account <主体>` 传给 shein_whitelist.py。"""
    body = _fn_body("_auto_whitelist_current_ip")
    assert '"--account"' in body, "没给 shein_whitelist.py 传 --account → 只会加默认账号"

    # 而且必须是拿变量拼进去的，不能写死某个账号
    assert re.search(r'args\s*\+=\s*\["--account",\s*subj\]', body), \
        "--account 的值应当来自 subject 参数"


def test_whitelist_refuses_without_subject():
    """拿不到主体时必须 return False（不加白），不许回落到默认账号。"""
    body = _fn_body("_auto_whitelist_current_ip")
    # else 分支里要有 return False，且日志要讲清楚为什么
    assert "return False" in body
    seg = body.split("else:")[1] if "else:" in body else ""
    assert "return False" in seg, "没有主体时居然继续往下加白（会加错账号）"
    assert "白名单按应用分开" in seg or "加错账号" in seg, "没说明为什么不加"


@pytest.mark.parametrize("call", [
    "if _auto_whitelist_current_ip(log=log, subject=subj):",
    "if _auto_whitelist_current_ip(log=log, subject=_shein_subject(store)):",
])
def test_every_call_site_passes_subject(call):
    """两个自愈调用点（导表 / 买面单）都必须带主体。"""
    assert call in _src(), "调用点没带 subject：%s" % call


def test_no_bare_call_sites_remain():
    """不许再有 `_auto_whitelist_current_ip(log=log)` 这种不带主体的旧写法。"""
    src = _src()
    bare = re.findall(r"_auto_whitelist_current_ip\(log=log\)", src)
    assert not bare, "还有 %d 处不带主体的调用" % len(bare)


def test_each_subject_maps_to_its_own_config_account():
    """四个主体在 config 里各有独立账号 —— 这是「必须按主体加白」的事实基础。

    这条不是测我们的代码，是把**外部约定**锁住：哪天配置被合并成一个账号，
    测试会立刻红，提醒「白名单按应用分开」这个前提变了。
    """
    import json

    cfg_p = os.path.expanduser("~/.agents/skills/shein-buylabel/config.json")
    if not os.path.exists(cfg_p):
        pytest.skip("本机无 shein-buylabel/config.json")
    cfg = json.load(open(cfg_p, encoding="utf-8"))
    accounts = (cfg.get("shein_openapi_portal") or {}).get("accounts") or {}
    if not accounts:
        pytest.skip("config 未配 shein_openapi_portal.accounts")

    seen = {}
    for key, v in accounts.items():
        acct = str((v or {}).get("account") or "").strip().lower()
        if acct:
            seen.setdefault(acct, []).append(key)
    # 至少要有两个不同账号，否则「按主体」这件事就不成立
    assert len(seen) >= 2, "只配了 %d 个开放平台账号，无法按主体加白" % len(seen)
    # 每个账号最多对应一个主体（同账号多主体说明配置写错了）
    dup = {a: ks for a, ks in seen.items() if len(ks) > 1}
    assert not dup, "同一个开放平台账号被多个主体复用（白名单会互相覆盖）：%s" % dup
