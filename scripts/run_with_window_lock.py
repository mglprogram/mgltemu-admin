# -*- coding: utf-8 -*-
"""run_with_window_lock.py — 在紫鸟窗口锁内跑一条命令（给 run_*.cmd 用的通用包装）。

为什么有它（2026-10-14 立）：
    6 个任务会用到紫鸟店铺窗口。把锁逻辑写进每个业务脚本内部，要改 6 处、且各自的
    退出码语义不同（HARD STOP 42 / 3 / 4 混用）；写进每个 .cmd 又要复制 5 遍。
    这个包装把「取锁 → 跑 → 放锁 → 退出码照常透传」收敛成一处，.cmd 只改一行。

用法（在 run_*.cmd 里替换原来的 python 调用）：
    python scripts\\run_with_window_lock.py --window "BHY+BEL" --action presale ^
        -- cmd /c python scripts\\bel_goods\\run_presale.py run

拿不到锁时：
    · 默认 exit 5 + 打一行 `[WINDOW BUSY]`（**不硬插、不双跑**）；
    · 打 `--wait 120` 可先等最多 120 秒再放弃（给"知道它可能刚跑完"的场合用）。

退出码：被包裹命令的退出码**原样透传**（锁只负责互斥，不改业务语义）。

★ 2026-10-29 加：**取到锁之后、跑业务之前，先巡检默认页面**（商品列表/销量分析/
  生命周期/订单列表），缺哪个补哪个，补的**留着**（用户口径：「发现我默认的页面哪个不存在，
  就帮我打开」）。判据与实现单点在 `scripts/power/lib/store_pages.py`。
  它只补页：不开窗、不关窗、不关任何已有页；窗口没开就跳过（该报错的照报）。
  想关掉：`--no-ensure-pages`。
"""
from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys


def _shield_console_signals() -> None:
    """忽略控制台 Ctrl+C / Ctrl+Break —— 无人值守任务不允许被 console 中断打死。

    ★★ 2026-12-21 根因修复（真机：04:00 那班 04:16 主进程在 `t.join()` 收到 KeyboardInterrupt，
      7 店只跑完 BE 与部分 BHY，其余 5 家一行日志都没有）。
      之前 `ctrlc_shield` 只通过 PYTHONPATH 护住了**子进程**；本文件是 .cmd 起的
      第一个 Python 进程，它自己没屏蔽 ⇒ 一记 CTRL_C 就能把整条链打断。
      这里与 `power/lib/ctrlc_shield/sitecustomize.py` 对称，主进程也 SIG_IGN；
      卡死仍有界：subprocess timeout 用 TerminateProcess 收，信号处理器吞不掉。
    """
    for name in ("SIGINT", "SIGBREAK"):
        sig = getattr(signal, name, None)
        if sig is None:
            continue
        try:
            signal.signal(sig, signal.SIG_IGN)
        except (OSError, RuntimeError, ValueError):
            pass

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
if os.path.join(_HERE, "power", "lib") not in sys.path:
    sys.path.insert(0, os.path.join(_HERE, "power", "lib"))

import window_lock  # noqa: E402

#: 拿不到窗口锁的退出码（**独立取值**，与业务退出码 1/3/4/42 都不撞，便于日志一眼分辨）
BUSY_EXIT = 5


def _sweep_leftover_pages(window_key: str) -> None:
    """开跑前清掉窗口里**已经堆下的**过程页。**best-effort，任何异常都不阻断业务。**

    为什么放在这一层（2026-11-12 用户截图：窗口里 5 个标签页有 4 个是脚本留下的
    「订单详情 / 在线下单 / 商品流量」）：
      * 驱动自己的 `close()` 只能收**本次**新开的页（靠 baseline 比对），
        已经堆下的页对每个新任务来说都是 baseline ⇒ 永远关不掉；
      * 这里是**唯一**"刚拿到窗口锁、业务还没开始、且一定在两店作业之前"的位置，
        清在这里不会打断任何正在跑的东西。

    清哪些：只清 `cdp_transport.CLOSE_IF_OWNED_HINTS` 里的过程页
      （批量在线下单 / 订单详情 / 导出订单 / 运单 / 商品流量）+ 按单号过滤的单批订单页。
    **不清**：`orders.html` 干净列表页、`goods/*`、`newon/*`、`/main/data-center/*`
      —— 那些是任务目标页和用户工作面（2026-10-27 / 10-28 两次事故的教训）。
    """
    if not window_key:
        return
    try:
        import cdp_transport as cdp                     # noqa: PLC0415
        import ziniao_store as zs                       # noqa: PLC0415
        for win in _windows_of(window_key):
            port = zs.probe_port_by_window(win)
            if not port:
                continue
            closed = cdp.sweep_transient_pages(
                port, log=lambda m: print(m, flush=True))
            if closed:
                print("[页] %s：清掉 %d 个遗留过程页" % (win, len(closed)), flush=True)
    except Exception as e:                              # noqa: BLE001
        print("[页] 遗留页清理跳过（%s）" % str(e)[:100], flush=True)


def _cap_duplicate_pages(window_key: str, dry_run: bool = False) -> None:
    """把窗口里**同一种落脚页**裁到 1 个（`goods/list` / 导出订单 / 销量分析）。

    ★ 为什么必须在**收尾**（`finally`）也做一次（2026-11-19 用户报「执行定时任务
      为什么又不关闭你自己打开的页面」）：
      · 任务自己开的页它在 `finally` 里会关，但**被 Ctrl+C / 超时强杀 / 中途报错**时
        那个 `finally` 跑不到 ⇒ 页留下来；
      · 更根本的是：用户本来也开着同一个地址（`goods/list`）时，
        `before_urls` 会把之后**每一次**新开的同款页都判成"用户原来的页"，一个都不关。
      实测 BHY 窗口 9 个页里 5 个 `goods/list`，就是这么一次一次攒出来的。
    ⇒ 这里按数量上限收，一条不放松：只碰 `DUP_PRONE_HINTS`、`orders.html` 永不在列、
      每店至少留 1 个真实页、用户那页（先开的）也落在保留名额里。
    """
    if not window_key:
        return
    try:
        import cdp_transport as cdp                     # noqa: PLC0415
        import ziniao_store as zs                       # noqa: PLC0415
        for win in _windows_of(window_key):
            port = zs.probe_port_by_window(win)
            if not port:
                continue
            closed = cdp.cap_duplicate_pages(port, max_per_url=1, dry_run=dry_run,
                                             log=lambda m: print(m, flush=True))
            if closed:
                print("[页] %s：%s %d 个重复落脚页"
                      % (win, "将清掉" if dry_run else "收尾清掉", len(closed)), flush=True)
    except Exception as e:                              # noqa: BLE001
        print("[页] 重复页收尾清理跳过（%s）" % str(e)[:100], flush=True)


def _windows_of(window_key: str) -> list:
    """`"BHY+BEL"` → 紫鸟窗口名列表（按 `ziniao_power_map.json` 查）。查不到就空。"""
    out = []
    try:
        import store_pages                              # noqa: PLC0415
        for s in str(window_key or "").split("+"):
            s = s.strip()
            if not s:
                continue
            win = (store_pages.store_entry(s) or {}).get("ziniao_window_name") or ""
            if win:
                out.append(win)
    except Exception:                                   # noqa: BLE001
        return []
    return out


def _ensure_pages(window_key: str) -> None:
    """跑业务前补齐默认页。**best-effort**：任何异常都不许阻断业务。"""
    if not window_key:
        return
    try:
        import store_pages  # noqa: PLC0415
        for r in store_pages.ensure_for_window_key(window_key, log=lambda m: print(m, flush=True)):
            if r.get("skipped"):
                print("[页] %s：跳过补页（%s）" % (r.get("store"), r["skipped"]), flush=True)
            elif r.get("opened"):
                print("[页] %s：补开 %d 个默认页（保留不动）"
                      % (r.get("store"), len(r["opened"])), flush=True)
    except Exception as e:  # noqa: BLE001
        print("[页] 巡检跳过（%s）" % str(e)[:100], flush=True)


def main() -> int:
    _shield_console_signals()
    ap = argparse.ArgumentParser(description="在紫鸟窗口锁内跑一条命令")
    ap.add_argument("--window", required=True,
                    help='紫鸟窗口键，如 "BHY+BEL" / "BEL"；空串 "" = 不锁（显式声明不用窗口）')
    ap.add_argument("--action", default="run", help="动作名（写进锁记事，排查时看是谁占着）")
    ap.add_argument("--wait", type=float, default=0,
                    help="拿不到锁时最多等多少秒再放弃（默认 0＝立刻失败）")
    ap.add_argument("--stale-minutes", type=float, default=window_lock.DEFAULT_STALE_MINUTES,
                    help="多久算陈旧锁可接管（默认 %d）" % window_lock.DEFAULT_STALE_MINUTES)
    ap.add_argument("--no-lock", action="store_true", help="临时关掉锁（排查用，别在定时任务里用）")
    ap.add_argument("--no-ensure-pages", action="store_true",
                    help="不巡检/补默认页面（缺了就不补）")
    ap.add_argument("--no-sweep-pages", action="store_true",
                    help="收尾不清理重复落脚页（排查用；默认会清）")
    ap.add_argument("cmd", nargs=argparse.REMAINDER, help="-- 之后是要跑的命令")
    a = ap.parse_args()

    cmd = [c for c in a.cmd if c != "--"]
    if not cmd:
        print("[ERROR] 没给要跑的命令（用 `-- <cmd>`）", file=sys.stderr)
        return 2

    def _log(msg: str) -> None:
        print(msg, flush=True)

    try:
        with window_lock.window_lock(a.window, a.action, stale_minutes=a.stale_minutes,
                                     enabled=not a.no_lock, wait_seconds=a.wait, log=_log):
            if not a.no_ensure_pages:
                _sweep_leftover_pages(a.window)
                _ensure_pages(a.window)
            try:
                r = subprocess.run(cmd)
                return int(r.returncode or 0)
            finally:
                # ★ 收尾：不管业务是成功、失败还是被 Ctrl+C 打断，都把本次攒下的
                #   重复落脚页收掉（详见 `_cap_duplicate_pages` 的说明）。
                if not a.no_sweep_pages:
                    _cap_duplicate_pages(a.window)
    except window_lock.WindowBusy as e:
        # 明确报出来（这条会被 run_*.cmd 记进日志、被 TaskWatch 抓到）
        print("[WINDOW BUSY] %s" % e, file=sys.stderr, flush=True)
        _log("[WINDOW BUSY] 未取得紫鸟窗口锁 %s，本次不跑（不硬插、不双跑）" % a.window)
        return BUSY_EXIT


if __name__ == "__main__":
    sys.exit(main())
