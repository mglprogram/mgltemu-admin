"""钉住「拉起 bsk daemon 绝不弹 cmd 窗口」（2026-11-30 用户报障）。

报障：截图里一个常驻的 `bskdaemon - cmd.exe` 黑框，内容是
`bsk-daemon-fg.bat` 的 daemon 启动日志（`bsk::daemon::start ... ipc named-pipe
server listening`），关掉又来。

根因（三处叠加，都在"拉起 daemon"的代码里）：
  ① `subprocess.Popen(["cmd","/c","start","/min", bat])` —— `start /min` 只是
     **最小化**，窗口仍在任务栏；
  ② bsk 自己会生成 `bsk-daemon-fg.bat` 并用 **`cmd /K`** 启动它，`/K` 的语义是
     "执行完**不退出**" ⇒ 黑框常驻；父进程死了它还活着（2026-11-30 实测：
     pid 16304 `/K "..."` 存活，而它的父进程 24380 早已 gone）；
  ③ 用了 `DETACHED_PROCESS` —— 按 `scripts/lib/quiet.py` 的结论，它会让**子孙**
     进程新建**可见**控制台（2026-10-14 已复现过同类事故）。

修法：**不再经 cmd 中转**，直接 `Popen(["bsk.exe","daemon","start","--foreground"])`
并带 `CREATE_NO_WINDOW`（+ 隐藏 STARTUPINFO 兜底）。

这些断言是**源码级**的：只要有人把那行 `start /min` / `cmd /K` /
`DETACHED_PROCESS` 改回来，测试就红。
"""

import os
import re

import pytest

DRIVER = r"C:\Users\saing\.agents\skills\pw-new-product\lib\pw_driver.py"
COMBO = r"C:\Users\saing\.agents\skills\pw-combo-product\run_combo.py"

TARGETS = [DRIVER, COMBO]


def _src(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _code_only(path):
    """去掉注释后的代码。

    ⚠ 这些文件的 docstring 里**故意**写了 `start /min` / `DETACHED_PROCESS` / `cmd /K`
    来解释踩过的坑，直接对全文断言会把说明文字判成违规。所以只查真正的代码：
    用 ast 取不出注释，这里按行剥 `#` 注释 + 跳过三引号块。
    """
    src = _src(path)
    out = []
    in_triple = None
    for line in src.splitlines():
        s = line.lstrip()
        # 进入/退出三引号块（粗略但够用：这些文件没有嵌套三引号）
        if in_triple is None:
            for q in ('"""', "'''"):
                if s.startswith(q):
                    if s.count(q) == 1:
                        in_triple = q
                    break
            else:
                q = None
            if in_triple is not None or (q and s.startswith(q)):
                continue
        else:
            if in_triple in s:
                in_triple = None
            continue
        # 去掉行尾注释（保守：只处理 `#` 前不是引号的情况）
        code = line.split("  #")[0].split("\t#")[0]
        if code.strip().startswith("#"):
            continue
        out.append(code)
    return "\n".join(out)


def _available():
    return [p for p in TARGETS if os.path.exists(p)]


def test_targets_exist():
    assert _available(), "找不到被守护的脚本（pw_driver.py / run_combo.py）"


@pytest.mark.parametrize("path", _available(), ids=lambda p: os.path.basename(p))
class TestNoCmdPopup:
    def test_no_start_min(self, path):
        """不许再用 `start /min` 等 cmd 中转（它只最小化，不隐藏）。"""
        code = _code_only(path)
        assert not re.search(r'"start"\s*,\s*"/min"', code), (
            "%s 仍在用 `cmd /c start /min` 拉 daemon —— 窗口会留在任务栏" % path)
        assert "start /min" not in code, "%s 的**代码**里仍含 `start /min`" % path

    def test_no_detached_process(self, path):
        """不许用 DETACHED_PROCESS：它逼子孙进程新建**可见**控制台。"""
        code = _code_only(path)
        assert "DETACHED_PROCESS" not in code, (
            "%s 的代码仍引用 DETACHED_PROCESS（已知会让后代弹黑框）" % path)

    def test_no_cmd_k_slash(self, path):
        """不许自己拼 `cmd /K`（跑完不退出 ⇒ 常驻黑框）。"""
        code = _code_only(path)
        assert '"/K"' not in code and " '/K'" not in code, (
            "%s 出现 `/K` 参数，会造出常驻窗口" % path)

    def test_uses_create_no_window(self, path):
        """必须是 CREATE_NO_WINDOW（0x08000000）或显式同值。"""
        code = _code_only(path)
        assert ("0x08000000" in code) or ("CREATE_NO_WINDOW" in code), (
            "%s 没有给子进程 CREATE_NO_WINDOW" % path)

    def test_launches_bsk_directly(self, path):
        """应直接 Popen bsk.exe，而不是绕一层 cmd。"""
        code = _code_only(path)
        assert '"daemon"' in code and '"start"' in code, "%s 没拼 daemon start 参数" % path
        assert "--foreground" in code, "%s 缺 --foreground" % path

    def test_has_escape_hatch(self, path):
        """留人肉调试的开关，否则日后有人为了看日志又把窗口放回来。"""
        code = _code_only(path)
        assert "BSK_SHOW_CONSOLE" in code, (
            "%s 缺 BSK_SHOW_CONSOLE 调试开关（没有它别人会去改回 start /min）" % path)
