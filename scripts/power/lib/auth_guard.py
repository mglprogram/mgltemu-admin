# -*- coding: utf-8 -*-
r"""TEMU 域**统一的登录态兜底**（2026-10-10 用户口径）。

背景
----
「窗口重开必掉登录态」——紫鸟店窗口一旦被关掉/重开，TEMU 商家中心（`agentseller-us.temu.com`）
的登录态就是空的，页面停在 `auth/authentication`。此时**单步动作**
（`overdue` / `confirm` / `tracking` / `record` / `widen` …）不会自己补授权，
只会报「订单列表页未就绪：页面停在授权页」，于是**无人值守每天失败**。

实测（2026-10-10）：BHY 窗口关着 → `overdue` 自动开窗成功，但落授权页 → 报错；
手动跑一次 `run_temu_auth.py` 就恢复。**当天 11:00 定时任务失败就是这个原因。**

用户口径
--------
「我认为可以给所有跟 temu 有关的脚本都可以兜底一次 auth。」

做法
----
在**业务动作跑之前**、**端口探测之后**，调一次唯一实现 `run_temu_auth.py --store <店>`：
  · 已登录 → 秒过（输出 `OK: 已登录，无需授权`），**不产生任何多余操作**（幂等）；
  · 未登录 → 自动点「商家中心」→ 勾条款 → 点「授权登录」→ 落到订单页；
  · 仍然失败 → **不阻断**业务（让业务自己报它真实遇到的错），但**如实打日志**。

为什么「不阻断」
    授权失败的原因可能多种（端口/窗口/网络）；业务动作往往能给出更准确的诊断
    （例如「页面停在授权页」比「授权失败」更有信息量）。兜底只负责**尽力恢复**，
    判断仍然交给业务那一步 —— 这符合本域「不猜、不替业务下结论」的一贯口径。

用法（在入口脚本里）
    from lib import auth_guard
    port = auth_guard.ensure_auth(args.store, port=port, log=log, enabled=not args.no_auth_guard)
"""

import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
POWER = os.path.dirname(HERE)                       # scripts/power
AUTH_ENTRY = os.path.join(POWER, "run_temu_auth.py")

#: 这些动作**本身就是授权**或**不需要店窗口** ⇒ 不跑兜底（避免自我递归 / 无意义开销）。
SKIP_ACTIONS = ("auth", "plan")


def should_guard(action: str, store: str = "", port: int = 0) -> bool:
    """要不要跑兜底（纯函数，可单测）。"""
    if not store:                 # 没有店 = 没有店窗口要授权
        return False
    if not port:                  # 端口都没有，授权也无从谈起（交给业务报错）
        return False
    if str(action or "") in SKIP_ACTIONS:
        return False
    return True


def _run_with_hard_timeout(cmd: list, timeout: float, cwd: str = "") -> tuple:
    """跑子进程并**保证 timeout 真的生效**，返回 `(out, rc)`。

    ★ 2026-12-13 治本（用户：「去找最本质的问题并修复」）：
      原来用 `subprocess.run(..., capture_output=True, timeout=300)`。
      2026-12-13 08:50 那轮实测：BHY 触发授权后进程**卡在
      `subprocess.py:1606 _wait → WaitForSingleObject` 直到被 Ctrl+C 打断**，
      300s 的 timeout 形同虚设，整轮拖到 Windows 30 分钟上限被强杀（267014）。

      根因是 Windows 的经典陷阱：`capture_output=True` 用的是**管道**，
      而 `run_temu_auth.py` 会驱动紫鸟/CDP，**孙进程继承了管道写端**；
      `communicate()` 要等管道 EOF，`timeout` 到期后 `run` 只 kill 直接子进程，
      孙进程仍握着写端 ⇒ 父进程永远等不到 EOF，无限挂起。

      修法（两处一起）：
        ① **不用管道**：stdout/stderr 重定向到临时文件，没有句柄可被继承；
        ② 用 `Popen` + 轮询 `poll()`，超时就 `taskkill /T /F` 杀**整棵树**。
      这样 timeout 是硬上限，最坏就是 timeout 秒后返回，不会拖垮整轮任务。
    """
    import tempfile  # noqa: PLC0415

    kw = {}
    if os.name == "nt":
        # 不给子进程新窗口，也不让它继承我们的控制台
        kw["creationflags"] = 0x08000000 | 0x00000200   # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP

    fout = tempfile.TemporaryFile()
    ferr = tempfile.TemporaryFile()
    try:
        p = subprocess.Popen(cmd, cwd=(cwd or None), stdout=fout, stderr=ferr,
                             stdin=subprocess.DEVNULL, **kw)
        deadline = time.time() + float(timeout)
        while True:
            rc = p.poll()
            if rc is not None:
                break
            if time.time() >= deadline:
                _kill_tree(p)
                raise subprocess.TimeoutExpired(cmd, timeout)
            time.sleep(0.2)
        fout.seek(0)
        ferr.seek(0)
        out = (fout.read().decode("utf-8", "replace")
               + ferr.read().decode("utf-8", "replace"))
        return out, rc
    finally:
        try:
            fout.close()
            ferr.close()
        except Exception:  # noqa: BLE001
            pass


def _kill_tree(p) -> None:
    """连**孙进程**一起杀（Windows 用 taskkill /T）。杀不掉也不抛。"""
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)],
                           capture_output=True, timeout=20)
        else:
            p.kill()
    except Exception:  # noqa: BLE001
        pass
    try:
        p.wait(timeout=10)
    except Exception:  # noqa: BLE001
        pass


def ensure_auth(store: str, port: int = 0, log=print, timeout: float = 300.0,
                entry: str = "", extra_args: list | None = None) -> dict:
    """跑一次授权兜底。**永不抛异常**、**永不阻断**调用方。

    `entry` / `extra_args`：授权入口与其附加参数。**默认＝美国站**（`run_temu_auth.py --store X`）。
        ⚠ **授权分域**（skill 口径）：
          · 美国站 `agentseller-us.temu.com`（买面单/导出/逾期确认）→ `run_temu_auth.py`
          · 合作仓 `agentseller.temu.com`（异常出库单）→ `run_temu_abnormal.py --action auth`
        两者是**两套授权**，别拿 A 的入口去修 B 的未授权（2026-09-24 实测：`run_temu_auth.py`
        只会回「已在商家中心页无需授权」而合作仓问题依旧）。
        故调用方按**自己的域**传 entry + extra_args。

    返回 `{ran, ok, skipped, reason, out}`；`ran=False` 表示按判据跳过。
    """
    if not should_guard("__call__", store, port):
        return {"ran": False, "ok": False, "skipped": True,
                "reason": "无店或无端口，跳过授权兜底", "out": ""}

    auth_entry = entry or AUTH_ENTRY
    if not os.path.isfile(auth_entry):
        log("[授权兜底] ⚠ 找不到 %s → 跳过" % auth_entry)
        return {"ran": False, "ok": False, "skipped": True,
                "reason": "auth 入口不存在", "out": ""}

    cmd = [sys.executable, "-u", auth_entry, "--store", str(store)]
    if extra_args:
        cmd += [str(x) for x in extra_args]
    log("[授权兜底] 先跑一次授权（幂等；已登录会秒过）：%s" % " ".join(cmd[1:]))
    try:
        out, rc = _run_with_hard_timeout(cmd, timeout=timeout, cwd=POWER)
    except subprocess.TimeoutExpired:
        log("[授权兜底] ⚠ 超时（%ss）→ 不阻断，交业务自行报错" % int(timeout))
        return {"ran": True, "ok": False, "skipped": False, "reason": "超时", "out": ""}
    except Exception as ex:                                     # noqa: BLE001
        log("[授权兜底] ⚠ 调用失败（%s）→ 不阻断" % str(ex)[:100])
        return {"ran": True, "ok": False, "skipped": False, "reason": str(ex)[:100], "out": ""}

    tail = [l for l in out.splitlines() if l.strip()][-3:]
    if rc == 0:
        log("[授权兜底] ✅ 通过（rc=0）")
        return {"ran": True, "ok": True, "skipped": False, "reason": "", "out": out}
    log("[授权兜底] ⚠ 未通过（rc=%s）→ **不阻断**，交业务报它遇到的真实错误" % rc)
    for l in tail:
        log("            | " + l[:150])
    return {"ran": True, "ok": False, "skipped": False, "reason": "rc=%s" % rc, "out": out}


# ---------------------------------------------------------------- 一行接入（2026-11-02 加）
#: 店后缀 → 紫鸟窗口名。集中在这里，业务脚本不必各自抄一遍。
STORE_WINDOWS = {
    "BEL": "TM-BEL-MGL",
    "BHY": "TM-BHY-YJF",
    # 2026-11-19 加：KLS（KinglamanSport）—— 用户要求三个 TEMU 店统一纳入授权兜底
    "KLS": "TM-KinglamanSport",
    "KINGLAMANSPORT": "TM-KinglamanSport",
}

#: 业务侧常用简称 → `run_temu_auth.py --store` 认的店后缀（ziniao_power_map.json 的键）
AUTH_SUFFIX = {
    "KLS": "KinglamanSport",
}


def guard_store(store: str, log=print, timeout: float = 300.0,
                domain: str = "us", enabled: bool = True,
                window: str = "") -> dict:
    """**一行接入的登录态兜底**：给会碰紫鸟窗口的业务脚本用。

    为什么加这个（2026-11-02 全量审计）
    ----------------------------------
    登录态问题反复出现，根因不是"授权代码不好"，而是**绝大多数业务脚本根本
    没接授权兜底**：

        会碰紫鸟窗口的脚本         有兜底的
        ------------------------  ----------
        watch_focus.py      (限流监控)     ✗   ← 历史上失败最多的一个
        refresh_today_sales.py (今日销量)  ✗
        run_goods_export.py (在售款导出)   ✗
        run_temu_sales.py   (销量导出)     ✗
        run_temu_buylabel.py               ✓
        run_temu_abnormal.py               ✓

    Python 侧只有 2/6 接了。于是窗口一重开（登录态必掉），那 4 个脚本
    照旧失败 —— 每次都只能靠人工补授权。

    用法（业务脚本里，端口探到之后、真正干活之前）：

        from lib import auth_guard
        port = 50787
        auth_guard.guard_store("BEL", port=port, log=print)

    与 `ensure_auth()` 的分工：本函数自己**探端口 + 填 window + 按 domain 选入口**，
    调用方只需要报一个店名。已登录时秒过（幂等），失败**不阻断**。
    """
    # 延迟导入 + 绝对导入：既避免循环依赖，也支持「lib 目录直接在 sys.path 上」
    # 的调用方式（watch_focus.py / run_goods_export.py 都是那样，用不了相对导入）。
    try:
        import auth_temu_driver      # noqa: PLC0415
    except ImportError:
        from . import auth_temu_driver  # noqa: PLC0415
    res = {"ran": False, "ok": False, "skipped": True, "reason": "", "out": ""}
    if not enabled:
        res["reason"] = "--no-auth-guard"
        return res
    if not store:
        res["reason"] = "无店名"
        return res

    win = window or STORE_WINDOWS.get(str(store).upper(), "")
    port = 0
    if win:
        try:
            import ziniao_store as zs            # noqa: PLC0415
            port = zs.probe_port_by_window(win) or 0
        except Exception as e:                    # noqa: BLE001
            log("[授权兜底] 探端口失败（%s）→ 跳过" % str(e)[:80])
    if not port:
        # 端口都没有时授权也无从谈起；交给业务自己报它遇到的真实错误。
        res["reason"] = "无端口"
        return res

    # ★ 2026-11-03：探针之前先救活卡死页。
    #   卡死页上 `probe_login_state` 建新页会直接 `HTTP 500`
    #   （`server rejected WebSocket connection`），于是判成 UNKNOWN →
    #   "保守按已登录处理" → 业务下去就撞墙。这就是「明明没登录却报无需授权」的另一半。
    try:
        port = heal_own_hung_pages(port, log=log, window=win)
    except Exception as e:                        # noqa: BLE001
        log("[授权兜底] 卡死页自愈跳过（%s）" % str(e)[:80])

    # ★ 2026-11-05：先记一条**登录态指纹**（cookie 名集合 + 会话票过期时刻）。
    #   用户报「执行 BEL 任务时所有页面登录态全部消失，要重新登录」，而这个会话票
    #   实测只有 24 小时寿命 —— 光看"探针 ok/lost"分不清"被谁弄掉的"和"自然到期"。
    #   把过期时间和 mallid 写进每次任务的日志，事后就有时间证据。
    try:
        import login_state as _ls                # noqa: PLC0415
        _fp = _ls.fingerprint(port, domain=domain)
        if _fp.get("ok"):
            log("[登录态] %s(%s) 指纹：%s" % (store, domain, _ls.describe(_fp)))
            _soon = _ls.expiring(_fp)
            if _soon:
                log("[登录态] ⚠ %s" % _soon)
                log("[登录态] ⚠ 这条就是「莫名其妙所有页面都要重新登录」的主因之一："
                    "会话票 24 小时硬到期，不是被谁关掉了")
    except Exception as e:                        # noqa: BLE001 - 留证失败不阻断
        log("[登录态] 指纹采集跳过（%s）" % str(e)[:70])

    # ⚠ 先做**真请求探针**，别只看窗口里有没有订单页（那是残影）。
    #   已登录就直接返回，不触发任何 UI 操作（避免不必要的风控暴露）。
    try:
        state, landed = auth_temu_driver.probe_login_state(port, domain=domain, log=log, shop=store)
    except Exception as e:                        # noqa: BLE001
        state, landed = auth_temu_driver.LOGIN_UNKNOWN, ""
        log("[授权兜底] 探针异常（%s）→ 保守按已登录处理" % str(e)[:80])

    if state == auth_temu_driver.LOGIN_OK:
        log("[授权兜底] ✅ %s 登录态有效，无需授权（%s）" % (store, landed[:90]))
        return {"ran": True, "ok": True, "skipped": True, "reason": "already", "out": landed}
    if state == auth_temu_driver.LOGIN_UNKNOWN:
        log("[授权兜底] %s 探针未定论 → 保守按已登录处理，不乱触发授权" % store)
        return {"ran": False, "ok": False, "skipped": True, "reason": "unknown", "out": landed}

    # LOGIN_LOST：真的要补授权
    log("[授权兜底] %s 登录态已失效（%s）→ 触发授权" % (store, landed[:90]))
    extra = ["--domain", domain] if domain and domain != "us" else []
    # 简称（KLS）要换成 run_temu_auth.py 认的店后缀（KinglamanSport）
    auth_store = AUTH_SUFFIX.get(str(store).upper(), str(store))
    return ensure_auth(auth_store, port=port, log=log, timeout=timeout, extra_args=extra)


# ---------------------------------------------------------------- 内存体检（2026-11-03 加）
def avail_phys_mb() -> int:
    """当前**可用物理内存**（MB）。读不到返回 -1（调用方按"不知道"处理）。"""
    try:
        import ctypes
        import ctypes.wintypes as wt        # noqa: PLC0415

        class _MS(ctypes.Structure):
            _fields_ = [("dwLength", wt.DWORD), ("dwMemoryLoad", wt.DWORD),
                        ("ullTotalPhys", ctypes.c_ulonglong),
                        ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong),
                        ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong),
                        ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

        st = _MS()
        st.dwLength = ctypes.sizeof(_MS)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
        return int(st.ullAvailPhys // (1024 * 1024))
    except Exception:                          # noqa: BLE001
        return -1


#: 低于这个可用物理内存就认为「内存紧张」⇒ **不许导航修复**。
#: 实测（2026-11-03）：16GB 机器可用只剩 133MB 时，导航修复会把其它页挤进换页区，
#: 卡死页数从 1 涨到 3（10:36 → 10:42，中间唯一动作就是 heal）。
MEM_TIGHT_MB = 800

#: 我们自己**开的临时页**留在窗口里会一直占渲染内存。这个开关控制"内存紧张时顺便
#: 清一遍自有残留页"（只清 `registered_targets`，用户的页永不碰）。
FREE_SCRATCH_ON_TIGHT = True


def _send_memory_pressure(port: int, level: str = "critical") -> bool:
    """给浏览器级 CDP 发原生 `Memory.simulatePressureNotification`（不关页、不丢登录态）。

    通知 Chromium 内核释放全部 renderer / GPU / Blink / 图片解码缓存与触发 V8 GC。
    """
    if not port:
        return False
    try:
        import json as _json  # noqa: PLC0415
        import urllib.request as _ur  # noqa: PLC0415
        import cdp_transport as cdp  # noqa: PLC0415
        raw = _ur.urlopen("http://127.0.0.1:%d/json/version" % int(port), timeout=2).read()
        bws = (_json.loads(raw) or {}).get("webSocketDebuggerUrl")
        if not bws:
            return False
        cdp.Cdp(bws).send("Memory.simulatePressureNotification", {"level": level}, timeout=3)
        return True
    except Exception:  # noqa: BLE001
        return False


def _close_redundant_blanks(port: int, log=print) -> int:
    """关掉窗口里多余的 `about:blank` 空白页（前提：至少还留 1 个非空白真实页，绝不关光）。"""
    if not port:
        return 0
    closed = 0
    try:
        import cdp_transport as cdp  # noqa: PLC0415
        pages = [t for t in cdp.list_pages(int(port)) if t.get("type", "page") == "page"]
        blanks = [t for t in pages if str(t.get("url") or "").strip() in ("", "about:blank")]
        solids = [t for t in pages if str(t.get("url") or "").startswith("http")]
        if not blanks or not solids:
            return 0
        for b in blanks:
            tid = str(b.get("id") or b.get("targetId") or "")
            if tid and cdp.close_target(int(port), tid):
                closed += 1
    except Exception:  # noqa: BLE001
        pass
    if closed:
        try:
            log("[内存回收] 端口 %s 清掉 %d 个多余空白页" % (port, closed))
        except Exception:  # noqa: BLE001
            pass
    return closed


def reclaim_browser_memory(port: int = 0, log=print, sweep_all_windows: bool = True,
                           sweep_chrome: bool = True) -> dict:
    """内存紧张时自动清理浏览器内存泄漏与无端占用（绝不关用户业务标签页、绝不杀用户主 Chrome）。

    四件事（全部 best-effort，永不抛异常）：
      ① 清理孤儿无头 Chrome（只杀 `--headless` + `.chrome-headless-profile*` 超时/无响应进程）；
      ② 全紫鸟窗口清掉我们自己登记过的残留临时页（`sweep_leaked_scratch`）；
      ③ 清掉窗口里多余的 `about:blank` 空白页（仅当窗口里已有真 http 页时才关）；
      ④ 向全部已开紫鸟浏览器发 Chromium 原生 `Memory.simulatePressureNotification(critical)`。
    """
    before = avail_phys_mb()
    orphans = scratch = blanks = pressured = 0
    if sweep_chrome:
        try:
            import pw_browser as _PB  # noqa: PLC0415
            killed = _PB.sweep_orphans(max_idle_minutes=20, log=log) or []
            orphans = len(killed)
        except Exception:  # noqa: BLE001
            pass

    ports = []
    if port:
        ports.append(int(port))
    if sweep_all_windows:
        try:
            import ziniao_store as _zs  # noqa: PLC0415
            for win in sorted(set(STORE_WINDOWS.values())):
                try:
                    p = int(_zs.probe_port_by_window(win) or 0)
                    if p and p not in ports:
                        ports.append(p)
                except Exception:  # noqa: BLE001
                    pass
        except Exception:  # noqa: BLE001
            pass

    for p in ports:
        try:
            import cdp_transport as cdp  # noqa: PLC0415
            scratch += len(cdp.sweep_leaked_scratch(p, log=log) or [])
        except Exception:  # noqa: BLE001
            pass
        blanks += _close_redundant_blanks(p, log=log)
        if _send_memory_pressure(p, "critical"):
            pressured += 1

    after = avail_phys_mb()
    delta = (after - before) if (before >= 0 and after >= 0) else 0
    try:
        log("[内存回收] 清理完成：孤儿无头=%d / 自有残留=%d / 多余空页=%d / 压测释放=%d 窗｜可用 %s→%s MB（%+d）"
            % (orphans, scratch, blanks, pressured, before, after, delta))
    except Exception:  # noqa: BLE001
        pass
    return {"before_mb": before, "after_mb": after, "reclaimed_mb": delta,
            "orphans_killed": orphans, "scratch_closed": scratch,
            "blank_closed": blanks, "pressured_ports": pressured}


def free_own_scratch_pages(port: int, log=print, window: str = "") -> int:
    """内存紧张时，把**我们自己登记过**的残留临时页清掉，释放渲染内存。

    为什么（2026-11-03）：每个 target 都要一个 renderer，实测单 renderer
    75~200 MB 常驻 + 数百 MB 提交。而 `sweep_leaked_scratch` 只在**下一次建页前**
    才清理 —— 也就是说一个被强杀的任务留下的临时页会一直占着内存，直到有人再开页。

    在「内存已经告急」这个时刻，把它提前做掉是最划算的一步：既不碰用户的页，
    又能立竿见影地还回几百 MB。

    返回清掉的页数。**永不抛异常**（它可能跑在业务主链路上）。
    """
    if not FREE_SCRATCH_ON_TIGHT or not port:
        return 0
    n = 0
    try:
        import cdp_transport as cdp            # noqa: PLC0415
        closed = cdp.sweep_leaked_scratch(port, log=log) or []
        n = len(closed)
    except Exception as e:                     # noqa: BLE001
        try:
            log("[内存回收] 清理自有残留页失败（不阻断）：%s" % str(e)[:80])
        except Exception:                      # noqa: BLE001
            pass
        return 0
    _send_memory_pressure(int(port), "critical")
    if n:
        try:
            log("[内存回收] 清掉 %d 个自有残留页（释放渲染内存）" % n)
        except Exception:                      # noqa: BLE001
            pass
    return n


# ---------------------------------------------------------------- 开局自愈（2026-11-02 加）
def heal_own_hung_pages(port: int, log=print, window: str = "",
                        repair_foreign: bool = True) -> int:
    """修掉窗口里的卡死页，必要时重探端口。返回可用的 port。

    为什么和登录态兜底放在一起（2026-11-02 实测）
    --------------------------------------------
    无人值守任务反复失败的另一大类原因是 **渲染进程挂死**：

        [TEMU] 「已售罄」→ 5 行（chip 计数 5）
        [warn] 端口 50070 读取失败：server rejected WebSocket connection: HTTP 500

    `HTTP 500` 不是登录态问题，也不是网络问题 —— 是那个 **target 的渲染进程
    已经死了**，CDP 连不上。`build_presale_data` / `temu_presale` 完全没有自愈，
    于是每次都退化成读缓存（数据看着正常、其实是旧的）。

    ★ 2026-11-03 关键修正（**「一直获取不到登录态」的真因**）
    --------------------------------------------------------
    原来本函数**只处理登记表里的页**（`registered_targets`），理由是"用户自己的页永不
    关闭"（2026-10-29 事故）。但卡死的恰恰是**用户的默认页**（商品列表 / 销量分析），
    它们从不登记 ⇒ **永远修不到**。实测 BEL 窗口 6 个页里稳定有 2 个卡死，
    而卡死页上**每读一次 `.url` 就要卡满 60 秒**：

        find_auth_page(b)                 → 360 秒
        遍历 b.contexts→pages→.url        → 180 秒

    ⇒ 授权流程（`run_temu_auth.py`，兜底预算 300 秒）连第一步都走不完就被打断，
      于是「执行去订单列表 一直获取不到登录态」。

    ★★ 2026-11-03 再修（**导航修复在内存紧张时是加害**，本轮实测）
    -------------------------------------------------------------
    实测时序（同一台机器，中间唯一的动作就是本函数）：

        10:36  BEL 1 页卡死（goods/list），mall + goods-data 都还 alive
        10:39  heal「导航修复」goods-data + goods-list，当场报告已修复
        10:42  BEL **3 页**卡死（mall + goods-data + goods-list）

    病因不是"页面自己有 bug"，而是**物理内存耗尽**：

        物理内存 16,069 MB，可用 **133 MB（99% 占用）**
        提交量 44,122 / 48,381 MB
        ziniaobrowser 提交 8,054 MB、chrome 4,683 MB、WorkBuddy 2,836 MB

    反直觉的一处恰恰是证据：卡死页所在窗口的内存**更低**（BEL 375MB / 2 页卡死
    vs BHY 999MB / 0 页卡死）。因为内存紧张时页面被换页出去，常驻内存自然变小，
    但唤醒要重新换入 ⇒ 响应超时 ⇒ 看起来就是"卡死"。

    ⇒ **导航修复 = 重新加载页面 = 新分配内存**，在内存紧张时会把别的页挤进换页区，
      于是"修好 2 个、弄死 3 个"。

    现在的分流（**2026-11-12 用户口径改过，见下**）：

    | 对象 | 处理 |
    |---|---|
    | 我们自己登记的页 | 关掉（可再生，顺便释放内存） |
    | 别人的页（用户的默认页 / 购物页） | **一律刷新**（`Page.navigate` 到原 URL） |

    ★★ 2026-11-12 用户明确要求：**「卡死这种情况直接重新刷新就可以了」**
    ---------------------------------------------------------------
    在此之前，内存紧张（< `MEM_TIGHT_MB`）时这里是**跳过**导航修复的，
    理由是 2026-11-03 实测「10:36 1 页 → 10:39 导航修复 → 10:42 3 页卡死」。
    但那次结论把因果搞反了：**3 页卡死是因为内存本来就在持续被吃掉**，
    不是"刷新造成的"。跳过修复的真实后果是：

        11-12 08:00 TEMU-Goods-OnSale-Daily —— 卡死页整场没人动，
        在死页上跑了 8.5 / 10.8 分钟零输出、零产出 xlsx，最后被强杀。

    ⇒ 现在**内存紧不紧张都刷新**。`Page.navigate` 走的是浏览器进程，不需要渲染
      进程的 JS 线程，成本远低于"让一个死页挂着把整场任务拖死"。
      内存数字只写进日志，不再当拦截条件。
      `free_own_scratch_pages()` 仍先跑一次（那是纯赚的内存回收）。

    ⚠ 只有真的 `probe_page_alive == "hung"`（浏览器层能答、JS 线程不应答）才动。
      正常页一个字节都不改。`probe_page_alive` 现在自带**复核**，防忙页面被误判。
    ⚠ `repair_foreign=False` 可退回旧行为（只关自己的、不碰别人的）。

    返回：可用的端口（清理后重探；探不到返回 0，调用方按"窗口没开"处理）。
    """
    try:
        import cdp_transport as cdp            # noqa: PLC0415
    except Exception as e:                     # noqa: BLE001
        log("[开局自愈] cdp_transport 不可用（跳过）：%s" % str(e)[:80])
        return port
    if not port:
        return port

    mine = set()
    try:
        mine = set(cdp.registered_targets(port) or ())
    except Exception:                          # noqa: BLE001
        mine = set()

    avail = avail_phys_mb()
    tight = 0 <= avail < MEM_TIGHT_MB
    if tight:
        # ★ 2026-11-12 用户口径：「卡死这种情况直接重新刷新就可以了」。
        #   内存紧张**不再阻止**刷新卡死页（旧行为会让死页整场没人修，
        #   任务在死页上空转 8~10 分钟被强杀）。这里只把它记进日志。
        log("[开局自愈] 内存紧张（可用 %d MB < %d MB）→ 仍会刷新卡死页"
            "（2026-11-12 用户口径：刷新就能好）" % (avail, MEM_TIGHT_MB))
        # 顺手把自己留下的残留临时页清掉 —— 这是此刻唯一"只赚不亏"的动作：
        # 不碰用户的页，却能立刻还回几百 MB（每个 renderer 75~200 MB）。
        free_own_scratch_pages(port, log=log, window=window)
        try:
            avail = avail_phys_mb()
            if 0 <= avail < MEM_TIGHT_MB:
                log("[开局自愈] 清理后仍紧张（可用 %d MB）—— 建议人工关掉不用的程序" % avail)
            else:
                log("[开局自愈] 清理后内存已恢复（可用 %d MB ≥ %d MB）"
                    % (avail, MEM_TIGHT_MB))
                tight = False
        except Exception:                      # noqa: BLE001
            pass

    healed = repaired = skipped = 0
    try:
        for t in cdp.list_pages(port):
            tid = t.get("targetId") or t.get("id")
            try:
                if cdp.probe_page_alive(port, t) != "hung":
                    continue
            except Exception:                  # noqa: BLE001
                continue
            u = (t.get("url") or "")
            if tid in mine:
                try:
                    cdp.recover_hung_page(port, t, log=log)
                    healed += 1
                    log("[开局自愈] 关掉自有卡死页 %s（%s）" % (str(tid)[:8], u[:60]))
                except Exception:              # noqa: BLE001
                    pass
                continue
            if not repair_foreign:
                continue
            if not u or u.startswith(("about:blank", "chrome-extension://", "devtools://")):
                continue
            # ★ 2026-11-12：**内存紧不紧张都刷新**（用户口径「直接重新刷新就可以了」）。
            #   旧代码这里有个 `if tight: skipped += 1; continue`，副作用是死页整场没人动：
            #   11-12 08:00 的导出任务就是这样在死页上跑了 8~10 分钟零输出、被强杀。
            try:
                ok = cdp.navigate_hung_page(port, t, u, log=log)
                if ok:
                    repaired += 1
                    log("[开局自愈] 刷新修复卡死页（不关页%s）：%s"
                        % ("；内存紧张" if tight else "", u[:64]))
                else:
                    skipped += 1
            except Exception:                  # noqa: BLE001
                skipped += 1
    except Exception as e:                     # noqa: BLE001
        log("[开局自愈] 枚举页面失败（不阻断）：%s" % str(e)[:80])

    if healed and window:
        # 关页后端口可能变（渲染进程重启会给新端口），重探一次
        try:
            import ziniao_store as zs          # noqa: PLC0415
            new_port = zs.probe_port_by_window(window) or 0
            if new_port and new_port != port:
                log("[开局自愈] 端口 %s → %s（关页后重探）" % (port, new_port))
                return new_port
        except Exception:                      # noqa: BLE001
            pass
    if repaired:
        log("[开局自愈] 共修复 %d 个卡死页（刷新方式，无页面被关闭）" % repaired)
    if skipped:
        log("[开局自愈] ⚠ %d 个卡死页刷新后仍是 hung（刷不动了），"
            "多半是渲染进程真的死了 → 需要重开窗口" % skipped)
    return port
