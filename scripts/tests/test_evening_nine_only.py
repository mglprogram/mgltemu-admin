# -*- coding: utf-8 -*-
"""夜班库存任务改为「只刷九部」的守门测试（2026-12-02 用户令）。

用户原话：
    「TEMU-Stock-LX-Evening：取消刷新领星改成更新九部面板数据」

查清事实后与用户确认的口径：
    **只重抓九部；领星保留下来作为十部的数据源。**

为什么不能真的"去掉领星"
------------------------
1. 十部**是从领星口径生成的**（`build_ten_from_linxing`），不是抓来的；
   领星没数据 ⇒ 十部 0 行。
2. 页面「总库存」列的唯一来源也是领星（`lxTotal`）。
所以"取消刷新领星"落在**目的**上（不再以更新领星面板为目标），
不落在**动作**上（仍要拉一次给十部用）。

实测发现的一个坑（本测试主要锁这个）
------------------------------------
`fetch_stock_track.py` 的 payload 只用**本次抓的** sources 覆盖写盘。
所以 `--source nine` 单独跑会把十部**整块抹掉**：

    2026-12-02 实测：sources 只剩 ['nine']，十部 115 行凭空消失

⇒ 单源重抓必须带 `--keep-others`（新增），它把磁盘上另一部原样搬过来。
"""
from __future__ import annotations

import json
import os
import re
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SCRIPTS = os.path.dirname(_HERE)
_TRACKER = os.path.join(_SCRIPTS, "goods", "fetch_stock_track.py")
_CMD = os.path.join(_SCRIPTS, "tasks", "run_temu_stock_lx_evening.cmd")


def _tracker_src() -> str:
    with open(_TRACKER, encoding="utf-8") as f:
        return f.read()


def _cmd_bytes() -> bytes:
    with open(_CMD, "rb") as f:
        return f.read()


# ---------------------------------------------------------------- 命令行开关

def test_keep_others_flag_exists():
    """`--keep-others` 必须存在（单源重抓保住另一部）。"""
    assert '"--keep-others"' in _tracker_src()


def test_keep_others_merges_previous_sources():
    """实现上必须是把磁盘里旧的 sources 搬进本次 payload，而不是重抓。"""
    src = _tracker_src()
    assert "keep_others" in src
    # 必须读旧文件
    assert "PUBLIC_JSON.read_text" in src
    # 只搬「本次没有的」那些源
    assert re.search(r"if _k not in sources", src), "应当只补缺失的源，别覆盖本次抓的"


def test_keep_others_survives_missing_file():
    """磁盘上还没有上一份时不能崩（首次运行 / 被清过）。"""
    src = _tracker_src()
    assert "FileNotFoundError" in src, "没处理首跑的情况"


# ---------------------------------------------------------------- 夜班脚本

def test_evening_cmd_pulls_nine_only():
    """夜班第二步必须是 `--source nine`，不再 `--source all`。"""
    text = _cmd_bytes().decode("utf-8")
    calls = [ln for ln in text.splitlines()
             if "fetch_stock_track.py" in ln and not ln.lstrip().startswith("REM")]
    assert calls, "夜班脚本里没找到 fetch_stock_track 调用"
    for c in calls:
        assert "--source nine" in c, "夜班仍在跑 %s" % c
        assert "--source all" not in c, "夜班还在跑 --source all"


def test_evening_cmd_passes_keep_others():
    """夜班必须带 --keep-others，否则十部会被抹掉。"""
    text = _cmd_bytes().decode("utf-8")
    calls = [ln for ln in text.splitlines()
             if "fetch_stock_track.py" in ln and not ln.lstrip().startswith("REM")]
    for c in calls:
        assert "--keep-others" in c, \
            "夜班少了 --keep-others ⇒ 十部 115 行会被抹掉（实测过）：%s" % c


def test_evening_cmd_still_fetches_linxing():
    """领星那一步必须保留 —— 十部靠它生成、总库存列也靠它。"""
    text = _cmd_bytes().decode("utf-8")
    calls = [ln for ln in text.splitlines()
             if "fetch_linxing_stock.py" in ln and not ln.lstrip().startswith("REM")]
    assert calls, "夜班不再拉领星 ⇒ 十部会变 0 行、总库存列变空"


def test_evening_cmd_is_ascii_and_crlf():
    """cmd.exe 按 OEM 代码页读 .cmd：必须纯 ASCII + CRLF。"""
    raw = _cmd_bytes()
    bad = [b for b in raw if b > 127]
    assert not bad, "非 ASCII 字节 %d 个（中文注释会让 cmd 语法炸）" % len(bad)
    assert raw.count(b"\r\n") == raw.count(b"\n"), "混用 CRLF/LF"
