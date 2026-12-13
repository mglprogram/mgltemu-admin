# -*- coding: utf-8 -*-
"""钉住「SHEIN 出口 IP 自愈必须按 /24 网段加白，而不是只加当前单个 IP」。

报障（2026-12-13 08:57 飞书告警）：
    TEMU-Goods-OnSale-Daily  rc=267014（超时强杀）
    TEMU-SHEIN-OnSale-Daily  rc=1
    原因：401 openapi00002 "IP is not in the whitelist: 116.4.97.65"

本质（不是偶发）：本机双 WAN 动态拨号，**一天内出口 IP 多次漂移**。
实测 2026-12-13：03:50 守卫测到 116.4.97.172（通过、收工）→ 07:30 任务跑时
已漂到 116.4.97.65（被拒）→ 09:11 又变成 169.128.54.55。
守卫「测一次当前 IP、通过就收工」的模型根本不匹配动态拨号；白名单里散着
10 条历史单 IP（113.102.237.84 / 116.4.97.65 / 169.128.54.55 …）全是追着补的。

修法：自愈时把**当前 IP 所在 /24** 加白 —— 一条覆盖 256 个地址，一次顶住
整天的漂移（同一 /24 内漂移不再失效）。名额可控：余量 291，/24 只吃 256 内的
未覆盖部分。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
GUARD = os.path.join(ROOT, "scripts", "tasks", "shein_egress_guard.py")


def _src():
    with open(GUARD, encoding="utf-8") as fh:
        return fh.read()


def test_guard_has_cidr_helper():
    """必须有一个把 IP 转成所在 /24 的函数（而不是直接拿裸 IP 去加白）。"""
    src = _src()
    assert re.search(r"def _ip_to_24\b", src), (
        "缺少 _ip_to_24()：自愈必须按 /24 加白，否则动态拨号每次漂移都会失效")


def test_autofix_passes_cidr_not_bare_ip():
    """--fix 分支必须按 /24 加白，不能传空串（空串=只加当前单 IP，漂移即失效）。"""
    src = _src()
    m = re.search(r"for s in sorted\(bad\):(.{0,700})", src, re.S)
    assert m, "找不到 --fix 的逐主体加白分支"
    body = m.group(1)
    assert "add_whitelist(" in body, "加白分支里没有调用 add_whitelist"
    # 不能是 add_whitelist("", ...)：那等于只加当前单个 IP
    assert not re.search(r'add_whitelist\(\s*""', body), (
        'add_whitelist("") 只加当前单 IP，动态拨号下次漂移就失效')
    # 必须用到 _ip_to_24 的结果（同一函数体内）
    head = src[:m.start()]
    assert "_ip_to_24(" in src[m.start():m.start() + 1200] or "_ip_to_24(" in head, (
        "--fix 必须经由 _ip_to_24() 把 IP 转成 /24 再加白")
