# -*- coding: utf-8 -*-
"""钉住「SHEIN 白名单自愈必须逐主体加白」——这是 2026-12-13 的本质缺陷。

报障（2026-12-13 08:57）：
    TEMU-SHEIN-OnSale-Daily  rc=1
    原因：401 openapi00002 "IP is not in the whitelist: 116.4.97.65"

为什么自愈没救回来：
    `shein_client._heal_ip_whitelist()` 原来调 `shein_whitelist.py add`（不带 --account），
    只给**默认账号**加白。而 SHEIN 白名单**按主体分开**
    （TELALEO / BD / BAN / BE 各一份）⇒ BAN / BE 根本没被加上，当天照样 401。
    `shein_egress_guard.py` 2026-12-05 已修过同一个坑，自愈路径一直没跟上。

另外本机是双 WAN 50/50，两条线各有一个动态 IP：单次采样只抓一条，
换连接就撞另一条 ⇒ 采样多次把碰到的 IP 全部加白。
"""
import os
import re

SKILL = os.path.join(os.path.expanduser("~"), ".agents", "skills", "shein-buylabel")
CLIENT = os.path.join(SKILL, "scripts", "shein_client.py")


def _src():
    if not os.path.exists(CLIENT):
        import pytest
        pytest.skip("找不到 shein-buylabel/scripts/shein_client.py")
    with open(CLIENT, encoding="utf-8") as fh:
        return fh.read()


def test_heal_passes_account_per_subject():
    """自愈必须逐个主体调 add --account，不能只加默认账号。"""
    src = _src()
    m = re.search(r"def _heal_ip_whitelist\((.{0,4000}?)\n(?=def |\Z)", src, re.S)
    assert m, "找不到 _heal_ip_whitelist 定义"
    body = m.group(1)
    assert "--account" in body, (
        "_heal_ip_whitelist 必须传 --account：SHEIN 白名单按主体分开，"
        "只加默认账号会让 BAN/BE 继续 401 openapi00002")
    assert "_WL_SUBJECTS" in body, (
        "_heal_ip_whitelist 必须遍历 _WL_SUBJECTS 逐主体加白")


def test_subjects_constant_covers_all_four():
    src = _src()
    m = re.search(r"_WL_SUBJECTS\s*=\s*\(([^)]*)\)", src)
    assert m, "缺少 _WL_SUBJECTS 常量"
    got = {x.strip().strip('"\'') for x in m.group(1).split(",") if x.strip()}
    assert got == {"TELALEO", "BD", "BAN", "BE"}, "主体集合应为 TELALEO/BD/BAN/BE，实际 %s" % got


def test_heal_samples_multiple_ips():
    """双 WAN 轮换：必须多采样，把两条线的 IP 都加白。"""
    src = _src()
    m = re.search(r"_WL_SAMPLE\s*=\s*(\d+)", src)
    assert m, "缺少 _WL_SAMPLE 常量"
    assert int(m.group(1)) >= 3, "双 WAN 需多次采样才能凑齐两条线的 IP"
