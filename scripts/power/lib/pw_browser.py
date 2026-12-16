# -*- coding: utf-8 -*-
"""lib/pw_browser.py — 帕沃尔专用 Chrome 的启动/复用（独立 profile）。

★ 2026-11-09 用户令：「把帕沃尔仓发货改成**有头**」
  ⇒ 脚本自己起的 Chrome **默认有窗口**（能人眼核步骤顺序）。
  要无头：`PW_HEADED=0`（无人值守 / 不想抢焦点时用）。
  前身是 2026-11-07 的口径「改成无头」——那天是为了无人值守跑通；
  现在反过来了，因为无头下点错、点在视口外、弹窗没等到全都看不出来。

为什么要独立 profile（不能挂紫鸟、也不能挂你的日常 Chrome profile）：
  · 紫鸟店铺窗口各店端口不同，帕沃尔是独立站点，不需要挂紫鸟；
  · 同一个 profile 不能被两个 Chrome 进程同时占用，
    用固定独立目录才能「起一次、后面复用」。

对外就三个函数：
    ensure(port=9333, log=print)   → 确保端口上有可用 page，返回 CdpPage
    ensure_logged_in(pg, log=print) → 已登录返回 True；没登录就用账密登录
    close(port=9333)                → 关掉自己起的那个实例（可选）

⚠ 无头模式踩过的坑（`PW_HEADED=0` 时仍要记）：
  1. `--headless=new` 必须配 `--remote-debugging-port` 才有 CDP；
  2. 新版 Chrome 要求 `--user-data-dir` **不能是默认目录**，否则直接拒绝起调试端口；
  3. 起完端口不是立刻可用，要轮询 `/json/version`；
  4. 无头下没有窗口焦点，`Input.insertText` 仍可用（pw_login 已验证），
     但**坐标点击前必须 `scrollIntoView`**，否则点在视口外静默无效。
     有头模式同样要 `scrollIntoView`（窗口可能被其他窗口遮住 / 页面滚到顶）。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from cdp_transport import CdpPage, create_target, http_targets  # noqa: E402

PORT = 9333
HOME = "https://www.powerwarehouse.net/"
HWC_URL = HOME + "hwc_shop.php?act=shop_order&pb=1&uselastfilter=1"

#: 独立 profile（gitignored；首次登录后 cookie 常驻）。
#: ★ 2026-11-13 用户令「五个店铺并行发货」⇒ **每个端口一个 profile**：
#:   同一个 `--user-data-dir` 不能被两个 Chrome 进程同时占用（第二个直接起不来调试端口），
#:   所以要按端口分目录。9333（默认端口）沿用老目录，避免迁移 cookie 要重新登录。
PROFILE = os.path.join(os.path.dirname(_HERE), "..", "..", "scripts", "pw_orders",
                       ".chrome-headless-profile")
_PROFILE = os.path.abspath(PROFILE)


def profile_dir(port: int = PORT) -> str:
    """端口 → 独立 profile 目录（9333 用老目录，其它端口各一份）。"""
    if int(port or PORT) == PORT:
        return _PROFILE
    return os.path.abspath("%s-%d" % (_PROFILE, int(port)))


def _chrome_exe() -> str:
    """找 Chrome / Edge 可执行文件（允许用 PW_CHROME 指定）。"""
    env = os.environ.get("PW_CHROME")
    if env and os.path.exists(env):
        return env
    for p in (r"C:\Program Files\Google\Chrome\Application\chrome.exe",
              r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
              os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
              r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"):
        if os.path.exists(p):
            return p
    return ""


def port_alive(port: int = PORT) -> bool:
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/json/version" % port,
                                    timeout=2) as r:
            return r.status == 200
    except Exception:  # noqa: BLE001
        return False


def _unattended() -> bool:
    """这次是不是**无人值守**跑的（定时任务 / DSH 子会话 / 没有真实控制台）？

    ★ WHY（2026-11-24 用户报「时不时弹出 about:blank 的 chrome，刚刚又弹出；不弹窗口」）：
      用户看到的是**有头** Chrome 被某个定时任务拉起来。默认值本来就是无头，
      但 `PW_HEADED=1`（人肉核对时会设）留在环境里、或者跑了有头分支，就会弹窗。
      无人值守时**弹窗没有任何好处**：没人看、还抢焦点。
      ⇒ 只要满足下面任一条，就**强制无头**，忽略 `PW_HEADED`：
        · `PW_UNATTENDED=1`（定时任务/包装脚本显式声明）
        · 进程没有控制台窗口（wscript/cmd 隐藏启动、DSH 子进程都是这种）
    判据用 `GetConsoleWindow()`：有真实控制台的返回值非 0。
    """
    import os as _os
    if str(_os.environ.get("PW_UNATTENDED") or "").strip().lower() in ("1", "true", "yes"):
        return True
    if _os.name != "nt":
        return False
    try:
        import ctypes
        return ctypes.windll.kernel32.GetConsoleWindow() == 0
    except Exception:  # noqa: BLE001 - 判不了就当"有人值守"，保持原行为
        return False


def launch(port: int = PORT, log=print) -> bool:
    """起 Chrome（**每端口一份独立 profile**；默认**无头**，`PW_HEADED=1` 才有头）。

    ★ 2026-11-13 用户令：「五个店铺的帕沃尔发货改成**无头**，并且**并行**（不是串行）」
      ⇒ ① 默认翻成无头（之前 11-09 为了人眼核步骤临时改的有头）；
         ② profile 按端口隔离（见 `profile_dir`），否则第二个店起不来；
         ③ 无头下所有坐标点击前必须 `scrollIntoView`（`pw_hwc_flow` 已统一处理），
            失败要留截图 —— 无头出错时没有窗口可看。

    ★ 2026-11-24 用户报「时不时弹出 chrome 窗口」⇒ 无人值守（定时任务 / 无控制台）
      **强制无头**，即使 `PW_HEADED=1` 也不弹窗（见 `_unattended`）。
      人肉核对要窗口时，请在**有控制台的终端**里手动跑。

    `PW_HEADED=1` 仍可回有头（人肉核对时用）。
    """
    headed = str(os.environ.get("PW_HEADED") or "0").strip().lower() in ("1", "true", "yes")
    if headed and _unattended():
        log("   [无头] 无人值守运行（定时任务/无控制台）→ 忽略 PW_HEADED=1，强制无头不弹窗")
        headed = False
    tag = "有头" if headed else "无头"
    prof = profile_dir(port)
    if port_alive(port):
        if headed and _headless_on(port):
            log("   [%s] 端口 %d 上是**无头**实例 → 关掉重开有头" % (tag, port))
            close(port, log=log)
            for _ in range(20):
                if not port_alive(port):
                    break
                time.sleep(0.5)
        elif not headed and not _headless_on(port):
            log("   [%s] 端口 %d 上是**有头**实例 → 关掉重开无头" % (tag, port))
            close(port, log=log)
            for _ in range(20):
                if not port_alive(port):
                    break
                time.sleep(0.5)
        else:
            log("   [%s] 端口 %d 已有实例，复用（profile=%s）"
                % (tag, port, os.path.basename(prof)))
            return True
    exe = _chrome_exe()
    if not exe:
        log("   [%s] [FAIL] 找不到 chrome.exe（可用 PW_CHROME 指定路径）" % tag)
        return False
    os.makedirs(prof, exist_ok=True)
    # ★ 2026-11-09 用户令「帕沃尔仓发货改成有头」：默认起**有头**窗口，
    #   便于人眼核步骤顺序（无头下点错/空点看不出来）。
    #   要回到无头：`PW_HEADED=0`（定时任务无人值守时可这么设）。
    args = [
        exe,
    ]
    if not headed:
        args.append("--headless=new")
    args += [
        "--remote-debugging-port=%d" % port,
        "--user-data-dir=%s" % prof,
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-gpu",
        "--disable-background-timer-throttling",
        "--disable-renderer-backgrounding",
        "--window-size=1440,900",
        "about:blank",
    ]
    log("   [%s] 启动 %s（port %d）" % (tag, os.path.basename(exe), port))
    try:
        subprocess.Popen(args, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, close_fds=True)
    except Exception as e:  # noqa: BLE001
        log("   [%s] [FAIL] 启动失败：%s" % (tag, str(e)[:160]))
        return False
    for _ in range(30):
        time.sleep(0.5)
        if port_alive(port):
            log("   [%s] 端口 %d 就绪" % (tag, port))
            return True
    log("   [%s] [FAIL] 15s 内端口没起来" % tag)
    return False


def _headless_on(port: int = PORT) -> bool:
    """端口上的 Chrome **主进程**是不是无头实例。

    ⚠ 只认主进程（命令行里没有 `--type=`）：
      renderer / gpu 子进程也会带 `--remote-debugging-port` 之外的 profile 参数，
      但它们**不带** `--headless=new`，所以原实现「取第一个匹配」一旦先命中
      子进程，就会把无头实例误判成有头，进而跳过「关掉重开」这一步
      （2026-11-09 实测：窗口已经是无头，这里却返回 False）。
    """
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" | "
             "Where-Object { $_.CommandLine -like '*remote-debugging-port=%d*' "
             "-and $_.CommandLine -notlike '*--type=*' } | "
             "Select-Object -First 1 -ExpandProperty CommandLine" % port],
            capture_output=True, text=True, timeout=20)
        return "--headless" in (out.stdout or "")
    except Exception:  # noqa: BLE001
        return False


def ensure(port: int = PORT, url: str = HWC_URL, log=print):
    """确保有实例 + 一个可用 page，返回 (CdpPage, 是否本函数新起的 page)。

    实例模式由 `launch()` 决定：**默认有头**，`PW_HEADED=0` 才无头。
    """
    if not launch(port, log=log):
        return None, False
    ts = [t for t in http_targets(port) if t.get("type") == "page"
          and "powerwarehouse" in (t.get("url") or "")]
    if ts:
        return CdpPage(port, ts[0]), False
    # 没有帕沃尔页 ⇒ 自己开一个（原生 CDP createTarget，不抢前台）
    try:
        ts = [t for t in http_targets(port) if t.get("type") == "page"]
        if ts:
            pg = CdpPage(port, ts[0])
            pg.goto(url)
            time.sleep(5)
            return pg, True
        tid = create_target(port, url, background=True)
        deadline = time.time() + 12
        while time.time() < deadline:
            for t in http_targets(port):
                if (t.get("id") or t.get("targetId")) == tid:
                    return CdpPage(port, t), True
            time.sleep(0.3)
        log("   [PW] [FAIL] 新开页没出现（tid=%s）" % tid)
    except Exception as e:  # noqa: BLE001
        log("   [PW] [FAIL] 开页异常：%s" % str(e)[:160])
    return None, False


def is_logged_in(pg) -> bool:
    """登录判定：URL 不在 login.php，且页面里没有登录表单。

    ★★ 2026-12-16 修（真机：9334 实例登录失效 → 四家 SHEIN 店整批失败）：
      原来只看「有没有登录」，**不看登录的是哪个账号**。
      但帕沃尔一个账号只看得到自己的单：浏览器登成过期的 **豪4** 时
      `is_logged_in` 仍回 True → 不再自动登录 → 查询恒 `cnt:0` → 整链软失败。
      ⇒ 现在额外要求页面上的登录账号 == 应登录账号（`resolve_account()[0]`，豪2）。
        不是就判未登录，逼 `ensure_logged_in` 重新登录。
    """
    try:
        if "login.php" in (pg.url or ""):
            return False
        got = pg.evaluate(
            "() => !!document.querySelector('input[name=username]')")
        if got:
            return False
        try:
            import pw_session as _S  # noqa: PLC0415
            need_user = str(_S.resolve_account()[0] or "")
        except Exception:  # noqa: BLE001
            return True                   # 拿不到期望账号 → 不额外拦
        if not need_user:
            return True
        who = pg.evaluate(
            "() => { const t=(document.body.innerText||'')"
            ".replace(/\\s+/g,' '); const m=t.match(/您好[，,]?\\s*([^\\s(（]{1,24})/);"
            " return m ? m[1] : ''; }")
        who = str(who or "").strip()
        return (not who) or (who == need_user)
    except Exception:  # noqa: BLE001
        return False


def ensure_logged_in(pg, log=print) -> bool:
    """没登录就用账号密码自动登录（复用 pw_login_9333 的实机逻辑）。"""
    if is_logged_in(pg):
        return True
    acc = os.path.join(os.path.dirname(_HERE), "..", "pw_orders", "pw_account.local.json")
    acc = os.path.abspath(acc)
    if not os.path.exists(acc):
        log("   [登录] [FAIL] 没有凭据文件 %s" % acc)
        return False
    # ★★ 2026-12-16 根因修复（真机：9334 SHEIN 组实例登录失效 → 4 店 sha 全部登录失败）：
    #   `pw_account.local.json` 顶层是 **博盈通豪4**，但**密码已失效**（HTTP 实测 login 失败）；
    #   有效账号在 `accounts["14450"] = 博盈通豪2`（实测 login OK）。
    #   HTTP 版 `pw_session.PW` 有 `resolve_account(force_14450=True)` 会自动切到豪2，
    #   而这里**直接读顶层** ⇒ 浏览器自动登录永远用坏掉的豪4，20 次轮询也停在登录页。
    #   ⇒ 复用同一个 `resolve_account`（库存/发货都只认豪2），账号文件只维护一处。
    try:
        import pw_session as _S  # noqa: PLC0415
        user, pwd = _S.resolve_account()
    except Exception as ex:  # noqa: BLE001
        log("   [登录] resolve_account 失败（%s）→ 回落文件顶层账号" % str(ex)[:80])
        d = json.load(open(acc, encoding="utf-8"))
        user, pwd = d["user"], d["password"]
    log("   [登录] 未登录 → 自动登录（%s）" % user)
    # ★★ 2026-12-16：浏览器可能**还挂在错的账号**（豪4）上。此时 `goto(login.php)`
    #   会被已登录的 cookie 弹回 user.php ⇒ 页面上根本没有用户名/密码输入框
    #   （实测 `账号/密码没写进输入框：{'len': 0}`）。
    #   ⇒ 先按「安全退出」清掉该会话，再进登录页。
    #   ⚠ 这里不能调 `is_logged_in()` —— 它对「账号不对」也返回 False。
    #     要看的是「页面上还挂着已登录的用户中心」：URL 不是 login.php 且有退出链接。
    try:
        _u = pg.url or ""
        if "login.php" not in _u:
            pg.goto("https://www.powerwarehouse.net/login.php?act=logout")
            time.sleep(2)
            pg.goto("https://www.powerwarehouse.net/login.php?act=login&lan=")
            time.sleep(3)
    except Exception:  # noqa: BLE001
        pass
    pg.goto("https://www.powerwarehouse.net/login.php?act=login&lan=")
    time.sleep(4)
    cdp = pg.cdp_session()
    pg.evaluate("() => { const e=document.querySelector('input[name=username]');"
                " if(e){e.focus();e.select();} return 1; }")
    cdp.send("Input.insertText", {"text": user})
    time.sleep(0.3)
    pg.evaluate("() => { const e=document.querySelector('input[name=password]');"
                " if(e){e.focus();e.select();} return 1; }")
    cdp.send("Input.insertText", {"text": pwd})
    time.sleep(0.3)
    got = pg.evaluate("() => { const u=document.querySelector('input[name=username]');"
                      " const p=document.querySelector('input[name=password]');"
                      " return {user:(u||{}).value, len:((p||{}).value||'').length}; }")
    if (got or {}).get("user") != user or not (got or {}).get("len"):
        log("   [登录] [FAIL] 账号/密码没写进输入框：%s" % got)
        return False
    # ★ 踩过的坑：鼠标点「立即登录」不触发提交，Enter 也无效；只有 JS click() 有效。
    pg.evaluate(r"""() => {
      const vis = e => { const r = e.getBoundingClientRect(); return r.width > 0; };
      const el = [...document.querySelectorAll('button,input[type=submit]')].filter(vis)
        .find(e => /立即登录|登录|登陆/.test((e.value||e.innerText||'').replace(/\s+/g,'')));
      (el || document.querySelector('button')).click();
      return 1;
    }""")
    for _ in range(20):
        time.sleep(1.5)
        if "login.php" not in (pg.url or ""):
            log("   [登录] ✅ 成功：%s" % (pg.url or "")[:90])
            return True
    log("   [登录] [FAIL] 20 次轮询后仍停在登录页")
    return False


def _pids_on_port(port: int = PORT) -> list:
    """找占用这个调试端口的 Chrome **主进程** PID 列表（按命令行筛）。

    为什么不用 `taskkill /FI "COMMANDLINE eq ..."`：taskkill 的过滤器**不支持
    通配**（`eq *--headless=new*` 会报 `ERROR: The search filter cannot be
    recognized.`），2026-11-09 实测原实现等于什么都没杀，
    旧的无头实例一直占着 9333，新模式根本起不来还被判定成「已有实例，复用」。
    """
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" | "
             "Where-Object { $_.CommandLine -like '*remote-debugging-port=%d*' "
             "-and $_.CommandLine -notlike '*--type=*' } | "
             "ForEach-Object { $_.ProcessId }" % port],
            capture_output=True, text=True, timeout=20)
    except Exception:  # noqa: BLE001
        return []
    pids = []
    for line in (out.stdout or "").splitlines():
        s = line.strip()
        if s.isdigit():
            pids.append(int(s))
    return pids


def close(port: int = PORT, log=print) -> None:
    """关掉占用这个端口的 Chrome 实例（整个进程树）。

    2026-11-26 用户令：「用完即关，不要一直开着占内存」——
    定时任务跑完必须调这个（`close_if_started()` 是配套的记账版本）。
    """
    pids = _pids_on_port(port)
    if not pids:
        log("   [关闭] 端口 %d 上没有 Chrome 主进程" % port)
        return
    for pid in pids:
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                           capture_output=True, text=True, timeout=20)
        except Exception:  # noqa: BLE001
            pass
    log("   [关闭] 已结束端口 %d 上的 Chrome 主进程 %s" % (port, pids))


# ---------------------------------------------------------------- 用完即关
#
# ★ 2026-11-26 用户令：「检查出会开无头 chrome 的任务，加一个要求：用完即关，
#   不要一直开着占内存」。
#
# 为什么要记账而不是无脑关：`launch()` 会**复用**端口上已有的实例（省掉重新登录）。
# 如果任务结束时一律 `close()`，就会把**用户自己开着核对的窗口**、
# 或**同一批并行任务里别的进程起的实例**一起杀掉 —— 那是 ziniao-tab-safety
# 反复强调的红线。所以只关「本次进程亲手起的那个」。
#
# 用法（每个会开 chrome 的入口在 main() 里包一层）：
#
#     from lib import pw_browser
#     with pw_browser.ephemeral(port) as opened:
#         pg, _ = pw_browser.ensure(port)
#         ...
#     # 出块即关（异常/超时/Ctrl+C 也会关）
#
# 或手动：`ensure(port)` 之后 `close_if_started(port)`。
# 开关：`PW_KEEP_CHROME=1` 可临时保留实例（人肉调试时用）。

_STARTED_BY_US: dict = {}


def _keep_chrome() -> bool:
    """人肉调试时想留着实例看现场：设 PW_KEEP_CHROME=1。"""
    return str(os.environ.get("PW_KEEP_CHROME") or "").strip().lower() in ("1", "true", "yes")


def ensure_tracked(port: int = PORT, url: str = HWC_URL, log=print):
    """和 `ensure()` 一样，但记下「这个实例是不是我起的」。

    起之前端口是死的 ⇒ 记进 `_STARTED_BY_US`，`close_if_started()` 才会关它。
    端口本来就有活实例 ⇒ 只复用、不记账，结束时也不会被关掉。
    """
    was_alive = port_alive(port)
    pg, new_page = ensure(port, url=url, log=log)
    if pg is not None and not was_alive:
        _STARTED_BY_US[int(port)] = True
    return pg, new_page


def close_if_started(port: int = PORT, log=print) -> bool:
    """只关「本进程亲手起的」实例。返回是否真的执行了关闭。

    出块即关：异常、超时、Ctrl+C（KeyboardInterrupt）都会走到这里，
    所以不会因为任务半路挂掉就把无头 chrome 留在后台吃内存。
    """
    key = int(port)
    if not _STARTED_BY_US.pop(key, False):
        return False
    if _keep_chrome():
        log("   [关闭] PW_KEEP_CHROME=1 → 保留端口 %d 的实例（调试用）" % key)
        return False
    close(key, log=log)
    return True


class ephemeral:
    """`with pw_browser.ephemeral(port):` —— 出块自动关掉本次起的实例。"""

    def __init__(self, port: int = PORT, log=print):
        self.port = int(port)
        self.log = log

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            self.close()
        except Exception:  # noqa: BLE001 - 关闭失败绝不能盖掉真正的业务异常
            pass
        return False

    def close(self) -> bool:
        return close_if_started(self.port, log=self.log)


def sweep_orphans(max_idle_minutes: int = 30, log=print) -> list:
    """兜底清扫：关掉**无人认领**的无头 chrome（防漏关导致一直占内存）。

    判据（三条同时满足才杀）：
      ① 主进程带 `--headless`；
      ② 用的是本仓库的临时 profile（`.chrome-headless-profile*`）；
      ③ 端口上没有活的调试端口响应（= 没人连着它）
         或 已经空闲超过 `max_idle_minutes`。
    绝不碰用户自己的 Chrome（`Google\\Chrome\\User Data`）。

    返回被关掉的 PID 列表。供 `watch_tasks.py` / 各任务收尾调用。
    """
    import time as _t
    killed = []
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" | "
             "Where-Object { $_.CommandLine -like '*--headless*' "
             "-and $_.CommandLine -like '*.chrome-headless-profile*' "
             "-and $_.CommandLine -notlike '*--type=*' } | "
             "ForEach-Object { $_.ProcessId.ToString() + '|' + $_.CommandLine }"],
            capture_output=True, text=True, timeout=25)
    except Exception:  # noqa: BLE001
        return killed
    now = _t.time()
    for line in (out.stdout or "").splitlines():
        if "|" not in line:
            continue
        pid_s, cmd = line.split("|", 1)
        pid_s = pid_s.strip()
        if not pid_s.isdigit():
            continue
        pid = int(pid_s)
        port = None
        if "--remote-debugging-port=" in cmd:
            try:
                port = int(cmd.split("--remote-debugging-port=")[1].split()[0].strip('"\''))
            except Exception:  # noqa: BLE001
                port = None
        alive = port_alive(port) if port else False
        if alive:
            # 端口还活着，只有当它挂了超过 max_idle_minutes 才视为僵尸
            try:
                p = subprocess.run(
                    ["powershell", "-NoProfile", "-Command",
                     "(Get-Process -Id %d -ErrorAction SilentlyContinue).StartTime" % pid],
                    capture_output=True, text=True, timeout=15)
                import datetime as _dt
                started = _dt.datetime.strptime((p.stdout or "").strip()[:19],
                                                "%Y/%m/%d %H:%M:%S").timestamp()
                if (now - started) / 60 < max_idle_minutes:
                    continue
            except Exception:  # noqa: BLE001
                continue
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                           capture_output=True, text=True, timeout=20)
            killed.append(pid)
        except Exception:  # noqa: BLE001
            pass
    if killed:
        log("   [清扫] 关掉无头 chrome 孤儿进程 %s" % killed)
    return killed


def clean_profile(log=print) -> None:
    """profile 坏了（起不来/一直未登录）时清空重来。调用前必须先 close()。"""
    try:
        shutil.rmtree(_PROFILE, ignore_errors=True)
        log("   [PW] 已清空 profile：%s" % _PROFILE)
    except Exception as e:  # noqa: BLE001
        log("   [PW] 清 profile 失败：%s" % str(e)[:120])
