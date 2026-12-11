#!/usr/bin/env python3
"""Run ONE scheduled task through a DSH headless agent session, keeping a real exit code.

WHY THIS EXISTS
---------------
`dsh --profile headless "<task>"` ALWAYS exits 0. Measured 2026-10-26: even when
the only tool call inside the turn failed with `[exit code: 5]`, the process
returned 0, because "the turn completed" is what rc=0 means there.

Every piece of the alerting chain keys off the process exit code:

    run_*.cmd -> exit /b <rc>
        |- manage.py health          -> 成功 / 失败
        |- watch_tasks.py            -> Feishu alert
        |- build_automation_data.py  -> RC_MAP 5/6 = waiting, else failed
        `- panel timeline            -> green / amber / red

So handing a task to an agent would silently paint every failure green. This
orchestrator restores the contract with a two-part sentinel:

  1. attempts.jsonl  - written by `dsh_run.py`, i.e. by CODE, on every attempt.
                       Ground truth. The model cannot forge it.
  2. verdict.json    - written by the model at the end, declaring the final rc.

Trust rules (deliberately paranoid):
  * no verdict, last attempt failed -> 70  (agent never finished the protocol)
  * no verdict, last attempt was 0  -> 0   (the code recorded success; the model
                                     only owes us a description, see decide())
  * no attempt at all   -> 71  (agent never actually ran anything)
  * verdict says 0 but the last attempt failed -> 72 unless the model marked
    `resolved: true` AND explained how in `resolution`
  * otherwise           -> the verdict's rc, passed straight through

Usage:
    python scripts\\dsh_task.py --task TEMU-Goods-DailyList --inner scripts\\tasks\\run_temu_goods_topup.cmd
    python scripts\\dsh_task.py --task X --inner Y --timeout 45 --dry-run

Exit codes: the task's real rc; 70/71/72 as above; 124 = orchestrator timeout.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import shutil
import subprocess
import sys
import time

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _has_console() -> bool:
    """本进程有没有控制台窗口（定时任务链里一律为 False）。

    见 `dsh_run.py` 同名函数：没有控制台时起 cmd/python 会弹可见黑框
    （2026-11-27 用户截图报障）。判不了就当没有（保守：宁可不弹）。
    """
    if os.name != "nt":
        return False
    try:
        import ctypes
        return bool(ctypes.windll.kernel32.GetConsoleWindow())
    except Exception:  # noqa: BLE001
        return False


def _sentinel_root() -> str:
    """哨兵根目录（与 `dsh_run.py` 同口径，详细原因见那边的注释）。

    ★ 2026-11-06：会话工作区被指到别处（如 `D:\\AI-workplace\\发货`）时，
      `workspace-write` 沙箱**只允许写那个工作区**。哨兵若还留在
      `TEMU\\_logs\\dsh-sentinel`，agent 在沙箱里根本写不进去
      （实测 PermissionError Errno 13 → attempts=0 → 判「等于没执行」rc=71）。
      ⇒ 本文件是 dsh 的**父进程**、在沙箱外，由它把哨兵根目录搬到工作区内，
        并用环境变量 `DSH_SENTINEL_ROOT` 通知子进程，两边必须一致。
    """
    return os.environ.get("DSH_SENTINEL_ROOT") or os.path.join(
        PROJ, "_logs", "dsh-sentinel")


SENTINEL_ROOT = _sentinel_root()

DSH_CMD = r"D:\DSH-O\resources\runtime\cli\bin\dsh.cmd"
PROFILE = "headless"

# ---------------------------------------------------------------- 固定会话（2026-12-05 用户令）
#
# ⚠️ **2026-12-07 起默认关闭** —— 上游 bug 导致在 headless profile 下**无法复用它**。
#
# 实测证据（2026-12-07，本机 DSH 0.1.5-rc.2）：
#   · 新会话第 1 轮正常；**第 2 轮带 `--session-id` 恢复必然**
#     `{"code":"TRANSPORT","message":"Connection error."}`；
#   · `step_end` 的 usage 全是 0 ⇒ **请求根本没发出去**，不是网络问题
#     （同一时刻直连 api.deepseek.com 返回 200）；
#   · 会话文件哪怕只有 50 KB / 2 轮也一样失败，与体积无关；
#   · 12-06 晚一波任务集体 rc=71（限流监控/Today-Sales/TaskWatch/Presale/PanelRefresh），
#     agent.log 全是同一句 TRANSPORT。
#
# 这是上游已知问题，不是本地配置：
#   · https://dshdocs.com/troubleshooting/headless-transport-error-after-tool-call/
#   · https://github.com/deepseek-ai/deepseek-harness/discussions/712 （resume 不可用）
#   · https://github.com/deepseek-ai/deepseek-harness/discussions/4954
#
# 所以：**默认回到"每次新建会话"**（那是稳定路径）。等上游修好后，
# 用 `DSH_FIXED_SESSION=1` 打开即可 —— 代码全在，不用改回来。
# 用户 2026-12-05 的要求保留在实现里，只是当前环境不支持。

#: 是否启用固定会话。默认 **关**（上游 resume bug）。
#: `DSH_FIXED_SESSION=1` 显式打开。
SESSION_ID_FILE = "session_id.json"


def _fixed_session_enabled() -> bool:
    """固定会话是否启用。

    ★ 2026-12-09 用户令：「固定在一个会话，禁止执行一次开一个会话」⇒ **默认开**。

    ⚠ 背景（2026-12-07 实测过的上游缺陷，必须知道）：
      headless profile 下**第 2 轮带 `--session-id` 恢复**时，dsh 会返回
      `{"code":"TRANSPORT","message":"Connection error."}` 且 `step_end` 的
      usage 全为 0（请求根本没发出去）。会话文件哪怕只有 50 KB / 2 轮也一样失败。
      这是上游已知问题：
        https://dshdocs.com/troubleshooting/headless-transport-error-after-tool-call/
        https://github.com/deepseek-ai/deepseek-harness/discussions/712

      所以当时的结论是「默认关」。现在用户明确要求固定会话，于是**默认开**，
      并做了三重兜底（见 main() 里的处理）：
        ① 恢复失败（TRANSPORT / does not exist / 写句柄占用）→ 自动删旧 id、
           新建会话重跑一次，任务不会因为会话坏掉而失败；
        ② 每轮把 turn 数写回，到 `DSH_SESSION_MAX_TURNS` 主动换新；
        ③ 真正想回到"每次新建"：`DSH_FIXED_SESSION=0`。

      换句话说：**能复用就复用，复用不了就自愈换新** —— 用户要的"不要每次新开"
      在有复用的能力时得到满足，同时不会像 12-07 那样把任务拖死。
    """
    return str(os.environ.get("DSH_FIXED_SESSION") or "1").strip().lower() not in (
        "0", "false", "no", "off")


def _session_id_file(task: str, sentinel_root: str = "") -> str:
    # ⚠ 存在哨兵目录的**上一级**：每轮 reset_sentinel() 会 rmtree 整个哨兵目录，
    #   若把 session_id.json 放里面，每轮都会被清掉 ⇒ 永远 session=new。
    #   放上一级既跟着 workspace 走，又不受 rmtree 影响。
    root = sentinel_root or SENTINEL_ROOT
    safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in task) or "task"
    return os.path.join(root, "sessions", safe + ".json")


#: 一个固定会话最多复用多少轮，超过就换新（防历史无限膨胀）。
#: DSH 自带 dsh-compaction-basic 会在上下文 80% 时自动压缩，但长期累积仍会变慢，
#: 200 轮约够一个任务跑半年。0 = 永不换（不推荐）。可用 DSH_SESSION_MAX_TURNS 覆盖。
def _max_session_turns() -> int:
    try:
        return max(0, int(os.environ.get("DSH_SESSION_MAX_TURNS") or "200"))
    except ValueError:
        return 200


def _read_session_id(task: str, sentinel_root: str = "") -> str:
    """读固定会话 id；文件不存在/损坏/超轮次返回空（首轮会自动建新会话）。"""
    if not _fixed_session_enabled():
        return ""
    p = _session_id_file(task, sentinel_root)
    try:
        with open(p, encoding="utf-8") as fh:
            d = json.load(fh)
        sid = str(d.get("session_id") or "").strip()
        if not sid.startswith("session-"):
            return ""
        turns = int(d.get("turns") or 0)
        cap = _max_session_turns()
        if cap and turns >= cap:
            print(f"[dsh_task] 固定会话已跑 {turns} 轮（上限 {cap}）→ 换新会话", flush=True)
            return ""
        return sid
    except Exception:  # noqa: BLE001 - 读不到就当首轮
        return ""


def _write_session_id(task: str, sid: str, sentinel_root: str = "", turns: int = 0) -> None:
    """持久化会话 id（给下一轮复用）。失败不影响本轮任务。"""
    if not sid.startswith("session-"):
        return
    p = _session_id_file(task, sentinel_root)
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            json.dump({"session_id": sid, "turns": int(turns), "saved_at": _now_iso()},
                      fh, ensure_ascii=False)
        os.replace(tmp, p)
    except Exception as exc:  # noqa: BLE001
        print(f"[dsh_task] 固定会话 id 写盘失败（不影响本轮）：{str(exc)[:100]}", file=sys.stderr, flush=True)


def _session_turns(task: str, sentinel_root: str = "") -> int:
    """当前会话已跑轮数（读不出来当 0）。"""
    p = _session_id_file(task, sentinel_root)
    try:
        with open(p, encoding="utf-8") as fh:
            return max(0, int(json.load(fh).get("turns") or 0))
    except Exception:  # noqa: BLE001
        return 0


def _now_iso() -> str:
    import datetime as _dt
    return _dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _session_id_from_events(raw: str) -> str:
    """从 dsh --json 输出里抓 `{"type":"session","sessionId":"session-…"}`。"""
    for line in (raw or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ev.get("type") == "session":
            sid = str(ev.get("sessionId") or "").strip()
            if sid.startswith("session-"):
                return sid
    return ""


def _turn_from_events(raw: str) -> int:
    """从 dsh --json 输出里抓最后一个 `turn_start`/`turn_end` 的 turn 值。

    轮次上限靠它判断：同一会话复用 N 轮后换新，避免历史无限膨胀。
    """
    turn = 0
    for line in (raw or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ev.get("type") == "status" and ev.get("phase") in ("turn_start", "turn_end"):
            try:
                turn = max(turn, int(ev.get("turn") or 0))
            except (ValueError, TypeError):
                pass
    return turn

NO_VERDICT = 70
NO_ATTEMPT = 71
UNRESOLVED = 72
BAD_USAGE = 90
TIMEOUT = 124

#: 全局"按设计跳过"的返回码 —— **不是故障**，与所有下游口径一致：
#:   · `5` = 紫鸟窗口锁没拿到（别的任务正占着同一扇店窗口）
#:   · `6` = 发布锁没拿到（已有发布在跑，那一轮会重建同一份数据）
#: 注册表的 `ok_results`、面板的 `RC_MAP`、`watch_tasks` 的巡检白名单
#: 都把这两个码归为"跳过/等待"，从不计入 problem。
#:
#: ★ 2026-11-02 实测事故：`TEMU-Today-Sales` 08:35 那一轮因为
#:   `TEMU-BEL-Abnormal-Daily` 卡在 auth 上一直占着 BHY+BEL，等锁 4 分钟后
#:   按设计返回 `rc=5`。但 agent 因为 `turn=error` 没能写 verdict，
#:   `decide()` 一律判成 **70「失败」** ⇒ 面板/巡检/飞书全报「运行失败」，
#:   而实际上这一轮本来就不该跑（下一班次会补）。
#:   ⇒ 没有 verdict 时，只要最后一个真实退出码本身就是 SKIP_CODES 之一，
#:     就原样透传它（它不需要 agent 解释"为什么跳过"，脚本已经解释过了）。
SKIP_CODES = frozenset({5, 6})


def _now() -> str:
    return _dt.datetime.now().astimezone().isoformat(timespec="seconds")


def sentinel_dir(task: str) -> str:
    safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in task) or "task"
    return os.path.join(SENTINEL_ROOT, safe)


def reset_sentinel(task: str) -> str:
    """清空并重建哨兵目录。参数可以是任务名，也可以是**已经算好的绝对路径**。

    ⚠ 固定会话的 id 存在哨兵目录的**上一级**（`sessions/`），所以这里 rmtree
      不碰它 —— 曾把 id 放本目录里导致每轮都被清、永远 session=new（2026-12-05 实测）。
    """
    d = task if os.path.isabs(task) else sentinel_dir(task)
    if os.path.isdir(d):
        shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d, exist_ok=True)
    return d


def read_attempts(d: str) -> list[dict]:
    path = os.path.join(d, "attempts.jsonl")
    if not os.path.isfile(path):
        return []
    out: list[dict] = []
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                out.append({"rc": None, "note": "unparseable attempt line"})
    return out


def _attempt_after(attempt: dict, ts: float) -> bool:
    """这条 attempt 是不是**本轮**写的（`finished` 晚于 ts）。解析不出来 → 不信。"""
    raw = attempt.get("finished") or attempt.get("ts") or ""
    try:
        dt = _dt.datetime.fromisoformat(str(raw))
    except (TypeError, ValueError):
        return False
    if dt.tzinfo is None:
        dt = dt.astimezone()
    return dt.timestamp() >= (ts - 5.0)


def read_verdict(d: str) -> dict | None:
    """读 agent 写的 verdict.json。

    ⚠ 必须用 `utf-8-sig`：agent 常用 PowerShell 写这个文件（`Set-Content` /
      `Out-File` 默认带 BOM），而 `json.load` 用严格 `utf-8` 读 BOM 会抛
      `Unexpected UTF-8 BOM`。2026-10-28 实测：TEMU-Today-Sales 18:45 那轮
      verdict.json 明明写好了（rc=0，BOM 开头 EF BB BF），这里却解析失败返回
      None ⇒ 判成「agent 没写 verdict」⇒ 面板报 rc=70「失败」——**假告警**，
      实际任务成功。`utf-8-sig` 对无 BOM 的文件行为完全一样，所以直接换掉。
    """
    path = os.path.join(d, "verdict.json")
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as fh:
            data = json.load(fh)
    except (json.JSONDecodeError, OSError):
        return None
    return data if isinstance(data, dict) else None


def verdict_problem(d: str) -> str:
    """verdict.json 存在但读不出来时，给出**人话原因**（而不是静默当"没写"）。

    2026-10-28 的事故就是因为"解析失败"和"文件不存在"被压成同一个 None，
    面板只能说"agent 没写 verdict"，把真因（BOM）埋掉了。

    ⚠ 只有**真的读不出来**才返回问题描述。BOM 现已被 `utf-8-sig` 兼容，
      能读出来就不算问题（否则每次正常带 BOM 的文件都会误报）。
    """
    path = os.path.join(d, "verdict.json")
    if not os.path.isfile(path):
        return ""
    try:
        raw = open(path, "rb").read()
    except OSError as exc:
        return "verdict.json 存在但读不出（%s）" % exc

    has_bom = raw[:3] == b"\xef\xbb\xbf"
    try:
        data = json.loads(raw.decode("utf-8-sig", "replace"))
    except json.JSONDecodeError as exc:
        hint = "（带 BOM，已按 utf-8-sig 解码后仍失败）" if has_bom else ""
        return "verdict.json 不是合法 JSON%s：%s" % (hint, str(exc)[:120])

    if not isinstance(data, dict):
        return "verdict.json 存在但结构不是对象（实际是 %s）" % type(data).__name__
    return ""


def registry_path() -> str:
    env = os.environ.get("SCHEDULED_TASKS_REGISTRY")
    if env:
        return env
    return os.path.join(
        os.path.expanduser("~"), ".agents", "skills", "scheduled-tasks", "tasks.json"
    )


def load_entry(task: str) -> dict | None:
    """Find one task in the scheduled-tasks registry."""
    path = registry_path()
    try:
        # utf-8-sig: the registry is written by PowerShell, which prepends a BOM.
        with open(path, encoding="utf-8-sig") as fh:
            reg = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"[dsh_task] cannot read registry {path}: {exc}", file=sys.stderr, flush=True)
        return None
    for entry in reg.get("tasks", []):
        if entry.get("name") == task:
            return entry
    return None


def _as_int(value) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and re.fullmatch(r"-?\d+", value.strip()):
        return int(value.strip())
    return None


def read_credential_key() -> str:
    """Pull the DEEPSEEK_API_KEY out of ~/.dsh/.credentials.yaml `refs:`.

    Deliberately a hand-rolled scan rather than a YAML dependency: the file is
    tiny, the shape is stable, and a malformed file must not raise here.
    """
    home = os.environ.get("DSH_HOME") or os.path.join(os.path.expanduser("~"), ".dsh")
    path = os.path.join(home, ".credentials.yaml")
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError:
        return ""
    for line in text.splitlines():
        m = re.match(r"\s*DEEPSEEK_API_KEY\s*:\s*(\S+)\s*$", line)
        if m:
            return m.group(1).strip("'\"")
    return ""


def build_prompt(task: str, inner: str, sentinel: str, budget_s: int = 0,
                 doc: str = "", cwd: str = "") -> str:
    """The whole protocol, spelled out. Short on purpose: less room to improvise.

    `doc`：可选的「任务说明书」绝对路径。给了就把「先读它」写进第 1 步之前——
    复杂任务（如整条发货链）不能指望 prompt 讲完所有坑，说明书才是权威。
    `cwd`：会话工作目录（默认 PROJ）。`dsh_task.py` 用它在哪个目录起 dsh，
    决定这条会话落在**哪个 DSH 工作区**——用户 2026-11-06 要求
    「激活的会话在发货这个工作区出现」，就是靠把 cwd 指到 `D:\\AI-workplace\\发货`。
    """
    run_py = os.path.join(PROJ, "scripts", "dsh_run.py")
    inner_abs = inner if os.path.isabs(inner) else os.path.join(PROJ, inner)
    work = cwd or PROJ
    budget = ""
    if budget_s > 0:
        budget = (
            f"\n⏱ 你只有约 {budget_s // 60} 分钟。到点会被强杀、什么都留不下。"
            f"宁可提前收尾写 verdict，也不要卡在修复上。\n"
        )
    brief = ""
    if doc:
        brief = (
            "\n第 0 步（先做）：读任务说明书，它是唯一权威，本提示里没写的细节都在那儿：\n"
            f"  {doc}\n"
            "看完再动手。说明书与实际冲突时，以实际页面为准，并在 verdict 里指出。\n"
        )
    return f"""你是定时任务「{task}」的无人值守执行器。严格按下面 4 步做，不要做任何额外的事。
{budget}{brief}

第 1 步（唯一允许的运行方式）：
在 {work} 目录下执行（会话工作目录就是它；业务脚本在 {PROJ}）：
python "{run_py}" --task "{task}" -- "{inner_abs}"

这个包装器会把**真实退出码**写进 attempts.jsonl，并把它作为自己的退出码返回。
不要绕过它直接跑业务脚本，也不要自己编造退出码。

第 2 步：看第 1 步的退出码。
- 如果是 0：直接进第 4 步。
- 如果非 0：读日志（{PROJ}\\_logs\\ 下与本任务相关的目录）判断原因，最多再重试 1 次
  （用同一个包装器命令，可加 --note 说明这次为什么重试）。
  注意退出码 5 / 6 表示「窗口锁/发布锁被占，按设计跳过」，不是故障，**不要重试**。

第 3 步：如果两次都失败，且你判断是环境类的临时问题（登录态、网络、页面没加载），
可以尝试修复后重跑；如果是业务规则或平台侧问题，不要硬试，保留失败。

第 4 步（必须做）：把结论写进这个文件（UTF-8，JSON）：
{sentinel}\\verdict.json
格式：
{{"rc": <最终退出码，整数>, "resolved": <true|false>, "resolution": "<若 rc=0 但曾失败，说明你做了什么让它成功；否则空串>", "diagnosis": "<一句话结论，中文，给运维看>"}}

字段口径：
- rc 必须等于最后一次 attempts.jsonl 里的真实退出码（如果你放弃了，就是那个失败码）。
- 只有「你确实做了什么让任务成功」才允许 rc=0 且 resolved=true；什么都不做就写 rc=0 是错的。
- diagnosis 要具体，不要写「任务失败」这种废话；写清哪一步、什么原因。

最后只回复一行：VERDICT rc=<rc>"""


def agent_budget_seconds(outer_minutes: int) -> int:
    """How long the AGENT may run, in seconds. Must be < the Windows limit.

    WHY (2026-10-29, two production false alarms):
      `manage.py apply` writes `ExecutionTimeLimit = timeout_minutes`. The old
      formula gave the agent `timeout_minutes * 1.5 + 5` - i.e. ALWAYS more than
      Windows allows. So Windows killed the tree mid-turn, dsh_task never got to
      read the sentinel, and Task Scheduler recorded 267014 ("terminated").

      - `TEMU-BEL-Abnormal-Daily` 08:30: business finished rc=0 at 09:05, but the
        kill at 08:40 had already been recorded -> watchdog alerted a failure.
      - `TEMU限流监控` 07:30: same shape.

    One minute of headroom lets dsh_task kill the agent, read attempts.jsonl and
    return the REAL exit code before Windows does it for us.
    """
    return max(30, (int(outer_minutes) - 1) * 60)


def _kill_tree(proc: subprocess.Popen) -> None:
    """Kill the agent AND its descendants.

    `subprocess.run(timeout=...)` only kills the direct child (`cmd.exe`); the
    grandchild `dsh` keeps the stdout/stderr pipes open, so `communicate()` then
    blocks until the agent finishes on its own. Measured 2026-10-29: a 1200s
    budget took 2129s to return.
    """
    try:
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        proc.kill()
    except OSError:
        pass


def run_agent(prompt: str, timeout_s: int, env: dict,
              prompt_file: str = "", cwd: str = "",
              session_id: str = "") -> tuple[int, str]:
    """Run the headless agent. Returns (dsh_rc, combined_tail).

    The prompt goes in over STDIN (`-`), never as an argument: it is multi-line
    and full of quotes/braces, which `cmd /c` would mangle.

    ★ 2026-11-02：改成「先落盘成文件，再用 `type file | dsh` 喂进去」。
      那天 `TEMU-Goods-DailyList`(08:40) 与 `TEMU-Presale-Notify`(08:50)
      双双 `tools=[] turn=error`、耗时约 20 秒、`dsh_rc=1` ——
      正是 dsh 自己的 `a task is required` 报错，也就是 **stdin 是空的**。
      用 `communicate(input=...)` 走匿名管道时，若子进程在父进程写完之前
      就退出（或 cmd 的中转层提前关掉句柄），prompt 会**静默丢失**，
      而且 `communicate` 不报错 —— 变成「任务没跑，还看不出为什么」。

      落盘 + 重定向是确定的：文件就在那儿，dsh 要么读到要么报错。
      顺带把 prompt 留档，事后能直接看当初到底喂了什么。
    """
    stdin_src = subprocess.PIPE
    redirect = None
    if prompt_file:
        try:
            with open(prompt_file, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(prompt)
            # `cmd /c ... "-"` 仍走 stdin；用 `< file` 让 cmd 负责重定向，
            # 这样不依赖父进程与子进程之间的匿名管道时序。
            redirect = prompt_file
        except OSError:
            redirect = None

    # ★ 2026-12-05 固定会话：带上 --session-id 恢复同一个会话（不带则每次新建）。
    #   注意它必须放 `--profile` 之后、stdin 占位 `-` 之前 —— dsh 的 app 参数解析顺序。
    sid_args = ["--session-id", session_id] if session_id else []
    if redirect:
        cmd = ["cmd", "/c", DSH_CMD, "--profile", PROFILE, "--json", *sid_args, "-",
               "<", redirect]
        stdin_src = subprocess.DEVNULL
    else:
        cmd = ["cmd", "/c", DSH_CMD, "--profile", PROFILE, "--json", *sid_args, "-"]

    try:
        # ★ 同样一律 CREATE_NO_WINDOW（2026-11-27）：
        #   run_hidden.vbs 只是「隐藏」控制台，环境里仍有控制台句柄，
        #   裸 Popen 起 cmd 会给子进程新分配一个**可见**控制台 ⇒ 弹黑框。
        #   panel_refresh 自己还会再起 node/pnpm，NO_WINDOW 会被后代继承。
        _kw = dict(
            cwd=(cwd or PROJ),
            env=env,
            stdin=stdin_src,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        if os.name == "nt" and os.environ.get("PW_SHOW_CONSOLE") != "1":
            _kw["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
        proc = subprocess.Popen(cmd, **_kw)
    except OSError as exc:
        return 1, f"cannot start dsh: {exc!r}"

    feed = None if redirect else prompt.encode("utf-8")
    try:
        out, err = proc.communicate(input=feed, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        try:
            out, err = proc.communicate(timeout=20)
        except subprocess.TimeoutExpired:
            out, err = b"", b""
        tail = ((out or b"") + b"\n" + (err or b"")).decode("utf-8", "replace").strip()
        return TIMEOUT, f"orchestrator timeout after {timeout_s}s\n{tail}"
    raw = (out or b"").decode("utf-8", "replace")
    err = (err or b"").decode("utf-8", "replace")
    return proc.returncode, (raw + "\n" + err).strip()


def summarize_events(raw: str) -> dict:
    """Pull the useful bits out of the --json event stream for the log."""
    info: dict = {"tools": [], "final": "", "turn_reason": ""}
    for line in raw.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        kind = ev.get("type")
        if kind == "tool_call":
            info["tools"].append(str(ev.get("tool") or "?"))
        elif kind == "final":
            info["final"] = str(ev.get("text") or "")
        elif kind == "status" and ev.get("phase") == "turn_end":
            reason = ev.get("reason") or {}
            if isinstance(reason, dict):
                info["turn_reason"] = str(reason.get("kind") or "")
    return info


def decide(attempts: list[dict], verdict: dict | None,
           verdict_issue: str = "") -> tuple[int, str]:
    """Apply the trust rules. Returns (exit_code, explanation).

    The single hard rule: **rc=0 is only credible when the LAST recorded attempt
    also returned 0.** A genuine repair always appends a fresh attempt via
    dsh_run.py, so there is never a reason to accept "trust me, it worked" on top
    of a failed record. `resolved` / `resolution` are then purely descriptive.

    `verdict_issue` 是 verdict.json 存在却读不出来时的人话原因。带上它，
    这样面板/日志能显示真因（如 BOM），而不是笼统的"agent 没写 verdict"。
    """
    if verdict is None:
        detail = ("；" + verdict_issue) if verdict_issue else ""
        if not attempts:
            return NO_ATTEMPT, "agent 既没跑包装器、也没写 verdict —— 这一轮等于没执行" + detail
        last = _as_int(attempts[-1].get("rc"))
        # ★ 2026-11-02：跳过码不需要 agent 解释。
        #   `5`/`6` 是脚本自己判出来的「按设计跳过」，语义已经在退出码里，
        #   而 agent 恰恰可能因为 turn=error 没机会写 verdict。
        #   旧行为把它们一律压成 70「失败」⇒ 每天窗口锁一挤，面板就红一片。
        if last in SKIP_CODES:
            return last, (
                f"agent 没写 verdict，但最后一次真实退出码 {last} 本身是"
                f"「按设计跳过」（5=窗口锁被占 / 6=发布锁被占），按跳过透传" + detail
            )
        # ★ 2026-11-03：业务 rc=0 时不需要 verdict 作证。
        #   `TEMU-Presale-Notify` 17:40 那轮业务 291 秒跑完、`notify end rc=0` 都写进
        #   业务日志了，可 agent 在写 verdict 之前撞上
        #   `STREAM_CLOSED: Messages stream ended before message_stop` ——
        #   旧逻辑判 70「失败」⇒ 面板红、巡检告警，而活其实干完了。
        #
        #   这不是放松信任模型：rc 从来不是模型说的，是 `dsh_run.py`（代码）落的盘。
        #   verdict 只提供「解决了什么」的描述，它缺席不该反转一个代码记录的事实。
        #   非 0 仍然一律 70（见上），因为那时"到底算不算成功"确实要人/模型解释。
        if last == 0:
            return 0, (
                "agent 没写 verdict（会话流被中断），但包装器最后一次真实退出码是 0"
                " —— 业务已跑完，按成功透传" + detail
            )
        return NO_VERDICT, f"agent 没写 verdict（最后一次真实退出码 {last}）" + detail

    rc = _as_int(verdict.get("rc"))
    if rc is None:
        return NO_VERDICT, f"verdict.json 里的 rc 不是整数：{verdict.get('rc')!r}"

    if not attempts:
        return NO_ATTEMPT, f"verdict 声明 rc={rc}，但 attempts.jsonl 是空的 —— 没有真实执行记录"

    last_rc = _as_int(attempts[-1].get("rc"))
    prior_failures = [a.get("rc") for a in attempts[:-1] if _as_int(a.get("rc")) not in (0, None)]

    if rc == 0:
        if last_rc != 0:
            return (
                UNRESOLVED,
                f"verdict 声明成功，但最后一次真实退出码是 {last_rc}，"
                f"且没有追加一次成功的执行记录（resolved={verdict.get('resolved')}）",
            )
        if prior_failures:
            note = str(verdict.get("resolution") or "").strip()
            suffix = f"：{note}" if note else "（未说明如何解决）"
            return 0, f"前 {len(prior_failures)} 次失败 {prior_failures} 后重跑成功{suffix}"
        return 0, "成功"

    diagnosis = str(verdict.get("diagnosis") or "").strip()
    return rc, diagnosis or f"退出码 {rc}"


def refresh_panel_if_needed(task: str) -> None:
    """Fire the panel-refresh hook from OUTSIDE the agent's job object.

    WHY this cannot stay in the inner .cmd (measured 2026-10-26):
      DSH wraps every command it spawns in a `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`
      job. `notify_panel.cmd` works by spawning a *detached* publisher and
      returning immediately, so the publish outlives the task. Under the agent
      that detached child is inside the job and is killed the moment the session
      ends - the marker got dropped, but nothing ever published. Verified with a
      probe: the child's `CHILD-FINISHED` line never appeared.

      dsh_task.py is the PARENT of the dsh process, so it sits outside that job.
      Spawning the hook here keeps the original fire-and-forget behaviour.

    The inner .cmd still calls notify_panel.cmd; that call is neutralised by
    DSH_AGENT_INNER (see notify_panel.cmd) so a run never publishes twice.
    """
    entry = load_entry(task)
    if entry is None:
        return
    if not entry.get("刷新面板", False):
        # Includes the panel-refresh task itself: hooking it would self-excite.
        return
    script = os.path.join(PROJ, "scripts", "panel_refresh.py")
    if not os.path.isfile(script):
        return
    try:
        # 同样一律 CREATE_NO_WINDOW（2026-11-27）：panel_refresh 会再起 node/pnpm，
        # 子进程不分配控制台，后代继承同一个隐藏控制台，整链不弹窗。
        _kw = dict(
            cwd=PROJ,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if os.name == "nt" and os.environ.get("PW_SHOW_CONSOLE") != "1":
            _kw["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
        subprocess.Popen(
            [sys.executable, script, "--request", "--reason", f"dsh:{task}"],
            **_kw,
        )
        print(f"[dsh_task] panel refresh requested ({task})", flush=True)
    except Exception as exc:  # noqa: BLE001 - never let this change the task rc
        print(f"[dsh_task] panel refresh request failed: {exc!r}", file=sys.stderr, flush=True)


def decide_timeout(attempts: list[dict], verdict: dict | None,
                   verdict_issue: str = "") -> tuple[int, str]:
    """Judge a run the orchestrator had to kill.

    Different question from `decide()`: there the worry is a model claiming
    success it did not achieve. Here the model never got to claim anything —
    WE killed it. So the business's own last attempt is the best available truth,
    and requiring a verdict would turn a finished job into a failure (that is
    exactly the 2026-10-29 `TEMU-BEL-Abnormal-Daily` alarm: 82 orders converted,
    rc=0 recorded, then reported as "被终止").

    The one thing that must NOT change: an attempt that failed stays failed.
    """
    if verdict is not None:
        return decide(attempts, verdict, verdict_issue)

    last = _as_int(attempts[-1].get("rc"))
    if last is None:
        return NO_VERDICT, "agent 超时被终止，最后一次执行记录读不出退出码"
    if last == 0:
        return 0, "agent 超时被终止，但业务脚本本身已跑完并返回 0"
    return last, "agent 超时被终止，业务脚本最后一次返回 %s" % last


def _write_agent_output(sentinel: str, dsh_rc: int, elapsed: float, raw: str) -> None:
    """把 dsh 的原始输出落盘（agent.log），并在末尾压一行人话摘要。

    为什么必须落盘（2026-11-02 实测）：当天 4 个任务 `turn=error` + `tools=[]`，
    即 agent 连容器都没进就退出了，但 `run_agent` 的返回值只活在内存里 ——
    事后翻 `_logs` 只能看到「agent 没写 verdict」，真正原因（凭据、429、
    沙箱起不来、模型不可用）一个字都没留下，只能靠猜。
    """
    try:
        with open(os.path.join(sentinel, "agent.log"), "w", encoding="utf-8", errors="replace") as fh:
            fh.write(f"# dsh_rc={dsh_rc} elapsed={elapsed}s\n")
            fh.write(raw or "(no output)\n")
    except OSError:
        pass


def _agent_error_hint(raw: str) -> str:
    """从 dsh 输出里挑一句「为什么没跑起来」——给 rc=70/71 用的真因。

    只在「agent 根本没动」时才需要它：此时 verdict 必然缺失，
    面板只能显示「agent 没写 verdict」，等于没解释。
    """
    if not raw:
        return ""
    pats = (
        (r"a task is required", "dsh 没收到任务正文（stdin 传空 ⇒ 提示词在管道上丢了）"),
        (r"MISSING_CREDENTIAL", "缺少 API 凭据（MISSING_CREDENTIAL）"),
        (r"rate.?limit|429|Too Many Requests", "模型接口被限流（429）"),
        (r"余额|balance|insufficient|quota", "模型账户额度不足"),
        (r"ECONNREFUSED|ETIMEDOUT|ENOTFOUND|socket hang up|Connection (was )?reset", "网络中断（连不上模型接口）"),
        (r"SetNamedSecurityInfoW|sandbox.*fail|failed to provision", "沙箱起不来（workspace-write 无法落地）"),
        (r"no such model|model.*not found|unknown model", "模型名不可用"),
        (r"Unauthorized|401|invalid.*api.?key", "API Key 无效（401）"),
        (r"turn.*error|Error:", ""),      # 兜底：只作为"命中"信号，不给具体猜测
    )
    for pat, text in pats:
        if re.search(pat, raw, re.I):
            if text:
                return text
            break
    # 兜底：抓输出里第一条像错误的东西
    for line in raw.splitlines():
        s = line.strip()
        if not s or s.startswith("{"):
            continue
        if re.search(r"error|失败|exception|refused|timeout", s, re.I):
            return s[:160]
    return ""


def _write_run_json(task: str, inner: str, elapsed: float, dsh_rc: int,
                    attempts: list[dict], verdict: dict | None,
                    code: int, why: str, events: dict) -> None:
    """Keep the raw event stream for post-mortems; health/panel only read the rc."""
    try:
        with open(os.path.join(sentinel_dir(task), "run.json"), "w", encoding="utf-8") as fh:
            json.dump(
                {
                    "task": task,
                    "inner": inner,
                    "started": _now(),
                    "elapsed_s": elapsed,
                    "dsh_rc": dsh_rc,
                    "attempts": attempts,
                    "verdict": verdict,
                    "final_rc": code,
                    "explanation": why,
                    "agent_final": events["final"][:2000],
                },
                fh,
                ensure_ascii=False,
                indent=2,
            )
    except OSError:
        pass


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--task", required=True, help="registry task name")
    ap.add_argument("--inner", default="", help="existing run_*.cmd; default: from registry `dsh.inner`")
    ap.add_argument("--timeout", type=int, default=0, help="minutes; 0 = registry/default")
    ap.add_argument("--doc", default="", help="任务说明书绝对路径；默认取注册表 dsh.doc")
    ap.add_argument("--cwd", default="",
                    help="会话工作目录；决定这条会话落在哪个 DSH 工作区。默认取注册表 dsh.workspace")
    ap.add_argument("--dry-run", action="store_true", help="print the prompt and exit")
    args = ap.parse_args(argv)

    inner = args.inner
    timeout_s = args.timeout * 60
    doc = args.doc
    cwd = args.cwd
    if not inner or timeout_s <= 0 or not doc or not cwd:
        entry = load_entry(args.task)
        dsh_cfg = (entry or {}).get("dsh") or {}
        if not inner:
            inner = str(dsh_cfg.get("inner") or "").strip()
        if timeout_s <= 0:
            # NEVER exceed the task's own ExecutionTimeLimit: Windows kills the
            # whole tree at that point and records 267014, so anything the agent
            # concluded after it is lost. Leave 1 minute to unwind and report.
            timeout_s = agent_budget_seconds(int((entry or {}).get("timeout_minutes") or 30))
        # ★ 2026-11-06 用户要求「激活的会话在发货这个工作区出现」：
        #   DSH 按**会话工作目录**归类到工作区（实测 session_projcache 里记的是 cwd）。
        #   所以 `dsh.workspace` 必须真的用来起 dsh 进程。
        if not doc:
            doc = str(dsh_cfg.get("doc") or "").strip()
        if not cwd:
            cwd = str(dsh_cfg.get("workspace") or "").strip()
    if not inner:
        print(
            f"[dsh_task] no inner command: pass --inner or set `dsh.inner` on task {args.task!r}",
            file=sys.stderr,
            flush=True,
        )
        return BAD_USAGE
    if cwd and not os.path.isdir(cwd):
        # 目录不存在就别把会话起在一个不存在的地方（DSH 会自己建，但工作区归不了类）
        print(f"[dsh_task] workspace {cwd!r} does not exist; falling back to {PROJ}",
              file=sys.stderr, flush=True)
        cwd = ""

    # ★ 2026-11-06：会话工作区不在 PROJ 时，哨兵必须搬进工作区（沙箱只能写那儿）。
    #   父进程（本文件）在沙箱外，替子进程把目录建好；子进程靠同一个环境变量找它。
    sentinel_root = SENTINEL_ROOT
    if cwd and os.path.normcase(os.path.abspath(cwd)) != os.path.normcase(
            os.path.abspath(PROJ)):
        sentinel_root = os.path.join(cwd, "_dsh-sentinel")
        os.makedirs(sentinel_root, exist_ok=True)
        print(f"[dsh_task] sentinel root moved into workspace: {sentinel_root}", flush=True)

    sentinel = os.path.join(sentinel_root, "".join(
        c if c.isalnum() or c in "-_." else "_" for c in args.task) or "task")
    prompt = build_prompt(args.task, inner, sentinel, timeout_s, doc=doc, cwd=cwd)

    if args.dry_run:
        # ⚠ 绝不能在 dry-run 里 reset_sentinel：那会把上一轮的 attempts.jsonl /
        #   verdict.json / run.json 全删掉，而这些正是事后判「到底成功没」的唯一
        #   证据（2026-10-29 我自己就踩了：只想看一眼预算，把当天的现场清了）。
        print(prompt)
        print("\n--- sentinel dir:", sentinel, "(dry-run: 未清空)")
        print("--- inner:", inner, "timeout_s:", timeout_s)
        return 0

    sentinel = reset_sentinel(sentinel)

    # dsh needs a real key; the headless profile cannot resolve the
    # `refs:` block of ~/.dsh/.credentials.yaml by itself (MISSING_CREDENTIAL).
    env = dict(os.environ)
    if not env.get("DEEPSEEK_API_KEY"):
        key = read_credential_key()
        if not key:
            print(
                "[dsh_task] no DEEPSEEK_API_KEY in the environment and none found in "
                "~/.dsh/.credentials.yaml; the headless profile will fail with "
                "MISSING_CREDENTIAL.",
                file=sys.stderr,
                flush=True,
            )
            return BAD_USAGE
        env["DEEPSEEK_API_KEY"] = key
    # Sandbox mode.
    #
    # Was danger-full-access: workspace-write could not provision on this
    # workspace at all (SetNamedSecurityInfoW failed Win32 5). Root cause found
    # 2026-10-26: DSH's grantWrite() also writes an integrity LABEL (SACL), which
    # needs WRITE_OWNER - and neither `Modify` nor owner-implicit rights include
    # it. Granting TakeOwnership/ChangePermissions on the workspace root made the
    # label write succeed (rc=5 -> rc=0) and workspace-write now works.
    #
    # workspace-write also flips the approval policy from `never` back to `ask`,
    # i.e. an unattended agent can no longer act without approval. Prefer it.
    env.setdefault("DSH_PERMISSION_MODE", "workspace-write")
    # ★ 2026-11-06：把「哨兵在哪」也告诉沙箱里的子进程。
    #   `workspace-write` 只允许写会话工作区，而本任务的会话工作区是
    #   `D:\AI-workplace\发货`（用户要求会话出现在那儿）。若哨兵还留在 TEMU 下，
    #   agent 在沙箱里写 attempts.jsonl 会被拒 ⇒ 判「等于没执行」。
    env["DSH_SENTINEL_ROOT"] = sentinel_root
    # Tell notify_panel.cmd to stay quiet: we fire the hook ourselves, outside
    # the agent's job object (otherwise the publish is killed on session exit).
    env["DSH_AGENT_INNER"] = "1"

    # ★ 2026-12-05 固定会话：读本任务上轮存下的 session id，带着它跑。
    #   首轮文件不存在 ⇒ session_id="" ⇒ dsh 新建；从 --json 输出里抓新 id 落盘。
    #   之后每轮都恢复同一个会话（同一任务上下文连续，且不与别的任务串味）。
    session_id = _read_session_id(args.task, sentinel_root)
    print(f"[dsh_task] task={args.task} inner={inner} timeout={timeout_s}s"
          f" cwd={cwd or PROJ} session={'fixed:' + session_id if session_id else 'new'}",
          flush=True)
    started = time.time()
    dsh_rc, raw = run_agent(prompt, timeout_s, env,
                            prompt_file=os.path.join(sentinel, "prompt.txt"),
                            cwd=cwd, session_id=session_id)
    # ★ 固定会话失效自愈。三种都算「这个 id 用不了，换一个」：
    #   ① `session "..." does not exist` —— 会话目录被清 / DSH 换了工作区；
    #   ② `is already owned by an active write handle` —— 上一轮进程被强杀
    #      （超时 / Ctrl+C / Windows 杀树）后 DSH 内部的写句柄登记没注销，
    #      **文件本身没有锁**（实测可正常读写），但该 id 永远起不来。
    #      2026-12-06 实测：AutomationPanel-Refresh 连续 4 轮 rc=71，每轮 5~13 秒就退。
    #   ③ **恢复时的 TRANSPORT** —— 2026-12-07 实测：同一个会话带 `--session-id`
    #      第 2 轮必然 `{"code":"TRANSPORT","message":"Connection error."}`，
    #      且 step_end 的 usage 全 0（请求根本没发出去）；会话只有 50 KB 也一样。
    #      那是**该会话读不出来**，不是网络抖动 ⇒ 必须换新会话，同 id 重试没用。
    #      （首次新建会话时的 TRANSPORT 才是真网络抖动，走下面单独的重试分支。）
    #   ⇒ 都删掉旧 id、无 session 重跑一次，任务不丢。
    _transport = "TRANSPORT" in raw and "Connection error" in raw
    _sid_broken = session_id and (
        ("does not exist" in raw and "session-id" in raw)
        or ("already owned by an active write handle" in raw)
        or _transport
    )
    if _sid_broken:
        reason = ("恢复失败(TRANSPORT)" if _transport and not (
            "does not exist" in raw or "active write handle" in raw)
                  else "被占用" if "active write handle" in raw else "不存在")
        print(f"[dsh_task] 固定会话 {session_id} {reason} → 重建新会话后重跑", flush=True)
        try:
            os.remove(_session_id_file(args.task, sentinel_root))
        except OSError:
            pass
        dsh_rc, raw = run_agent(prompt, timeout_s, env,
                                prompt_file=os.path.join(sentinel, "prompt.txt"),
                                cwd=cwd, session_id="")

    # ★ 2026-12-07：**模型接口抖动不该把任务判死**。
    #   走到这里还没成功、且仍是 TRANSPORT ⇒ 这是**新建会话**时的真网络抖动
    #   （恢复失败那种已在上面换新会话了）。等 10 秒再试一次，仍失败才算失败。
    if dsh_rc != 0 and "TRANSPORT" in raw and "Connection error" in raw:
        print("[dsh_task] 模型接口连接抖动（TRANSPORT）→ 10s 后重试一次", flush=True)
        time.sleep(10)
        dsh_rc, raw = run_agent(prompt, timeout_s, env,
                                prompt_file=os.path.join(sentinel, "prompt.txt"),
                                cwd=cwd, session_id="")
    elapsed = round(time.time() - started, 1)

    # 首轮（或旧会话失效后重建）把新的 session id 落盘，供下一轮复用；
    # 复用轮则把 turn 数写回，供轮次上限判断（满了就换新会话）。
    got_sid = _session_id_from_events(raw)
    used_turn = _turn_from_events(raw)
    if got_sid and got_sid != session_id:
        _write_session_id(args.task, got_sid, sentinel_root, turns=used_turn)
        print(f"[dsh_task] 固定会话已保存：{got_sid}（turn={used_turn}，下一轮复用）", flush=True)
    elif session_id and used_turn:
        _write_session_id(args.task, session_id, sentinel_root, turns=used_turn)
        print(f"[dsh_task] 固定会话轮次：{used_turn}", flush=True)

    # ★ 2026-11-02：dsh 自己的输出必须落盘。
    #   当天 4 个任务 `turn=error` + `tools=[]`（agent 连容器都没进就退出了），
    #   但 `raw` 只进了内存，事后只能看到「agent 没写 verdict」——
    #   真正的原因（MISSING_CREDENTIAL / 429 / 沙箱起不来）一个字都没留下。
    _write_agent_output(sentinel, dsh_rc, elapsed, raw)

    attempts = read_attempts(sentinel)
    # ★ 2026-11-08 实测事故（TEMU-Fulfill-Daily 04:00 那轮）：
    #   任务的会话工作区是 `D:\AI-workplace\发货`，哨兵根因此被搬进那个工作区；
    #   但 agent 在沙箱里**自己调** `dsh_run.py` 时没继承 `DSH_SENTINEL_ROOT`，
    #   于是它按默认口径把 attempts.jsonl 写回了 `TEMU\_logs\dsh-sentinel\...`。
    #   结果：业务真的跑了 4 轮（最后一次 rc=42，0 单发出），这里读到的却是空目录
    #   ⇒ 判「等于没执行」rc=71 —— **真实退出码被丢掉，报出来的码是假的**。
    #   兜底：主目录为空时再看默认目录，且只认**本轮开始之后**写的记录
    #   （那个文件不会被 reset_sentinel 清，直接读会把上次的 rc 当成这次的）。
    if not attempts:
        _fb = os.path.join(PROJ, "_logs", "dsh-sentinel", os.path.basename(sentinel))
        if os.path.abspath(_fb) != os.path.abspath(sentinel):
            _fb_lat = [a for a in read_attempts(_fb) if _attempt_after(a, started)]
            if _fb_lat:
                attempts = _fb_lat
                print("[dsh_task] 主哨兵为空 → 回落到 %s（本轮 %d 条记录）"
                      % (_fb, len(_fb_lat)), flush=True)
    verdict = read_verdict(sentinel)
    if verdict is None and attempts:
        # verdict 也可能落在默认目录（同一个没继承环境变量的原因）
        _fb = os.path.join(PROJ, "_logs", "dsh-sentinel", os.path.basename(sentinel))
        if os.path.abspath(_fb) != os.path.abspath(sentinel):
            verdict = read_verdict(_fb)
    vissue = verdict_problem(sentinel) if verdict is None else ""
    events = summarize_events(raw)

    # ★★ 2026-12-11 补自愈缺口（真机：连续两天整链没发货）：
    #   上面那三种覆盖的都是「dsh 直接报错」。真正吃掉整天的还有两种**静默**失败：
    #     12-10 turn=2 → rc=124 TIMEOUT after 10740s and nothing was executed
    #     12-11 turn=3 → rc=71  tools=[] turn=error（恢复后立刻 429）
    #   共同特征：**复用**了固定会话，且本轮**一条 attempts 记录都没有**（等于没跑）。
    #   新会话（turn=1）从没出现这个现象（12-06/08/09 全成功）。
    #   ⇒ 判据：用的是固定会话 + 本轮没执行任何东西 + 还有时间 ⇒ 删 id、换新会话重跑。
    #   这一步放在 TIMEOUT 判定**之前**，否则会先返回 124 就再也没机会自愈。
    _no_work = not attempts
    if session_id and _no_work and dsh_rc != 0:
        _left = timeout_s - (time.time() - started)
        if _left > 300:      # 至少给新会话 5 分钟，否则别起个头又超时
            print(f"[dsh_task] 复用会话 {session_id} 本轮**什么都没执行**"
                  f"（dsh_rc={dsh_rc}）→ 判定该会话已坏，换新会话重跑", flush=True)
            try:
                os.remove(_session_id_file(args.task, sentinel_root))
            except OSError:
                pass
            dsh_rc, raw = run_agent(prompt, timeout_s, env,
                                    prompt_file=os.path.join(sentinel, "prompt.txt"),
                                    cwd=cwd, session_id="")
            elapsed = round(time.time() - started, 1)
            _write_agent_output(sentinel, dsh_rc, elapsed, raw)
            got_sid = _session_id_from_events(raw)
            used_turn = _turn_from_events(raw)
            if got_sid:
                _write_session_id(args.task, got_sid, sentinel_root, turns=used_turn)
                print(f"[dsh_task] 自愈后新会话已保存：{got_sid}（turn={used_turn}）",
                      flush=True)
            attempts = read_attempts(sentinel)
            if not attempts:
                _fb = os.path.join(PROJ, "_logs", "dsh-sentinel",
                                   os.path.basename(sentinel))
                if os.path.abspath(_fb) != os.path.abspath(sentinel):
                    attempts = [a for a in read_attempts(_fb) if _attempt_after(a, started)]
            verdict = read_verdict(sentinel)
            events = summarize_events(raw)

    if dsh_rc == TIMEOUT:
        # The agent ran out of time. Two very different situations hide here, and
        # conflating them is exactly what produced the 2026-10-29 false alarms:
        #
        #   a) it never ran anything          -> 124, honest "nothing happened"
        #   b) it DID run the business        -> the last attempt's rc IS the truth.
        #      `TEMU-BEL-Abnormal-Daily` finished all 82 orders with rc=0 at 09:05
        #      and was still reported "失败", because the kill happened first.
        #
        # So: never throw away a real attempt record just because the agent was
        # cut off. Report what the business actually did.
        if attempts:
            code, why = decide_timeout(attempts, verdict, vissue)
            note = f"agent 超时被终止（{elapsed}s），按最后一次真实执行记录判定"
            print(f"[dsh_task] TIMEOUT after {elapsed}s, using the sentinel instead", flush=True)
            print(f"[dsh_task] VERDICT rc={code} ({note}；{why})", flush=True)
            _write_run_json(args.task, inner, elapsed, dsh_rc, attempts, verdict, code, note, events)
            refresh_panel_if_needed(args.task)
            return code
        print(f"[dsh_task] TIMEOUT after {elapsed}s and nothing was executed", flush=True)
        _write_run_json(args.task, inner, elapsed, dsh_rc, attempts, verdict,
                        TIMEOUT, f"orchestrator timeout after {elapsed}s", events)
        refresh_panel_if_needed(args.task)
        return TIMEOUT

    code, why = decide(attempts, verdict, vissue)
    # ★ 2026-11-02：agent 根本没动（rc=70/71）时，把 dsh 自己的报错接上。
    #   否则面板只能显示「agent 没写 verdict」，等于没解释 —— 当天 4 个
    #   turn=error 的任务就是这样全都只说"没写 verdict"。
    if code in (NO_VERDICT, NO_ATTEMPT):
        hint = _agent_error_hint(raw)
        if hint:
            why = f"{why}；dsh 报错：{hint}"

    print(f"[dsh_task] dsh_rc={dsh_rc} elapsed={elapsed}s", flush=True)
    print(f"[dsh_task] attempts={len(attempts)} rcs={[a.get('rc') for a in attempts]}", flush=True)
    if verdict is not None:
        print(f"[dsh_task] verdict={json.dumps(verdict, ensure_ascii=False)}", flush=True)
    print(f"[dsh_task] tools={events['tools']} turn={events['turn_reason'] or '-'}", flush=True)
    if events["final"]:
        tail = events["final"].strip().replace("\n", " ")[:400]
        print(f"[dsh_task] agent_said={tail}", flush=True)
    print(f"[dsh_task] VERDICT rc={code} ({why})", flush=True)
    _write_run_json(args.task, inner, elapsed, dsh_rc, attempts, verdict, code, why, events)

    # Must run while the agent's job object is already gone (see the docstring):
    # a detached publisher spawned from inside the job would be killed.
    refresh_panel_if_needed(args.task)

    return code


if __name__ == "__main__":
    raise SystemExit(main())
