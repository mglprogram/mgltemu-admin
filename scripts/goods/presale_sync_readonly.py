# -*- coding: utf-8 -*-
"""预售面板只读同步：读三店库存/预售状态 → 重算 → 更新并发布「修改库存-预售」面板。

用户 2026-11-26：
    「你定时去读取三个店铺的库存和预售，不在前端修改库存，但是要同步到我的面板，
      我自己去修改库存和开预售和清零」

⇒ 本脚本**绝对不写 TEMU 后台**：不调用 api_hx_ca3 / api_presale / 任何 --apply。
   它只做四件事：
       ① 找三店 CDP 端口（每次开窗都变，绝不写死）
       ② fetch_live_oneshot 逐店回读真实库存 + enablePreSale + 在途预售 + 补货日
       ③ plan_v4 重算「待开预售 / 待加库存 / 待清零」建议
       ④ build_presale_watch + publish_admin 更新并发布面板

退出码：
    0  三店都读到，面板已重建
    1  面板已重建，但有店没读到（该店显示旧 fetchedAt + staleHours）
    2  三店全没读到（不动面板，避免用空数据覆盖）

用法：
    python scripts/goods/presale_sync_readonly.py --probe          # 只打印端口
    python scripts/goods/presale_sync_readonly.py --all --publish  # 全跑并发布
    python scripts/goods/presale_sync_readonly.py --all            # 全跑不发布（看结果）
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
G = ROOT / "scripts" / "goods"
PY = sys.executable
LOGS = ROOT / "_logs" / "presale-sync"

#: 店 → 紫鸟窗口名（端口每次开窗都变，必须现场探）
WINDOW = {"BHY": "TM-BHY-YJF", "BEL": "TM-BEL-MGL", "KLS": "TM-KinglamanSport"}
#: 店 → 落盘用的规范名（KLS 在 panel 里叫 KinglamanSport）
CANON = {"BHY": "BHY", "BEL": "BEL", "KLS": "KinglamanSport"}


def probe(store: str) -> int:
    """探端口：先用 power 域，再用 goods 域重试版兜底（实例偶发返回 0）。"""
    win = WINDOW[store]
    try:
        sys.path.insert(0, str(ROOT / "scripts" / "power"))
        from lib import ziniao_store as zs  # noqa: PLC0415

        p = zs.probe_port_by_window(win) or 0
        if p:
            return int(p)
    except Exception:  # noqa: BLE001
        pass
    try:
        sys.path.insert(0, str(G))
        from ziniao_port import probe_port  # noqa: PLC0415

        return int(probe_port(win, attempts=3) or 0)
    except Exception:  # noqa: BLE001
        return 0


# ---------------------------------------------------------------- 自愈
def heal_pages(port: int, store: str, log=print) -> int:
    """清掉卡死的标签页，并确保有一个能响应的 goods/list 页。返回可用 page 数。

    背景（2026-11-25 / 2026-12-09 多次实测）：
        紫鸟店铺窗口跑久了，个别标签页的 `Runtime.evaluate` 会永久超时
        （页面进程挂了，但 target 还在 /json/list 里）。此时 fetch 一律拿不到数据，
        表现是「某店 0 行 / CDP TimeoutError」。重启窗口太重（会掉登录态），
        正确做法是**只关那几张卡死的页**，再开一张干净的 goods/list。

    步骤：
        ① 逐个探页面活性（8s）
        ② 关掉没响应的（/json/close/<id>，只动 agentseller 域，不碰订单页）
        ③ 若已无可用 goods/list，新开一张
    """
    import asyncio  # noqa: PLC0415

    import cdp_net  # noqa: PLC0415

    async def _alive(ws: str, t: float = 8.0) -> bool:
        try:
            await asyncio.wait_for(
                cdp_net._one_shot(ws, "Runtime.evaluate",
                                  {"expression": "1+1", "returnByValue": True}), timeout=t)
            return True
        except Exception:  # noqa: BLE001
            return False

    async def _scan():
        pages = [x for x in cdp_net.http_json("http://127.0.0.1:%d/json/list" % port)
                 if x.get("type") == "page"
                 and "agentseller.temu.com" in (x.get("url") or "")]
        alive, dead = [], []
        for p in pages:
            (alive if await _alive(p["webSocketDebuggerUrl"]) else dead).append(p)
        return alive, dead

    async def _run() -> int:
        try:
            alive, dead = await _scan()
        except Exception as e:  # noqa: BLE001
            log("  [自愈] 读不了 /json/list：%s" % type(e).__name__)
            return 0
        for p in dead:
            try:
                cdp_net.http_json("http://127.0.0.1:%d/json/close/%s" % (port, p["id"]))
            except Exception:  # noqa: BLE001
                pass                      # 关闭成功返回空体，JSONDecode 属正常
        if dead:
            log("  [自愈] 关掉 %d 张卡死页：%s"
                % (len(dead), ",".join((p.get("url") or "")[-22:] for p in dead)))
            await asyncio.sleep(3)
        good = [x for x in alive if "goods/list" in (x.get("url") or "")]
        if good:
            log("  [自愈] 剩余可用页 %d（含 goods/list）" % len(alive))
            return len(alive)
        log("  [自愈] 没有可用 goods/list → 新开一张")
        try:
            await cdp_net.new_tab(port, "https://agentseller.temu.com/goods/list",
                                  foreground=False)
            await asyncio.sleep(22)       # 等前端跑起来
        except Exception as e:  # noqa: BLE001
            log("  [自愈] 开页失败：%s" % type(e).__name__)
            return 0
        return len(alive) + 1

    try:
        return asyncio.run(_run())
    except RuntimeError:                  # 已在事件循环里（不应发生，兜底）
        log("  [自愈] 无法运行（已有事件循环）")
        return 0


def run(cmd: list) -> int:
    p = subprocess.run([str(x) for x in cmd], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", cwd=str(ROOT))
    out = ((p.stdout or "") + (p.stderr or "")).strip().splitlines()
    tail = out[-8:]
    for line in tail:
        try:
            print("   " + line[:180])
        except UnicodeEncodeError:
            enc = sys.stdout.encoding or "utf-8"
            print("   " + line[:180].encode(enc, "replace").decode(enc, "replace"))
    return p.returncode


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", action="store_true", help="只打印三店端口（JSON 行）")
    ap.add_argument("--all", action="store_true", help="三店全跑")
    ap.add_argument("--store", default="", help="只跑某个店（BHY/BEL/KLS）")
    ap.add_argument("--publish", action="store_true", help="重建后发布面板")
    ap.add_argument("--skip-fetch", action="store_true", help="跳过抓取，只用现有数据重建")
    ap.add_argument("--no-heal", action="store_true",
                    help="抓取失败时不做自愈（默认会清卡死页并重试一次）")
    ap.add_argument("--no-reauth", action="store_true",
                    help="抓取失败时不做自动重新授权（默认会跑 run_temu_auth --domain both）")
    a = ap.parse_args()

    stores = list(WINDOW) if a.all else ([a.store] if a.store else list(WINDOW))

    ports = {st: probe(st) for st in stores}
    if a.probe:
        for st in stores:
            print(json.dumps({"store": st, "port": ports[st]}, ensure_ascii=False))
        return 0

    LOGS.mkdir(parents=True, exist_ok=True)
    print("== 只读同步 %s ==" % time.strftime("%Y-%m-%d %H:%M:%S"), flush=True)
    print("端口：%s" % json.dumps(ports, ensure_ascii=False), flush=True)

    ok, skip = 0, []
    if not a.skip_fetch:
        for st in stores:
            port = ports.get(st)
            if not port:
                print("[SKIP] %s 没探到端口（窗口没开？）" % st, flush=True)
                skip.append(st)
                continue
            print("\n$ 回读 %s（端口 %s）" % (st, port), flush=True)
            rc = run([PY, str(G / "fetch_live_oneshot.py"), str(port), CANON[st]])
            # ★ 2026-12-09 用户：「加自愈」—— 抓失败先自愈一次再重试。
            #   实测症状是 CDP Runtime.evaluate 永久超时（页面进程挂了但 target 还在），
            #   重开窗口会掉登录态，所以只清卡死页 + 重开 goods/list。
            if rc != 0 and not a.no_heal:
                print("  [自愈] %s 抓取失败 rc=%d → 清理卡死页并重试一次" % (st, rc), flush=True)
                n = heal_pages(port, st, log=lambda m: print(m, flush=True))
                if n:
                    print("  [自愈] 重试回读 %s" % st, flush=True)
                    rc = run([PY, str(G / "fetch_live_oneshot.py"), str(port), CANON[st]])
            # ★ 2026-12-09 用户：「跑」—— 加自动重新授权。
            #   自愈只能救「页面卡死」；登录态过期（Invalid Login State，cookie 约一天过期）
            #   必须重新走授权。run_temu_auth 无人值守可跑：0=成功，42=失败。
            if rc != 0 and not a.no_reauth:
                print("  [重授权] %s 仍失败 rc=%d → 跑 run_temu_auth --domain both" % (st, rc),
                      flush=True)
                rc2 = run([PY, str(ROOT / "scripts" / "power" / "run_temu_auth.py"),
                           "--store", CANON[st], "--port", str(port), "--domain", "both"])
                if rc2 == 0:
                    print("  [重授权] 成功 → 再抓一次 %s" % st, flush=True)
                    rc = run([PY, str(G / "fetch_live_oneshot.py"), str(port), CANON[st]])
                else:
                    print("  [重授权] 失败 rc=%d（需人工处理）" % rc2, flush=True)
            if rc == 0:
                ok += 1
            else:
                skip.append(st)
                print("[WARN] %s 回读失败 rc=%d（面板该店会是旧数据）" % (st, rc), flush=True)

    if not a.skip_fetch and ok == 0:
        print("\n!! 三店全没读到 → 不动面板，避免用空数据覆盖", flush=True)
        return 2

    print("\n$ 重算计划", flush=True)
    run([PY, str(G / "plan_v4.py"), "--json", str(ROOT / "data" / "presale-v4-plan.json")])
    print("\n$ 重建面板数据", flush=True)
    run([PY, str(G / "build_presale_watch.py")])

    # 回读面板里的新鲜度，给日志一个明确结论
    try:
        d = json.loads((ROOT / "temu-admin" / "public" / "data" / "presale-watch.json")
                       .read_text(encoding="utf-8"))
        lv = d.get("live") or {}
        print("\n新鲜度 staleHours=%s staleWarn=%s"
              % (json.dumps(lv.get("staleHours"), ensure_ascii=False), lv.get("staleWarn")))
    except Exception:  # noqa: BLE001
        pass

    if a.publish:
        print("\n$ 发布面板", flush=True)
        rc = run([PY, str(ROOT / "scripts" / "bel_goods" / "publish_admin.py"),
                  "--build", "--production", "--skip-data"])
        if rc == 6:
            print("   （发布锁被占：另一轮正在发同一份数据，本次并入，非故障）")
        elif rc != 0:
            print("   [WARN] 发布失败 rc=%d（面板数据已更新，只是没上线）" % rc)

    if skip:
        print("\n完成：%d/%d 店读到；未读到：%s（面板已标 staleHours）"
              % (ok, len(stores), ",".join(skip)), flush=True)
        return 1
    print("\n完成：%d 店全部读到，面板已更新%s"
          % (ok, "并发布" if a.publish else "（未发布）"), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
