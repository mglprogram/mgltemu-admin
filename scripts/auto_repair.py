# -*- coding: utf-8 -*-
"""auto_repair.py — 定时任务失败后**自动重跑一次**（给看门狗用）。

用户 2026-11-03 的要求
-----------------------
> 你有一个 30 分钟刷新面板的看门狗任务，那你去刷新面板的时候，
> 当检测到又失败任务，你去自动修复失败的任务。

看门狗（`watch_tasks.py`）本来就每 30 分钟读一遍所有任务的状态、还能从日志里
抽出真因 —— 它已经知道"谁失败了、为什么失败"，比任何外部工具都更适合做这件事。
之前它只做到「告警 + 顺手刷面板」，等于看见火只喊不救。

为什么不能简单粗暴地"失败就重跑"
--------------------------------
四条红线，缺一条就会变成新的故障源：

① **自激**：面板刷新任务自己失败 → 触发它 → 再失败 → 再触发……无限循环。
   巡检任务自己失败同理。⇒ 这两个任务**永不重试**。

② **无限重试**：任务真的坏了（平台改版、账号停用），每 30 分钟重跑一次，
   一天 48 次，既烧 Cloudflare 额度又占着紫鸟窗口，还会把日志刷成噪声。
   ⇒ 每个任务**每天有次数上限**，且同一次失败（同一个 LastRunTime）只重试一次。

③ **越跑越糟**：内存不足时（`avail_phys_mb < MEM_TIGHT_MB`）重载页面会把别人的页
   挤出去，实测会让「1 张卡死页」变成「3 张」。这正是 2026-11-03 那次事故的形状。
   ⇒ 内存紧张时**不重试**，只如实说明。

④ **没意义的重试**：退出码 5/6 是"窗口锁/发布锁被占，按设计跳过"，下一班次自然补，
   重试只会又撞一次锁。⇒ 跳过码不重试（它们本来也不在告警里，见 `ok_results`）。

重试之后呢
----------
不假装已经修好。告警照发（"已自动重试第 N 次"写在正文里），下一轮巡检按新结果重判：
  · 重试成功 → 面板变绿，不再告警（新 key，历史上那条已经消费掉了）；
  · 重试仍失败 → 又是新 key，会在 **上限内** 再试一次，之后放弃并把次数说清楚。

也就是说：**它替人做的是"再跑一次"这件低风险、高收益的事，不替人判断业务对错。**
"""
from __future__ import annotations

import os
import re
import subprocess
from datetime import datetime

#: 永不自动重试的任务：
#:   · 面板刷新 —— 重试它会再失败再触发，自激；
#:   · 巡检自身 —— 同上（而且它现在正在跑）。
NEVER_RETRY = frozenset({"AutomationPanel-Refresh", "TEMU-TaskWatch-30min"})

#: 「按设计跳过」的退出码：窗口锁/发布锁被占。
#:
#: ★ 2026-12-09 修：以前这里是**硬闸门**（`rc in SKIP_CODES` 直接不重试），
#:   理由写的是「重试只会再撞一次锁」。但实测下来这条把「跳过」变成了「漏跑」：
#:   锁被占是**暂时的**（占用者几分钟就结束），而任务当天不会再触发 ——
#:   2026-12-09 14:00 `TEMU-Today-Sales` rc=6 就是这样，当天再也没补上。
#:   ⇒ 现在**允许重试，但延迟**：`decide()` 放行并给出 `delay_min`，
#:     `trigger()` 等那么久再 `Start-ScheduledTask`，让占用者先跑完。
#:   延迟值 = `DEFAULT_SKIP_RETRY_DELAY_MIN`（默认 15 分钟），可用配置覆盖。
SKIP_CODES = frozenset({5, 6})

#: rc=5/6 时延后多少分钟再重试（等占用锁的那个任务跑完）。
DEFAULT_SKIP_RETRY_DELAY_MIN = 15

#: 「今天压根没跑」用的伪结果码（`SCHED_S_HAS_NOT_RUN` = 267011）。
#: 漏跑比重跑更值得救：任务今天没执行过，补一次不可能造成重复动作。
#: 它必须**穿过** `SKIP_CODES` 判断之外的所有闸门（内存/次数/时机都照常管）。
NOT_RUN = 267011

#: 每天每个任务最多重试几次（默认值，可被配置覆盖）。
DEFAULT_MAX_PER_DAY = 3

#: 距下一次计划运行不足这么多分钟就不重试 —— 反正马上就跑了，别抢窗口。
DEFAULT_SKIP_IF_NEXT_WITHIN_MIN = 10


def max_per_day(cfg: dict) -> int:
    try:
        return max(1, int(cfg.get("auto_repair_max_per_day", DEFAULT_MAX_PER_DAY)))
    except (TypeError, ValueError):
        return DEFAULT_MAX_PER_DAY


def skip_if_next_within(cfg: dict) -> int:
    try:
        return max(0, int(cfg.get("auto_repair_skip_if_next_within_min",
                                  DEFAULT_SKIP_IF_NEXT_WITHIN_MIN)))
    except (TypeError, ValueError):
        return DEFAULT_SKIP_IF_NEXT_WITHIN_MIN


def skip_retry_delay(cfg: dict) -> int:
    """rc=5/6 时延迟多少分钟再重试。"""
    try:
        return max(0, int(cfg.get("auto_repair_skip_retry_delay_min",
                                  DEFAULT_SKIP_RETRY_DELAY_MIN)))
    except (TypeError, ValueError):
        return DEFAULT_SKIP_RETRY_DELAY_MIN


def retry_allowed(name: str, entry: dict | None) -> bool:
    """注册表里这个任务是否**允许**自动重试（默认不允许，必须显式开）。

    为什么默认关：重跑等于**替用户再执行一次业务动作**。有些动作重跑无害
    （读页面、导出、推消息），有些不行（重启 DSH、发提醒）。让不安全的默认
    是"不重试"，只有注册表里写了 `自动重试: true` 的才动。
    """
    if not name or name in NEVER_RETRY:
        return False
    return bool((entry or {}).get("自动重试"))


def decide(name: str, rc, cfg: dict, entry: dict | None, st: dict,
           now: datetime | None = None, *,
           mem_tight: bool = False, minutes_to_next: float | None = None,
           last_run_key: str = "") -> tuple[bool, str]:
    """该不该重试 → `(要不要, 为什么)`。

    纯函数（不碰网络/不起进程），所有输入都由调用方给，好写测试也好排查。
    顺序按"越靠前越致命"排：安全闸门先于收益判断。

    ★ 2026-12-09：rc=5/6（锁被占）不再是硬闸门，改成**延迟重试**，
      原因见 `SKIP_CODES` 上方注释。调用方从 `why` 里读不出延迟时用默认值。
    """
    now = now or datetime.now()

    if not retry_allowed(name, entry):
        if name in NEVER_RETRY:
            return False, "自激风险：这是巡检/面板刷新自己，重试会无限循环"
        return False, "未在注册表开启「自动重试」（重跑等于再执行一次业务动作，必须显式授权）"

    if rc is None:
        return False, "读不到结果码，无法判断"

    # rc=5/6：锁被占，**要重试但必须延迟**（等占用者跑完）。
    # 这条放在"距下次运行"之前 —— 锁冲突比排班冲突更具体，先按锁来处理。
    if rc in SKIP_CODES:
        delay = skip_retry_delay(cfg)
        # 若延迟后会撞上下一班，就没必要了：直接等下一班更稳。
        if minutes_to_next is not None and 0 <= minutes_to_next <= delay:
            return False, ("rc=%s 是锁被占，但距下次计划运行只有 %.0f 分钟"
                           "（≤延迟 %d 分钟）→ 等下一班，不补跑"
                           % (rc, minutes_to_next, delay))
        if last_run_key and st.get("autorepair_done", {}).get(name) == last_run_key:
            return False, "这一次锁冲突已经安排过延迟补跑了（等结果）"
        day = now.date().isoformat()
        used = _count_today(st, name, day)
        cap = max_per_day(cfg)
        if used >= cap:
            return False, "今天已自动重试 %d 次（上限 %d），不再重跑 —— 需要人工看" % (used, cap)
        return True, ("rc=%s 是锁被占（按设计跳过）→ 延迟 %d 分钟补跑一次（第 %d 次）"
                      % (rc, delay, used + 1))

    # ★ 2026-11-12 用户口径：「卡死这种情况直接重新刷新就可以了」。
    #   原先这里是**硬闸门**（内存紧张直接不重试），理由是「重载页面会把别的页挤出去，
    #   实测让卡死页从 1 张变 3 张」。但那条实测把因果搞反了：3 页卡死是内存本来
    #   就在被持续吃掉，不是刷新造成的；而"不重试"的代价是任务当天彻底不跑
    #   （11-12 08:00 的在售款导出就是这样，告警里都写着"未重试"）。
    #   ⇒ 改成**只记一笔**，不再拦：卡死页由 `auth_guard.heal_own_hung_pages`
    #     在开跑时统一刷新（现在内存紧张也刷）。
    mem_note = ""
    if mem_tight:
        mem_note = "（内存紧张：开跑会先刷新卡死页，不再因此放弃重试）"

    if minutes_to_next is not None and 0 <= minutes_to_next < skip_if_next_within(cfg):
        return False, ("距下次计划运行只有 %.0f 分钟，直接等它更稳（不必抢窗口）"
                       % minutes_to_next)

    # 同一次失败只重试一次：key 是 LastRunTime，重试会刷新它，于是天然去重。
    if last_run_key and st.get("autorepair_done", {}).get(name) == last_run_key:
        return False, "这一次失败已经重试过了（等下一轮结果再判）"

    day = now.date().isoformat()
    used = _count_today(st, name, day)
    cap = max_per_day(cfg)
    if used >= cap:
        return False, "今天已自动重试 %d 次（上限 %d），不再重跑 —— 需要人工看" % (used, cap)

    if rc == NOT_RUN:
        return True, "今天还没跑过，补跑一次（第 %d 次）%s" % (used + 1, mem_note)
    return True, "第 %d 次自动重试%s" % (used + 1, mem_note)


def _count_today(st: dict, name: str, day: str) -> int:
    """今天已经替这个任务重试了几次。"""
    rec = (st.get("autorepair") or {}).get(name) or {}
    if rec.get("day") != day:
        return 0
    try:
        return int(rec.get("count") or 0)
    except (TypeError, ValueError):
        return 0


def record_attempt(st: dict, name: str, last_run_key: str,
                   now: datetime | None = None) -> None:
    """把"重试过一次"记进状态（调用方负责随后落盘）。"""
    now = now or datetime.now()
    day = now.date().isoformat()
    bucket = st.setdefault("autorepair", {})
    rec = bucket.get(name) or {}
    if rec.get("day") != day:
        rec = {"day": day, "count": 0}
    rec["count"] = int(rec.get("count") or 0) + 1
    rec["at"] = now.isoformat(timespec="seconds")
    bucket[name] = rec
    st.setdefault("autorepair_done", {})[name] = last_run_key


def _schedule_delayed(name: str, safe_name: str, delay_min: float) -> tuple[bool, str]:
    """延迟 `delay_min` 分钟后再触发任务，**不阻塞调用方**。

    做法：spawn 一个脱离的 powershell，它 `Start-Sleep` 完再 `Start-ScheduledTask`。
    - `CREATE_NO_WINDOW`：不弹黑框（与全项目口径一致，2026-11-27 立的规矩）
    - 不放进 DSH 的 job object：看门狗自己就是被调度起来的，
      子进程若被 job 掐掉，延迟补跑永远不会发生
    - 日志落在 `_logs/auto-repair/`，事后能查「补跑到底发没发生」
    """
    logdir = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "..", "_logs", "auto-repair")
    logdir = os.path.abspath(logdir)
    try:
        os.makedirs(logdir, exist_ok=True)
    except OSError:
        pass
    logfile = os.path.join(logdir, "delayed-trigger.log")

    secs = int(delay_min * 60)
    # 日志格式：把参数先拼成字面量再塞进 PowerShell，避免 -f 占位符被
    # Get-Date 的花括号/冒号干扰（实测会输出成 "delayed 2026-...T16:17:37min"）。
    ok_msg = "OK  delayed %.1fmin -> '%s'" % (float(delay_min), safe_name)
    err_msg = "ERR delayed %.1fmin -> '%s'" % (float(delay_min), safe_name)
    ps = (
        "$ErrorActionPreference='Stop';"
        "Start-Sleep -Seconds %d;"
        "$ts = Get-Date -Format s;"
        "try {"
        "  Start-ScheduledTask -TaskName '%s';"
        "  Add-Content -Path '%s' -Value \"[$ts] %s\""
        "} catch {"
        "  Add-Content -Path '%s' -Value \"[$ts] %s : $($_.Exception.Message)\""
        "}"
        % (secs, safe_name, logfile, ok_msg, logfile, err_msg)
    )
    try:
        kw = dict(
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            close_fds=True,
        )
        if os.name == "nt":
            # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
            kw["creationflags"] = 0x08000000 | 0x00000200
            si = subprocess.STARTUPINFO()
            si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            si.wShowWindow = 0                      # SW_HIDE
            kw["startupinfo"] = si
        subprocess.Popen(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            **kw
        )
    except Exception as e:                          # noqa: BLE001
        return False, "延迟触发器起不来：%s" % str(e)[:120]
    return True, "已安排 %d 分钟后补跑" % int(delay_min)


def trigger(name: str, timeout: float = 60.0, delay_min: float = 0) -> tuple[bool, str]:
    """异步触发一次任务（`Start-ScheduledTask`，不等结果）。

    为什么不等：一个任务可能要跑十几分钟甚至 165 分钟，看门狗必须马上返回，
    否则下一轮巡检会被自己堵住（`MultipleInstances=IgnoreNew` 会直接丢弃）。

    `delay_min` > 0 时**不阻塞等待**，而是 spawn 一个 detached 的延迟触发器：
    派一个小进程睡够再 `Start-ScheduledTask`。这样看门狗立刻返回，
    而补跑仍会在锁释放后发生（2026-12-09：rc=5/6 的补跑就靠它）。

    ⚠ 用参数化调用而不是拼字符串：任务名里有中文（`TEMU限流监控`）和空格，
    以前踩过 PowerShell 引号转义把命令搞坏、返回 127 的坑。
    """
    if not name:
        return False, "空任务名"
    safe = name.replace("'", "''")
    if delay_min and delay_min > 0:
        return _schedule_delayed(name, safe, delay_min)
    ps = "Start-ScheduledTask -TaskName '%s'" % safe
    try:
        p = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, "触发超时（%ds）" % int(timeout)
    except Exception as e:                                     # noqa: BLE001
        return False, "触发失败：%s" % str(e)[:120]
    if p.returncode != 0:
        return False, ((p.stderr or p.stdout or "").strip()[:150] or "rc=%d" % p.returncode)
    return True, "已触发"


def mem_is_tight() -> bool:
    """本机可用物理内存是否低于 `auth_guard.MEM_TIGHT_MB`。取不到就当**紧张**。

    取不到时保守判"紧张"：宁可少重跑一次，也不要在内存已经很糟时
    再开两个页面把别人挤出去。
    """
    try:
        import sys
        _lib = os.path.join(os.path.dirname(os.path.abspath(__file__)), "power", "lib")
        if _lib not in sys.path:
            sys.path.insert(0, _lib)
        import auth_guard                                 # noqa: PLC0415
        avail = auth_guard.avail_phys_mb()
        return avail is None or avail < int(auth_guard.MEM_TIGHT_MB)
    except Exception:                                          # noqa: BLE001
        return True


def minutes_until_next(next_iso: str, now: datetime | None = None) -> float | None:
    """距下一次计划运行还有几分钟（读不到返回 None = 不做这项判断）。

    ⚠ Windows 的 `NextRunTime.ToString('yyyy-MM-ddTHH:mm:ss')` 是秒级，但
    `Get-ScheduledTaskInfo` 原生格式带 **7 位**小数（`.0000000`），而
    `strptime` 的 `%f` 只吃 1~6 位 —— 不截断就解析失败，静默变成"不知道下次何时"，
    于是这条"快跑了就别抢窗口"的闸门形同虚设。2026-11-03 实测踩到。
    """
    now = now or datetime.now()
    s = str(next_iso or "").strip()
    if not s or s.startswith("0001-01-01"):
        return None
    s = s.split("+")[0].rstrip("Z")
    m = re.match(r"^(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2})(?:\.(\d+))?$", s)
    if not m:
        return None
    frac = (m.group(2) or "")[:6].ljust(6, "0")      # 7 位→6 位（%f 的上限）
    try:
        nxt = datetime.strptime(m.group(1) + "." + frac, "%Y-%m-%dT%H:%M:%S.%f")
    except ValueError:
        try:
            nxt = datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S")
        except ValueError:
            return None
    return (nxt - now).total_seconds() / 60.0
