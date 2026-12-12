# -*- coding: utf-8 -*-
"""看板下载超时必须够短，避免网络抖动把预售提醒拖到 30 分钟超时被强杀。

报障（2026-12-12 飞书告警）：
    TEMU 预售/加库存提醒 运行失败，结果码 267014（任务被调度器强杀）
    日志最后进展：[看板] 第 3 次下载失败：HTTP Error 403: Forbidden

现场：08:50 那轮卡到超时被杀；09:35 auto_repair 重试即 rc=0。
看板 fetch_snapshot 已有 3 次重试 + 退缓存，但每次 _fetch_html 超时 60s，
3 次最坏 180s，叠加后续紫鸟抓取就容易撞上任务 30 分钟上限。
降单次超时到 <=20s：网络抖动快速失败退缓存，不让整条链拖到超时。
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SRC = os.path.join(ROOT, "scripts", "power", "lib", "temu_stock_topup.py")


def test_board_fetch_timeout_is_short():
    with open(SRC, encoding="utf-8") as fh:
        src = fh.read()
    m = re.search(r"def _fetch_html\([^)]*timeout:\s*float\s*=\s*([\d.]+)", src)
    assert m, "找不到 _fetch_html 的 timeout 默认值"
    timeout = float(m.group(1))
    assert timeout <= 20.0, (
        "看板单次下载超时 %.0fs 太长：3 次重试最坏 %.0fs，"
        "会把预售提醒拖到 30 分钟超时被强杀；应 <=20s 快速退缓存" % (timeout, timeout * 3))
