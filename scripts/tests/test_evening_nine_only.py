# -*- coding: utf-8 -*-
"""夜班库存任务必须「九部 + 十部都刷新」的守门测试。

用户口径演变（两次，别只看最后一条）
------------------------------------
2026-12-02 第一次：「TEMU-Stock-LX-Evening：取消刷新领星改成更新九部面板数据」
           → 改成 `--source nine`。
2026-12-02 第二次（**最终**）：「回滚，即更新十部面板，也同步九部面板」
           → 回到 `--source all`，九部十部都刷。

为什么最终不能只刷九部
----------------------
十部的业务数据靠 `build_ten_from_linxing` 从领星 json 生成，九部只刷自己
不会带上十部 ⇒ 十部在 17:30 之后就不再更新业务数据，只剩总库存列随领星动。
用户要的是「两边都同步」，所以必须 `--source all`。

保留的历史教训（本测试也锁住）
------------------------------
`fetch_stock_track.py` 的 payload 只用**本次抓的** sources 覆盖写盘。
所以单源重抓（如 `--source nine`）会把另一部整块抹掉：

    2026-12-02 实测：sources 只剩 ['nine']，十部 115 行凭空消失

`--keep-others` 就是为这个加的：单源重抓时把磁盘上另一部原样搬过来。
`--source all` 时它没有实际作用，但留在命令里，免得有人改回单源时踩同一个坑。
"""
from __future__ import annotations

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


def _cmd_calls(script: str) -> list[str]:
    """夜班脚本里**真正执行**的行（排除 REM 注释）。"""
    text = _cmd_bytes().decode("utf-8")
    return [ln for ln in text.splitlines()
            if script in ln and not ln.lstrip().startswith("REM")]


# ---------------------------------------------------------------- 最终口径

def test_evening_refreshes_both_boards():
    """最终口径：`--source all`（九部 + 十部都刷）。"""
    calls = _cmd_calls("fetch_stock_track.py")
    assert calls, "夜班脚本里没找到 fetch_stock_track 调用"
    for c in calls:
        assert "--source all" in c, \
            "夜班没有同时刷九部+十部（用户 2026-12-02 最终令）：%s" % c
        assert "--source nine" not in c, "又退回只刷九部了：%s" % c


def test_evening_still_fetches_linxing_first():
    """第一步必须是领星 —— 十部靠它生成、总库存列唯一的来源。"""
    calls = _cmd_calls("fetch_linxing_stock.py")
    assert calls, "夜班不再拉领星 ⇒ 十部会变 0 行、总库存列变空"


def test_evening_keeps_keep_others():
    """`--keep-others` 保留：将来若改回单源，不会静默抹掉另一部。"""
    calls = _cmd_calls("fetch_stock_track.py")
    for c in calls:
        assert "--keep-others" in c, \
            "少了 --keep-others：改回单源时会抹掉另一部（实测过）：%s" % c


def test_evening_cmd_is_ascii_and_crlf():
    """cmd.exe 按 OEM 代码页读 .cmd：必须纯 ASCII + CRLF。"""
    raw = _cmd_bytes()
    bad = [b for b in raw if b > 127]
    assert not bad, "非 ASCII 字节 %d 个（中文注释会让 cmd 语法炸）" % len(bad)
    assert raw.count(b"\r\n") == raw.count(b"\n"), "混用 CRLF/LF"


# ---------------------------------------------------------------- 支撑能力

def test_keep_others_flag_exists():
    """`--keep-others` 必须存在（单源重抓保住另一部）。"""
    assert '"--keep-others"' in _tracker_src()


def test_keep_others_merges_previous_sources():
    """实现上必须是把磁盘里旧的 sources 搬进本次 payload，而不是重抓。"""
    src = _tracker_src()
    assert "keep_others" in src
    assert "PUBLIC_JSON.read_text" in src
    assert re.search(r"if _k not in sources", src), "应当只补缺失的源，别覆盖本次抓的"


def test_keep_others_survives_missing_file():
    """磁盘上还没有上一份时不能崩（首次运行 / 被清过）。"""
    assert "FileNotFoundError" in _tracker_src()
