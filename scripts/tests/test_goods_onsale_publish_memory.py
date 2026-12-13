# -*- coding: utf-8 -*-
"""钉住「在售款日更不得硬编码全量 vite 构建」——内存紧张时会撞 45 分钟上限。

报障（2026-12-12 / 2026-12-13 08:57 飞书告警，连续两天）：
    TEMU-Goods-OnSale-Daily  rc=267014（任务被调度器强杀）
    日志最后进展：[看板] 第 3 次下载失败 / 导出已成功、卡在发布阶段

本质（不是偶发）：本机常态只剩 ~400-500 MB 可用（31 chrome + 15 node + hubstudio），
而 `publish_admin.py --build` 跑 vite 要 1.2~1.6 GB ⇒ 导出早已成功，
构建却一路慢到被 Windows 45 分钟上限强杀。

修法：改走 `panel_refresh.py --request --wait`，它在 dist + 门禁齐备、JSON 够新时
自动选 `--data-only`（省 ~1.5 GB），只有必须时才退回 `--build`；同时复用发布锁。
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CMD = os.path.join(ROOT, "scripts", "tasks", "run_temu_goods_onsale.cmd")


def _src():
    with open(CMD, encoding="utf-8", errors="replace") as fh:
        return fh.read()


def test_publishes_via_panel_refresh():
    src = _src()
    assert "panel_refresh.py" in src, (
        "在售款日更必须经 panel_refresh.py 发布（自动选 --data-only 省内存），"
        "硬编码 --build 在内存紧张时会撞 45 分钟上限")


def test_no_hardcoded_full_build():
    src = _src()
    # 允许注释里提到 --build，但不允许真的调用 publish_admin.py --build
    for line in src.splitlines():
        s = line.strip()
        if s.startswith("REM") or s.startswith("::"):
            continue
        assert not ("publish_admin.py" in s and "--build" in s), (
            "不许直接调用 publish_admin.py --build：绕过了 panel_refresh 的内存/锁保护：%s" % s)


def test_launcher_is_ascii():
    """cmd.exe 按 OEM 代码页读 .cmd，非 ASCII 会破坏语法。"""
    raw = open(CMD, "rb").read()
    bad = [i for i, b in enumerate(raw) if b > 127]
    assert not bad, "run_temu_goods_onsale.cmd 必须纯 ASCII，发现 %d 个非 ASCII 字节" % len(bad)
