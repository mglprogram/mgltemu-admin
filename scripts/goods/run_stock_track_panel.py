"""库存跟踪面板 · 一条龙（skill: temu-stock-track-panel）。

按顺序做四件事，每步失败不阻塞后续，末尾统一汇总：
    ① 帕沃尔 14450 库存        → pw-stock.json
    ② 领星 LM739 + 3/7/14 日均 → linxing-stock.json
    ③ 九部看板 + 十部（领星口径）→ stock-track.json
    ④ 发布到 Cloudflare Pages

用法
----
    python scripts\\goods\\run_stock_track_panel.py                # 全量刷新 + 发布
    python scripts\\goods\\run_stock_track_panel.py --no-publish   # 只抓数据
    python scripts\\goods\\run_stock_track_panel.py --skip-pw      # 跳过帕沃尔
    python scripts\\goods\\run_stock_track_panel.py --skip-linxing # 跳过领星
    python scripts\\goods\\run_stock_track_panel.py --ledger-daily # 强制按最新台账重算日均
    python scripts\\goods\\run_stock_track_panel.py --status       # 只看三份 JSON 的新鲜度

退出码：0 全部成功；1 有步骤失败；2 发布前检查不通过（内存不足/发布锁被占）
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "temu-admin" / "public" / "data"
PY = sys.executable

#: 三份产出的路径与展示名
FEEDS = (
    ("pw-stock.json", "帕沃尔 14450"),
    ("linxing-stock.json", "领星 LM739"),
    ("stock-track.json", "九部 + 十部"),
)


def log(msg: str) -> None:
    print("[panel] %s" % msg, flush=True)


def run(cmd: list[str], tag: str) -> tuple[int, float]:
    """跑一步，回显尾部输出，返回 (退出码, 耗时秒)。"""
    t0 = time.time()
    log("→ %s" % tag)
    p = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    dt = time.time() - t0
    tail = [ln for ln in (p.stdout or "").strip().splitlines() if ln.strip()][-6:]
    for ln in tail:
        print("   " + ln, flush=True)
    if p.returncode != 0:
        err = [ln for ln in (p.stderr or "").strip().splitlines() if ln.strip()][-4:]
        for ln in err:
            print("   ! " + ln, flush=True)
    log("  %s：rc=%d，%.1fs" % (tag, p.returncode, dt))
    return p.returncode, dt


def freshness() -> list[tuple[str, str, str, str]]:
    """读三份 JSON 的生成时间与关键计数。"""
    out = []
    for name, label in FEEDS:
        p = DATA / name
        if not p.exists():
            out.append((label, name, "缺失", ""))
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            out.append((label, name, "读不了: %s" % str(e)[:40], ""))
            continue
        gen = str(d.get("generatedAt") or "-")
        if name == "pw-stock.json":
            detail = "%d 行" % len(d.get("items") or [])
        elif name == "linxing-stock.json":
            detail = "%d 行，日均台账 %s" % (d.get("total") or 0, d.get("dailyFile") or "-")
        else:
            detail = " / ".join("%s %d 行" % (k, v.get("totals", {}).get("skus", 0))
                                for k, v in (d.get("sources") or {}).items())
        out.append((label, name, gen, detail))
    return out


def show_status() -> int:
    print("库存面板数据新鲜度：")
    for label, name, gen, detail in freshness():
        print("  %-14s %-22s %-20s %s" % (label, name, gen, detail))
    lock = subprocess.run([PY, str(ROOT / "scripts" / "panel_refresh.py"), "--status"],
                          cwd=str(ROOT), capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    try:
        st = json.loads(lock.stdout or "{}")
        alive = bool(st.get("lock_alive"))
        print("  发布锁：%s" % ("被占用 %s" % (st.get("lock") or {}) if alive else "空闲"))
    except Exception:  # noqa: BLE001
        pass
    return 0


def check_before_publish() -> str:
    """发布前的两道体检：发布锁、可用内存。返回空串表示可以发。"""
    try:
        p = subprocess.run([PY, str(ROOT / "scripts" / "panel_refresh.py"), "--status"],
                           cwd=str(ROOT), capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        st = json.loads(p.stdout or "{}")
        if st.get("lock_alive"):
            return "发布锁被占用（%s）—— 等它跑完再发" % (st.get("lock") or {})
    except Exception:  # noqa: BLE001
        pass
    try:
        import ctypes  # noqa: PLC0415

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

        m = MEMORYSTATUSEX()
        m.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        free_mb = m.ullAvailPhys / (1024 * 1024)
        if free_mb < 1200:
            return ("可用内存只有 %.0f MB —— pnpm build 会在 1.2GB 以下崩（memory allocation failed）。"
                    "先关几个程序再发" % free_mb)
    except Exception:  # noqa: BLE001
        pass
    return ""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="库存跟踪面板：抓数 + 发布")
    ap.add_argument("--skip-pw", action="store_true", help="不重抓帕沃尔")
    ap.add_argument("--skip-linxing", action="store_true", help="不重抓领星")
    ap.add_argument("--ledger-daily", action="store_true",
                    help="强制按最新台账重算 3/7/14 天日均（平时换文件会自动重算）")
    ap.add_argument("--no-publish", action="store_true", help="只抓数据，不部署")
    ap.add_argument("--skip-track", action="store_true",
                    help="不抓九部/十部（stock-track.json 保持原样）。"
                         "SHEIN 库存 pipeline 用它：只要帕沃尔+领星最新、面板发布一次，"
                         "九部/十部有 TEMU-Stock-Track-Daily 自己的节奏，别重复抓")
    ap.add_argument("--status", action="store_true", help="只看三份 JSON 的新鲜度")
    args = ap.parse_args(argv)

    if args.status:
        return show_status()

    log("%s 开始（%s）" % (datetime.now().strftime("%Y-%m-%d %H:%M"),
                          "只抓数据" if args.no_publish else "抓数 + 发布"))
    fails: list[str] = []

    if not args.skip_pw:
        rc, _ = run([PY, "-X", "utf8", str(ROOT / "scripts" / "goods" / "fetch_pw_stock.py")],
                    "帕沃尔 14450 库存")
        if rc != 0:
            fails.append("pw-stock(rc=%d)" % rc)
    else:
        log("→ 跳过帕沃尔抓取")

    if not args.skip_linxing:
        cmd = [PY, "-X", "utf8", str(ROOT / "scripts" / "goods" / "fetch_linxing_stock.py")]
        if args.ledger_daily:
            cmd.append("--refresh-daily")
        rc, _ = run(cmd, "领星 LM739 + 日均")
        if rc != 0:
            fails.append("linxing-stock(rc=%d)" % rc)
    else:
        log("→ 跳过领星抓取")

    # 十部/九部必须重跑：它要读最新的 pw-stock / linxing-stock
    # （--skip-track 时保持原样：那两个板块有自己的定时任务 TEMU-Stock-Track-Daily）
    if args.skip_track:
        log("→ 跳过九部/十部抓取（stock-track.json 保持原样）")
    else:
        rc, _ = run([PY, "-X", "utf8", str(ROOT / "scripts" / "goods" / "fetch_stock_track.py"),
                     "--source", "all"], "九部 + 十部")
        if rc != 0:
            fails.append("stock-track(rc=%d)" % rc)

    if args.no_publish:
        log("--no-publish：不发布")
        show_status()
        return 1 if fails else 0

    why = check_before_publish()
    if why:
        log("!! 暂不发布：%s" % why)
        show_status()
        return 2

    rc, _ = run([PY, "-X", "utf8", str(ROOT / "scripts" / "bel_goods" / "publish_admin.py"),
                 "--build", "--skip-data", "--production"], "发布到 Cloudflare Pages")
    if rc != 0:
        fails.append("publish(rc=%d)" % rc)

    show_status()
    if fails:
        log("!! 有步骤失败：%s" % "、".join(fails))
        return 1
    log("全部完成")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
