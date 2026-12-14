# -*- coding: utf-8 -*-
"""发布 TEMU 运营后台（Vue3 管理端）到 Cloudflare Pages。

与老的 publish_cf.py（发布单文件 HTML 看板）并存：
  - publish_cf.py    -> data/temu_dashboard.html（旧看板，仍在跑）
  - publish_admin.py -> temu-admin/dist（本 Vue 管理后台）

流程：
  1. build_api_data.py 刷新 public/data/*.json（静态数据层）
  2. pnpm build-only 产出 dist
  3. 往 dist/index.html 注入访问密码门禁（面板含店铺货号/库存/申报价，不能裸奔）
  4. wrangler pages deploy 上传

用法：
  python publish_admin.py --build                  # 构建 + 上传到预览分支（不动线上）
  python publish_admin.py --build --production     # 构建 + 上传到生产（会覆盖现有站点）
  python publish_admin.py --build-only             # 只本地构建，不发布
  python publish_admin.py --url-only               # 只打印默认地址

环境变量：
  DASH_PASSWORD    访问密码（必填；留空则拒绝发布，避免裸奔）
  CF_PROJECT_NAME  Pages 项目名（默认 temu-dashboard；线上同时挂在
                   temu-dashboard.pages.dev 与 temu-dashboard-bjb.pages.dev）
  CF_PREVIEW_BRANCH 预览分支名（默认 admin-preview）
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(r"D:\AI-workplace\TEMU")
ADMIN = ROOT / "temu-admin"

#: 发布互斥锁（见 main() 里的说明）。scripts/ 下的 panel_refresh.py 是锁的单一实现。
sys.path.insert(0, str(ROOT / "scripts"))
import panel_refresh  # noqa: E402
DIST = ADMIN / "dist"
INDEX = DIST / "index.html"
DATA_SCRIPT = ROOT / "scripts" / "bel_goods" / "build_api_data.py"
AUTO_SCRIPT = ROOT / "scripts" / "bel_goods" / "build_automation_data.py"
STOCK_SCRIPT = ROOT / "scripts" / "bel_goods" / "build_presale_data.py"

#: `--build` 时 `presale.json` 比这新就**不再抓**（不去抢紫鸟窗口）。单位：分钟。
#: WHY：这一抓要逐店占窗口，被别的窗口任务挡住时会干等到 900s 上限甚至被 Ctrl+C 打死，
#: 整轮发布白费（2026-11-19 两次实测）。而 goods-onsale / presale-notify 都会刷新它，
#: 常态下它本来就比 60 分钟新 —— 拿 90 分钟当界，既不挡"真需要重抓"的情况，
#: 又不会为了 1 小时的账单再去排队抢窗口。
PRESALE_REUSE_MINUTES = 90
GOODS_SCRIPT = ROOT / "scripts" / "goods" / "build_goods_data.py"
RESTOCK_SCRIPT = ROOT / "scripts" / "goods" / "enrich_restock.py"
#: 滞销库存（产品-库存 → 滞销库存）。从飞书读表导出 stale-stock.json。
STALE_SCRIPT = ROOT / "scripts" / "goods" / "build_stale_stock_data.py"
#: 产品手册（产品-库存 → 产品手册）。从 D:\together\产品手册.xlsx 导出
#: product-manual.json + public/manual-img/*.webp；源表不存在就跳过（不阻断发布）。
MANUAL_SCRIPT = ROOT / "scripts" / "goods" / "build_product_manual.py"
#: 产品手册「成本」列加密器（2026-11-07）。本机明文源 → AES-GCM 密文。
#: 明文源只在维护成本的这台机器上，clone 的机器没有 → 保留已有密文、不阻断发布。
COST_SCRIPT = ROOT / "scripts" / "goods" / "encrypt_product_costs.mjs"
COST_LOCAL_SRC = ROOT / "scripts" / "goods" / "_local" / "product_manual_costs.json"
#: TEMU 供货价 / 回报率注入器。**必须在 build_goods_data 之后跑** ——
#: 那一步会整体重写 goods.json，先注入的字段会被冲掉（2026-11-02 实测）。
PRICING_SCRIPT = ROOT / "scripts" / "goods" / "add_temu_pricing.py"
#: 修改库存·预售面板（public/data/presale-watch.json）。台账 data/presale-ledger.json
#: 决定「预售中 / 已过预售」，每次发布前重算一次状态（2026-11-10 用户要求面板随发布自动更新）。
PRESALE_WATCH_SCRIPT = ROOT / "scripts" / "goods" / "build_presale_watch.py"

CF_PROJECT = os.environ.get("CF_PROJECT_NAME", "temu-dashboard")
PREVIEW_BRANCH = os.environ.get("CF_PREVIEW_BRANCH", "admin-preview")

GREEN, RED, DIM = "\033[32m", "\033[31m", "\033[2m"
RESET = "\033[0m"


def step(msg: str) -> None:
    print(f"{DIM}->{RESET} {msg}", flush=True)


def ok(msg: str) -> None:
    print(f"{GREEN}[OK]{RESET} {msg}", flush=True)


def bad(msg: str) -> None:
    print(f"{RED}[FAIL]{RESET} {msg}", flush=True)


def run(cmd, cwd=None, env=None, timeout=900):
    """跑子进程并**保证 timeout 真的生效**。

    ★ 2026-12-14 治本（用户：「找出本质问题并修复」）：
      原来是 `subprocess.run(capture_output=True, timeout=900)`。2026-12-14 06:00
      流量加速周更在发布阶段报
      `Command '[...build_presale_data.py]' timed out after 900 seconds`，
      整轮 06:00→07:10 白跑、rc=2 告警。
      而 `build_presale_data.py` 会驱动紫鸟/CDP —— 孙进程继承了**管道写端**，
      `communicate()` 永远等不到 EOF，`timeout` 到期后 run 只 kill 直接子进程，
      孙进程还握着写端 ⇒ 白白耗满 900 秒。
      这与 2026-12-13 在 `auth_guard.ensure_auth` 修掉的是**同一个 Windows 陷阱**，
      只是这里更通用（所有 build_data 子步骤都走它）。

      修法同 auth_guard：① stdout/stderr 重定向到临时文件（无句柄可继承）；
      ② Popen + 轮询 poll()，超时 taskkill /T /F 杀整棵树。

    返回一个带 `returncode` / `stdout` / `stderr` 的对象，调用方无需改动。
    """
    import tempfile  # noqa: PLC0415

    kw = {}
    if os.name == "nt":
        kw["creationflags"] = 0x08000000 | 0x00000200   # CREATE_NO_WINDOW | NEW_PROCESS_GROUP

    fout = tempfile.TemporaryFile()
    ferr = tempfile.TemporaryFile()
    try:
        p = subprocess.Popen(cmd, cwd=(cwd or None), env=env,
                             stdout=fout, stderr=ferr, stdin=subprocess.DEVNULL, **kw)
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
        return _CompletedProcess(
            cmd, rc,
            fout.read().decode("utf-8", "replace"),
            ferr.read().decode("utf-8", "replace"))
    finally:
        for f in (fout, ferr):
            try:
                f.close()
            except Exception:  # noqa: BLE001
                pass


class _CompletedProcess:
    """`subprocess.CompletedProcess` 的最小替身（只有调用方用到的三个字段）。"""

    def __init__(self, args, returncode, stdout, stderr):
        self.args = args
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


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


def node_exe() -> str:
    p = shutil.which("node")
    if p:
        return p
    cand = Path.home() / ".dsh" / "dsh-runtimes" / "dsh-primary-runtime" / "dependencies" / "node" / "bin" / "node.exe"
    if cand.exists():
        return str(cand)
    raise RuntimeError("未找到 node")


def pnpm_entry() -> Path:
    """pnpm 的真实 js 入口。

    Windows 上 pnpm 是 .cmd 包装，Python 不能直接 spawn，必须找到底层 .cjs/.js。
    优先 corepack 安装目录（本项目用 corepack 启用的 pnpm）。
    """
    # corepack 安装的 pnpm：%LOCALAPPDATA%\node\corepack\v1\pnpm\<ver>\bin\pnpm.cjs
    corepack_root = Path(os.environ.get("LOCALAPPDATA", "")) / "node" / "corepack" / "v1" / "pnpm"
    if corepack_root.exists():
        hits = sorted(corepack_root.glob("*/bin/pnpm.cjs"),
                      key=lambda p: p.stat().st_mtime, reverse=True)
        if hits:
            return hits[0]

    for c in [
        Path(os.environ.get("APPDATA", "")) / "npm" / "node_modules" / "pnpm" / "bin" / "pnpm.cjs",
        Path(os.environ.get("LOCALAPPDATA", "")) / "pnpm" / "pnpm.cjs",
    ]:
        if c.exists():
            return c

    # 兜底：从 .cmd shim 里正则抠出真实 js 路径
    shim = Path(os.environ.get("APPDATA", "")) / "npm" / "pnpm.cmd"
    if shim.exists():
        txt = shim.read_text(encoding="utf-8", errors="replace")
        for m in re.finditer(r'"([^"]*pnpm[^"]*\.(?:cjs|js))"', txt):
            cand = Path(m.group(1))
            if cand.exists():
                return cand
    raise RuntimeError("未找到 pnpm，请先 corepack enable --install-directory %APPDATA%\\npm")


def npx_entry() -> Path:
    p = shutil.which("npx")
    if p and p.lower().endswith(".cmd"):
        txt = Path(p).read_text(encoding="utf-8", errors="replace")
        m = re.search(r'"([^"]*npx[^"]*\.js)"', txt)
        if m and Path(m.group(1)).exists():
            return Path(m.group(1))
    for c in [
        Path(os.environ.get("APPDATA", "")) / "npm/node_modules/npm/bin/npx-cli.js",
        Path(r"C:\Program Files\nodejs\node_modules\npm\bin\npx-cli.js"),
    ]:
        if c.exists():
            return c
    raise RuntimeError("未找到 npx-cli.js")


CF_ACCOUNT_ID = os.environ.get("CF_ACCOUNT_ID", "91c4d2f7d1b53f4465e6e442ce5f7481")


def cf_token() -> str:
    """取 Cloudflare API Token。

    优先用进程环境变量；没有就读**用户级**持久化变量
    （本机已把 token 存到用户环境，wrangler login 的 OAuth 会因为它而拒绝交互登录，
    所以这里直接复用同一个 token）。
    """
    tok = os.environ.get("CLOUDFLARE_API_TOKEN", "")
    if tok:
        return tok
    try:
        import winreg  # noqa: PLC0415
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            return winreg.QueryValueEx(k, "CLOUDFLARE_API_TOKEN")[0]
    except Exception:  # noqa: BLE001
        return ""


def dash_password() -> str:
    """取面板访问密码 `DASH_PASSWORD`（进程环境 → **用户级持久化变量**）。

    ⚠ 2026-10-29 事故（TEMU流量加速周更 周四 06:00 报 rc=6「发布失败」）：
      本函数以前只有 `os.environ.get("DASH_PASSWORD")`，**没有用户级回退**。
      而无人值守跑起来的环境，进程里根本没有这个变量：
        · DSH headless 会话（dsh_task.py）只透传自己那几个 env；
        · 计划任务 / wscript 隐藏窗口也不保证有用户变量。
      ⇒ `publish_admin` 直接判「未设置 DASH_PASSWORD」返回 3 ⇒ 发布失败。

      更阴的是**同一台机器上别的发布路径都有回退**，所以这个缺陷只在
      「直接调 publish_admin 的那条路」上暴露：
        · panel_refresh.py       —— powershell 读 User 环境  ✅
        · refresh_today_sales.py —— winreg 读 User 环境      ✅
        · run_panel_refresh.cmd  —— for /f + powershell      ✅
        · run_flux_weekly.py → 直接调 publish_admin.py       ❌ 本次踩到

      回退放在这里（所有发布路径的**唯一出口**）而不是逐个入口补：
      以后新增任何发布路径都自动带上，不会再出现"某条路忘了捞密码"。
    """
    pw = os.environ.get("DASH_PASSWORD", "")
    if pw:
        return pw
    try:
        import winreg  # noqa: PLC0415
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            return str(winreg.QueryValueEx(k, "DASH_PASSWORD")[0] or "")
    except Exception:  # noqa: BLE001
        return ""


def wrangler(args, timeout=900):
    env = dict(os.environ)
    env["CI"] = "true"
    env["npm_config_yes"] = "true"
    # 代理：Cloudflare 在境外 → net_route 会给 7897。
    # 以前这里直接继承环境变量，而进程环境里的 HTTP(S)_PROXY 是**已废弃的 10808**。
    try:
        root = str(Path(__file__).resolve().parents[1])
        if root not in sys.path:
            sys.path.insert(0, root)
        import net_route                                  # noqa: PLC0415
        env = net_route.env_for_host("https://api.cloudflare.com/", env)
    except Exception:                                     # noqa: BLE001
        pass
    tok = cf_token()
    if tok:
        env["CLOUDFLARE_API_TOKEN"] = tok
        env["CLOUDFLARE_ACCOUNT_ID"] = CF_ACCOUNT_ID
    home = str(Path.home())
    env["HOME"] = home
    env["USERPROFILE"] = home
    env["XDG_CONFIG_HOME"] = str(Path(home) / "AppData" / "Roaming" / "xdg.config")
    env["XDG_CACHE_HOME"] = str(Path(home) / ".wrangler-cache")
    env["XDG_DATA_HOME"] = str(Path(home) / ".wrangler-data")
    cmd = [node_exe(), str(npx_entry()), "--yes", "wrangler@latest", *args]
    return run(cmd, cwd=home, env=env, timeout=timeout)


# ---------------------------------------------------------------- 密码门禁
GATE = """
<style>
#gate{position:fixed;inset:0;background:#0f1115;z-index:99999;
display:flex;align-items:center;justify-content:center;font-family:system-ui}
#gate .box{background:#171a21;border:1px solid #272c36;border-radius:10px;
padding:28px 32px;width:340px;text-align:center}
#gate h3{margin:0 0 6px;color:#e6e8ec;font-size:17px}
#gate p{margin:0 0 16px;color:#6f7682;font-size:12px}
#gate input{width:100%;box-sizing:border-box;padding:9px 11px;border-radius:6px;
border:1px solid #272c36;background:#0f1115;color:#e6e8ec;font-size:14px;outline:none}
#gate input:focus{border-color:#599ce7}
#gate button{width:100%;margin-top:12px;padding:9px;border:0;border-radius:6px;
background:#599ce7;color:#0f1115;font-size:14px;font-weight:600;cursor:pointer}
#gate .err{color:#e05561;font-size:12px;margin-top:10px;min-height:16px}
</style>
<!--gate:begin-->
<div id="gate"><div class="box">
  <h3>TEMU 运营后台</h3>
  <p>请输入访问密码</p>
  <input id="gp" type="password" placeholder="密码密码" autocomplete="current-password">
  <button id="gb">进入进入</button>
  <div class="err" id="ge"></div>
</div></div>
<script>
(function(){
  var KEY=__PW_KEY__, want=__PW_VAL__;
  // 密码指纹：改密码后老的"已登录"标记自动失效（不然换了密码老设备照样进）
  function sig(s){var x=5381,i=0;for(;i<s.length;i++){x=((x<<5)+x+s.charCodeAt(i))|0;}
                  return (x>>>0).toString(36)+'.'+s.length;}
  var SIG=sig(want);
  // ★ 2026-11-23：cookie 里的值用 **encodeURIComponent** 编码后比对。
  //   指纹形如 `1o3q6o5.9`（字母数字加点），正常情况不受影响；但一旦指纹里
  //   出现浏览器会转义的字符，读回来的 cookie 与写入值对不上 ⇒ 判成"没解锁"，
  //   用户就会**明明输过密码还被再问一次**（用户 2026-11-23 反馈的现象）。
  //   现在读写两侧都走同一个编码，任何字符都能稳定比对。
  function cookieVal(){
    try{
      var m = document.cookie.match(new RegExp('(?:^|; )'+KEY+'=([^;]*)'));
      return m ? decodeURIComponent(m[1]) : '';
    }catch(e){ return ''; }
  }
  function pass(){
    var v=(document.getElementById('gp').value||'').trim();
    if(v===want){ remember();
                   var g=document.getElementById('gate'); if(g) g.remove(); }
    else { document.getElementById('ge').textContent='密码不正确'; }
  }
  // ★ 2026-12-05：**曾经在这个浏览器输对过密码，就不要再弹门禁。**
  //
  // 用户报：「为什么刷新面板全部要重新填写密码」。
  // 根因：判定用的是「当前密码的指纹」，而指纹 = f(密码)，密码一改（2026-11-06
  //   从 @m20010414 改成 @m1001010），所有老标记全部失效 ⇒ 所有设备、所有标签页
  //   集体回到"没解锁"，刷新一次弹一次。
  //   而「曾经解锁过」这个事实与密码无关 —— 它只说明这台浏览器是我们自己人。
  //   ⇒ 改成记一个**与密码无关**的常量标记；密码指纹只用于「换密码后是否要
  //     重新验证」以外的其他判断（这里不需要）。
  //   ⚠ 安全边界没变：门禁本来就是纯前端比对（密码写在 HTML 里），
  //     它防的是"随手打开链接的陌生人"，不是能读源码的人。
  //     所以"同一浏览器解锁过一次就不再问"与之前 localStorage 的强度相同。
  var OPEN='open';
  function everOpened(){
    // ① 与密码无关的常量标记（本次修复的核心）
    try{ if(localStorage.getItem(KEY)===OPEN) return true; }catch(e){}
    // ② 密码指纹（兼容 2026-12-05 之前的标记，避免升级后集体掉线）
    try{ if(localStorage.getItem(KEY)===SIG) return true; }catch(e){}
    if(cookieVal()===OPEN || cookieVal()===SIG) return true;
    // ③ 老标记（2026-11-04 之前只写 sessionStorage）
    try{ if(sessionStorage.getItem(KEY)==='1') return true; }catch(e){}
    return false;
  }
  function unlocked(){
    return everOpened();
  }
  function remember(){
    // 写「与密码无关」的常量标记：以后改密码也不会再次弹门禁
    try{ localStorage.setItem(KEY, OPEN); }catch(e){}
    try{ sessionStorage.setItem(KEY,'1'); }catch(e){}
    // cookie 双写：`SameSite=Lax` + 一年有效期，同站跳转（含 target=_blank）都会带上
    try{
      document.cookie = KEY+'='+OPEN+'; path=/; max-age=31536000; SameSite=Lax';
    }catch(e){}
  }
  function pass(){
    var v=(document.getElementById('gp').value||'').trim();
    if(v===want){ remember();
                   var g=document.getElementById('gate'); if(g) g.remove(); }
    else { document.getElementById('ge').textContent='密码不正确'; }
  }
  // 已输过密码：移除门禁，**但不能 return**（return 只是退出这个 IIFE，
  // 不影响应用挂载，但后面的 #gb.onclick 会取到 null 抛 TypeError，污染控制台）。
  if(unlocked()){
    var el=document.getElementById('gate'); if(el) el.remove();
  } else {
    var gb=document.getElementById('gb'), gp=document.getElementById('gp');
    if(gb&&gp){
      gb.onclick=pass;
      gp.addEventListener('keydown',function(e){ if(e.key==='Enter') pass(); });
      // ★ 2026-11-23：本次会话里**别的窗口已经解锁过**时，别让用户再输一遍。
      //   场景：在 A 页输了密码，从外链/收藏夹/另一个窗口点进来 ← 正好是用户报的
      //   「从一个页面跳转到这个系统又要密码」。存储被隔离（localStorage / cookie
      //   都读不到）时，storage 事件也收不到，这条通道是最后的兜底。
      try{
        window.addEventListener('storage',function(e){
          if(e && e.key===KEY && (e.newValue===OPEN || e.newValue===SIG)){
            var g=document.getElementById('gate'); if(g) g.remove();
          }
        });
      }catch(e){}
      // 同一个浏览器窗口组里，已解锁的页会把标记写进 cookie；这里再查一次，
      // 防止"门禁已经画出来之后，另一个标签页才刚解锁"的时序问题。
      var tick=0, iv=setInterval(function(){
        tick++;
        if(tick>20 || !document.getElementById('gate')){ clearInterval(iv); return; }
        if(unlocked()){ var g2=document.getElementById('gate'); if(g2) g2.remove(); clearInterval(iv); }
      },1500);
    }
  }
})();
</script>
<!--gate:end-->
"""


# ★ 2026-11-19：**启动兜底**（用户报「开代理后强制刷新就打不开，一片空白」）。
#
# 问题：index.html 里只有门禁脚本；入口 bundle（1.8 MB）在代理抖动 /
#   Cloudflare 掐断时加载失败，页面就是一张静态 HTML —— 门禁被移除后 #app 空白，
#   而 **vite 的 preloadError 处理器也在那个加载失败的 bundle 里**，
#   所以没人能报错、没人能重试，用户只能看到"一直加载"。
#
# 修法：在 index.html 里再注入一段**纯 HTML 内联**的兜底脚本（不依赖任何外部 JS），
#   它自己盯着 `window.__TEMU_BOOTED__`：
#     · app 正常挂载 → main.ts 派发 temu:app-mounted / 置标记 → 兜底收工；
#     · 超时仍未挂载 → 显示"网络不稳定，正在重试…"并**重新拉取入口脚本**
#       （带 ?_r=N 绕开缓存），最多 4 次，仍不行就给出明确提示 + 重试按钮。
#   这样即使代理把主包掐断，用户也看得到真实原因和"重试"，而不是干等。
BOOT_GUARD = """
<!--boot:begin-->
<div id="boot" style="display:none;position:fixed;inset:0;background:#0f1115;z-index:99998;
display:none;align-items:center;justify-content:center;font-family:system-ui;color:#e6e8ec">
  <div style="text-align:center;max-width:340px;padding:0 20px">
    <div style="font-size:15px;margin-bottom:8px" id="boot-msg">网络不稳定，正在重新加载…</div>
    <div style="font-size:12px;color:#8b93a1;margin-bottom:16px" id="boot-sub">首次打开需要下载约 1.8MB 脚本，代理抖动时可能失败</div>
    <button id="boot-retry" style="padding:8px 18px;border:0;border-radius:6px;background:#599ce7;
      color:#0f1115;font-size:13px;font-weight:600;cursor:pointer">立即重试</button>
  </div>
</div>
<script>
(function(){
  var TRIES = 0, MAX = 4, TIMEOUT = 15000;
  var box = document.getElementById('boot'), msg = document.getElementById('boot-msg'),
      sub = document.getElementById('boot-sub'), btn = document.getElementById('boot-retry');
  var timer = null, done = false;

  function finish(){
    if (done) return;
    done = true;
    if (timer) clearTimeout(timer);
    if (box) box.style.display = 'none';
  }

  function show(text, more){
    if (done) return;
    if (msg) msg.textContent = text;
    if (sub) sub.textContent = more || '';
    if (box) box.style.display = 'flex';
  }

  // 应用挂载成功的两个信号（main.ts 都会给）
  window.addEventListener('temu:app-mounted', finish);
  document.addEventListener('temu:app-mounted', finish);

  // 找页面里那个 entry script（type=module 且 src 指向 /js/index.*.js）
  function entrySrc(){
    var ss = document.querySelectorAll('script[type="module"][src]');
    for (var i = 0; i < ss.length; i++) {
      if (/\\/js\\/index\\.[^/]+\\.js/.test(ss[i].getAttribute('src') || '')) return ss[i];
    }
    return null;
  }

  // 重新拉一次入口包：换成新 script 标签 + 加 ?_r 绕开代理/浏览器缓存
  function reimport(){
    var el = entrySrc();
    if (!el) { location.reload(); return; }
    var src = el.getAttribute('src').replace(/\\?_r=\\d+$/, '') + '?_r=' + Date.now();
    el.parentNode.removeChild(el);
    var s = document.createElement('script');
    s.type = 'module';
    s.src = src;
    s.onerror = function(){ schedule('入口脚本仍然下载失败'); };
    s.onload = function(){ arm(); };   // 下载成功 → 再给一次挂载时间
    document.head.appendChild(s);
  }

  function schedule(why){
    if (done) return;
    TRIES++;
    if (TRIES > MAX) {
      show('仍无法加载系统脚本', '多半是代理拦截或网络中断。请关掉代理后点重试，或检查代理是否正常');
      return;
    }
    show('网络不稳定，正在重新加载（第 ' + TRIES + '/' + MAX + ' 次）',
         '首次打开需下载约 1.8MB，代理抖动时可能失败');
    setTimeout(reimport, 1200 * TRIES);   // 退避：1.2s / 2.4s / 3.6s …
  }

  function arm(){
    if (done) return;
    if (timer) clearTimeout(timer);
    timer = setTimeout(function(){
      if (done) return;
      // 已经挂载过就直接收工
      if (window.__TEMU_BOOTED__) { finish(); return; }
      // 还在门禁页（用户没输密码）时不要开始重试，免得打扰
      if (document.getElementById('gate')) {
        if (msg) msg.textContent = '请输入访问密码';
        if (box) box.style.display = 'none';
        arm();
        return;
      }
      schedule('应用没有起来');
    }, TIMEOUT);
  }

  if (btn) btn.onclick = function(){ location.reload(); };

  // 兜底：先等 DOM，再开始计时
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', arm);
  } else {
    arm();
  }
})();
</script>
<!--boot:end-->
"""


def add_password(html: str, password: str) -> str:
    gate = GATE.replace("__PW_KEY__", json.dumps("temu_admin_gate_ok"))
    gate = gate.replace("__PW_VAL__", json.dumps(password))
    if "</head>" not in html:
        raise RuntimeError("index.html 里找不到 </head>，无法注入门禁")
    out = html.replace("</head>", gate + BOOT_GUARD + "</head>", 1)
    if "__PW_VAL__" in out or "__PW_KEY__" in out:
        raise RuntimeError("密码门禁注入失败：占位符未替换")
    return out


# ---------------------------------------------------------------- 构建
def _presale_data_fresh() -> tuple:
    """`presale.json` 还够不够新（决定 `--build` 要不要重抓紫鸟窗口）。返回 `(ok, why)`。

    ★ WHY（2026-11-19，用户报「经常性面板失败」）：
      `--build` 只该为了「前端产物/密文」重建，而 `build_data()` 里最重、最容易卡住的一步是
      `build_presale_data.py`(900s) —— 它要**逐店抢占紫鸟窗口**。只要有别的窗口任务在跑
      （flow 周更、整链发货、异常单…），它就干等，等到被 Ctrl+C 或超时打死，
      **整轮发布就白跑了**（实测 08:17 和 08:03 两次都是这样被杀的）。
      而那份数据其实刚刚有人抓过（goods-onsale / presale-notify 各自会刷新它）。
      ⇒ 够新就沿用，不去碰窗口；不够新才抓。
      ⚠ 只管「新不新」，不管「对不对」—— 与 panel_refresh._data_is_fresh 同口径。
    """
    f = ADMIN / "public" / "data" / "presale.json"
    if not f.is_file():
        return False, "presale.json 不存在"
    age = (time.time() - f.stat().st_mtime) / 60.0
    if age > PRESALE_REUSE_MINUTES:
        return False, "presale.json 已 %.0f 分钟未更新" % age
    return True, "presale.json 新鲜（%.0f 分钟前）" % age


def build_data(skip_presale: bool = False) -> None:
    step("刷新静态数据层 public/data/*.json")
    p = run([sys.executable, str(DATA_SCRIPT)], timeout=300)
    if p.returncode != 0:
        raise RuntimeError(f"数据导出失败：{p.stderr[-400:]}")
    print("   " + "\n   ".join((p.stdout or "").strip().splitlines()[-4:]))

    # 自动化任务数据（读 Windows 计划任务 + DSH 存储，失败不阻断整体发布）
    step("刷新自动化任务数据 public/data/automation.json")
    q = run([sys.executable, str(AUTO_SCRIPT)], timeout=600)
    if q.returncode != 0:
        print(f"   [warn] 自动化数据导出失败（不阻断发布）：{(q.stderr or '')[-300:]}")
    else:
        print("   " + "\n   ".join((q.stdout or "").strip().splitlines()[-3:]))

    # 销量-库存数据（TEMU 销量分析 + 海外仓看板 + 飞书领星；窗口没开/飞书读不到都不阻断发布）
    step("刷新销量-库存数据 public/data/presale.json")
    if skip_presale:
        print("   [skip] 已有新鲜的 presale.json → 不去抢紫鸟窗口（见 _presale_data_fresh 的说明）")
    else:
        r = run([sys.executable, str(STOCK_SCRIPT)], timeout=900)
        if r.returncode != 0:
            print(f"   [warn] 预售数据导出失败（不阻断发布）：{(r.stderr or '')[-300:]}")
        else:
            print("   " + "\n   ".join((r.stdout or "").strip().splitlines()[-5:]))


    # 在售款明细（官方导出 xlsx 优先，其次接口抓取产物；两条都缺就不覆盖 goods.json）
    step("刷新在售款明细 public/data/goods.json")
    g = run([sys.executable, str(GOODS_SCRIPT)], timeout=300)
    if g.returncode != 0:
        print(f"   [warn] 在售款数据导出失败（不阻断发布）：{(g.stderr or '')[-300:]}")
    else:
        print("   " + "\n   ".join((g.stdout or "").strip().splitlines()[-4:]))
        # 可加库存判定（海外仓看板 + 飞书领星到货表；取不到不阻断，面板仍出低库存清单）
        step("判定低库存款能否加库存（看板 + 飞书）")
        e = run([sys.executable, str(RESTOCK_SCRIPT)], timeout=600)
        if e.returncode != 0:
            print(f"   [warn] 加库存判定失败（不阻断发布）：{(e.stderr or '')[-300:]}")
        else:
            print("   " + "\n   ".join((e.stdout or "").strip().splitlines()[-6:]))

        # TEMU 供货价 / 回报率（货盘价格汇总表）。
        # ⚠ 必须放在 build_goods_data 之后：那一步会**整体重写** goods.json，
        #   先注入的字段会被冲掉（2026-11-02 实测踩过）。
        step("并入 TEMU 供货价 / 回报率（货盘价格汇总表）")
        pr = run([sys.executable, str(PRICING_SCRIPT)], timeout=300)
        if pr.returncode != 0:
            print(f"   [warn] 供货价并入失败（不阻断发布）：{(pr.stderr or '')[-300:]}")
        else:
            print("   " + "\n   ".join((pr.stdout or "").strip().splitlines()[-4:]))

    # 修改库存·预售面板（TEMU 运营 → 修改库存-预售）。
    # 台账 data/presale-ledger.json 是唯一来源；这里每次发布都重算一次状态：
    #   开满 7 天 → 「已过预售」；满期可重开 → clearable。失败不阻断发布。
    step("刷新修改库存·预售面板 public/data/presale-watch.json")
    pw_watch = run([sys.executable, str(PRESALE_WATCH_SCRIPT)], timeout=300)
    if pw_watch.returncode != 0:
        print(f"   [warn] 预售面板数据生成失败（不阻断发布）：{(pw_watch.stderr or '')[-300:]}")
    else:
        print("   " + "\n   ".join((pw_watch.stdout or "").strip().splitlines()[-3:]))

    # 滞销库存（产品-库存 → 滞销库存）。读飞书主表/明细/快照，失败不阻断发布。
    step("导出滞销库存 public/data/stale-stock.json")
    st = run([sys.executable, str(STALE_SCRIPT)], timeout=600)
    if st.returncode != 0:
        print(f"   [warn] 滞销库存导出失败（不阻断发布）：{(st.stderr or '')[-300:]}")
    else:
        print("   " + "\n   ".join((st.stdout or "").strip().splitlines()[-5:]))

    # 产品手册（产品-库存 → 产品手册）。读 D:\together\产品手册.xlsx，源表没动就秒过（图片按 mtime 跳过）。
    step("导出产品手册 public/data/product-manual.json")
    pm = run([sys.executable, str(MANUAL_SCRIPT)], timeout=1800)
    if pm.returncode != 0:
        print(f"   [warn] 产品手册导出失败（不阻断发布）：{(pm.stderr or '')[-300:]}")
    else:
        print("   " + "\n   ".join((pm.stdout or "").strip().splitlines()[-3:]))

    # 成本密文由 build_cost_data() 统一处理（在 _main_body 里每条路径都会调用）
    print("   [info] 成本密文将在发布前统一生成，见 build_cost_data()")


def build_cost_data() -> None:
    """产品手册成本列：本机明文源 → AES-GCM 密文 public/data/product-costs.json。

    ⚠️ 明文 / 口令绝不进构建产物、不进 GitHub；这里只重新生成密文 JSON。
    别的机器没有明文源就沿用已有密文（不阻断发布）。
    """
    if not COST_LOCAL_SRC.exists():
        print("   [info] 本机无成本明文源，沿用已有 product-costs.json 密文")
        return
    step("加密产品手册成本 public/data/product-costs.json")
    ce = run([node_exe(), str(COST_SCRIPT)], timeout=300)
    if ce.returncode != 0:
        print(f"   [warn] 成本加密失败（不阻断发布）：{(ce.stderr or '')[-300:]}")
    else:
        print("   " + "\n   ".join((ce.stdout or "").strip().splitlines()[-2:]))


def build_frontend() -> None:
    step("构建前端（pnpm build-only）")
    env = dict(os.environ)
    env["NODE_ENV"] = "production"
    p = run([node_exe(), str(pnpm_entry()), "run", "build-only"],
            cwd=str(ADMIN), env=env, timeout=1800)
    if p.returncode != 0 or not INDEX.exists():
        tail = ((p.stdout or "") + (p.stderr or "")).strip().splitlines()[-15:]
        raise RuntimeError("前端构建失败：\n   " + "\n   ".join(tail))
    ok(f"构建完成 {DIST}")


def inject_gate(password: str) -> None:
    """把门禁脚本（重新）注入 dist/index.html。

    ★ 2026-12-05：**幂等**。`--data-only` 现在也会调用它（见 _main_body 的注释），
      而上一次注入留下的门禁/兜底脚本还在 HTML 里 —— 不去重的话它们会越堆越多
      （实测第二次注入后页面里出现两份门禁 = 两份 keydown 监听 + 两份兜底轮询）。
      做法：靠 `<!--gate:begin-->…<!--gate:end-->` 与 `<!--boot:begin-->…<!--boot:end-->`
      两对注释标记，把旧段落整体剥掉，再注入一份新的。
      ⚠ 兼容：2026-12-05 之前注入的旧产物**没有这些注释**，那段用「特征正则」兜底清除
        （`<style>…#gate{…</style>` 到 `var KEY="temu_admin_gate_ok"` 那个 `</script>`）。
    """
    step("注入访问密码门禁")
    html = INDEX.read_text(encoding="utf-8")

    before = len(html)
    # ① 有注释标记的：整段剥掉（**带 `flags=re.S`** —— `.*?` 默认不跨行，
    #    漏了这个 flag 就只会删掉第一行，剩下的 `<!--gate:end-->` 变成孤儿标记，
    #    每次注入再多一行空行、最终把注释挤出页面正文。实测长度每次 +5B）
    html = re.sub(r"<!--gate:begin-->.*?<!--gate:end-->", "", html, flags=re.S)
    html = re.sub(r"<!--boot:begin-->.*?<!--boot:end-->", "", html, flags=re.S)
    # 孤儿标记（上一次没删干净留下的）
    html = re.sub(r"<!--(?:gate|boot):(?:begin|end)-->", "", html)

    # ② **兜底清扫（幂等，保证收敛）**：把页面上任何"门禁/兜底"的残留都扫干净。
    #
    #    ★ 2026-12-05 修（用户截图：页面顶部横着一条源码文本）。历史上出现过两种半截残留：
    #      a) `<script>` 开标签被删、JS 正文裸露成文本；
    #      b) 脚本块被删、`<div id="gate">` 与 `<style>#gate{…}` 留在 body 里。
    #      上一版正则 `.*?</div></div>` 会在 `#ge` 那个空 div 处**提前收尾**，
    #      结果 a) 没清掉。现在改成逐类清扫，且**每次都做**（不是只在识别到残留时）：
    #        · 删掉所有内含 `var KEY=` 的 `<script>…</script>`
    #        · 删掉所有内含 `__TEMU_BOOTED__` 的 `<script>…</script>`
    #        · 删掉裸在 HTML 里的门禁 IIFE 正文（`(function(){` 到 `})();`）
    #        · 删掉门禁样式 `<style>…#gate{…</style>`（含被 `<script>` 标签误伤后的残片）
    #        · 删掉 `<div id="gate">` / `<div id="boot">` 到下一个 `<script>` 之前的 DOM
    def _strip_scripts(text: str, needle: str) -> str:
        """删掉**含 needle** 的 `<script>…</script>` 整块。

        ⚠ 不能写成「从头扫到第一个含 needle 的块」那种带 `(?:(?!</script>)…)`
          的正则：块很短时会先匹配到**别的** script 正文，把正常脚本一起吞掉。
          正确做法：逐个 script 块检查，只删命中的那个。
        """
        def repl(m: re.Match) -> str:
            return "" if needle in m.group(0) else m.group(0)
        return re.sub(r"<script[^>]*>[\s\S]*?</script>", repl, text)

    html = _strip_scripts(html, "var KEY=")
    html = _strip_scripts(html, "__TEMU_BOOTED__")
    html = _strip_scripts(html, "temu_admin_gate_ok")
    # 裸 IIFE 正文（没有 script 包裹）：从 `(function(){` 到与之配对的 `})();`
    # ⚠ 用「找配对的 })();」而不是「到下一个 })();」—— 正文里还有别的 IIFE。
    #   这里直接扫到 `document.getElementById('gp')` 附近的整块：以 `(function(){` 开头、
    #   以 `\n})();` 结尾且中间含 `temu_admin_gate_ok` / `var KEY=` 的那一段。
    html = re.sub(r"\(function\(\)\{\s*(?=[\s\S]{0,200}(?:var KEY=|temu_admin_gate_ok|<!--stripped:key-->))"
                  r"[\s\S]*?\}\)\(\);\s*", "", html, count=1)
    # 门禁样式：从 `<style>` + `#gate{` 开始，到 `</style>`（可能被吞掉，就到下一个标签前）
    html = re.sub(r"<style>\s*#gate\{[\s\S]*?</style>", "", html)
    html = re.sub(r"<style>\s*#gate\{[\s\S]*?(?=<(?:link|script|div|body|/head|!--))", "", html)
    # 门禁 / 兜底的 DOM（连同包裹的注释标记；含 `</style>` 尾巴的残片也一并带走）
    html = re.sub(r'<!--gate:begin-->[\s\S]*?<!--gate:end-->', "", html)
    html = re.sub(r'<!--boot:begin-->[\s\S]*?<!--boot:end-->', "", html)
    # ⚠ 顺序很关键：先删**带 `</style>` 的残片**（旧注入里门禁样式与 DOM 之间没有闭合），
    #   否则下面那条以 `</head>` 为终点的正则会跨过它、把整段之后的正常内容一起吞掉。
    html = re.sub(r"<style>\s*#gate\{[\s\S]*?</style>", "", html)
    html = re.sub(r'<div id="gate">[\s\S]*?(?=<(?:script|div id="boot"|/body|/head|!--))', "", html)
    html = re.sub(r'<div id="boot"[^>]*>[\s\S]*?(?=<(?:script|/body|/head|!--))', "", html)
    # 最终稳压：把 `</head>` 前残留的空行收敛成一两个（每次注入都会各自贡献一个换行）
    html = re.sub(r"\n{3,}(?=</head>)", "\n", html)

    INDEX.write_text(add_password(html, password), encoding="utf-8")
    ok(f"门禁已注入（{INDEX.stat().st_size / 1024:.1f} KB，剥离旧注入 {before - len(html)} B）")


def check_login(attempts: int = 3, wait: float = 20.0) -> bool:
    """确认 wrangler 能拿到账号信息。

    ★ 2026-10-15 实测：判定**必须重试**。原实现只跑一次 `wrangler whoami`，
    失败就报「未登录 Cloudflare / 请先运行 npx wrangler login」—— 而真实原因常常是
    **瞬时网络/代理抖动**（那次是冷启动后 09:01，代理刚起来；同样的调用单跑必成功，
    并发 3 个也全部成功）。这条假消息会把人带去重登 Cloudflare，方向完全错。

    所以：重试 `attempts` 次、每次间隔 `wait` 秒；全失败才判"登录态不可用"，
    并把话说清楚（是网络/代理问题，不是一定没登录）。
    """
    last = ""
    for i in range(1, max(1, attempts) + 1):
        p = wrangler(["whoami"], timeout=420)
        out = ((p.stdout or "") + (p.stderr or "")).lower()
        if p.returncode == 0 and "account" in out:
            ok("Cloudflare 已登录" + ("（第 %d 次尝试）" % i if i > 1 else ""))
            return True
        last = ((p.stdout or "") + (p.stderr or "")).strip().replace("\n", " ")[-160:]
        if i < attempts:
            print("   [warn] whoami 第 %d 次未通过（多为瞬时网络/代理抖动），%ds 后重试…"
                  % (i, int(wait)))
            time.sleep(wait)
    bad("Cloudflare 登录态不可用（已重试 %d 次）" % attempts)
    print("   常见原因：**网络/代理**不通（境外走 127.0.0.1:7897，见 scripts/net_route.py），"
          "而不是真的没登录。")
    print("   先确认代理在跑，再决定是否需要 npx wrangler login。")
    if last:
        print("   最后一次输出：%s" % last)
    return False


def gate_present() -> bool:
    """dist/index.html 里有没有访问密码门禁。

    ⚠ 这道检查是 2026-10-28 踩坑后加的：`--data-only` 只是把 JSON 拷进 dist 再上传，
    它**不会**重新注入门禁。只要有人手工跑过一次 `pnpm build-only`（或 `pnpm build`），
    dist/index.html 就被重写成**没有门禁**的裸页面；此时任何一次 `--data-only` 发布
    都会把「店铺货号 / 库存 / 申报价」直接公开到线上 —— 而且整条链一声不响、rc=0。

    门禁标记取 publish_admin 自己注入的那串（`temu_admin_gate_ok`），
    用本地标记而不是去请求线上，避免把网络抖动当成"没门禁"。
    """
    try:
        html = INDEX.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return "temu_admin_gate_ok" in html


def write_data_manifest(dst: Path) -> int:
    """给 `dist/data` 里每个 JSON 写一份指纹清单 `_meta.json`。

    ★ 2026-12-04（用户口径：「不要一个面板更新了所有页面都提醒，只提醒真正更新了
      数据的那一页」）：前端 `useDataVersionCheck` 轮询的就是这个文件 ——
      它把每个 JSON 的 sha1 报出来，页面只比对**自己用到的**那几个，
      变了才提示刷新。

      - sha1 取的是**内容**（不是构建时间），所以 `--data-only` 只换 JSON 也能被察觉；
      - 只统计 `*.json`，跳过 `_meta.json` 自己，避免"写完自己又变"的循环；
      - 失败不阻断发布（前端拿不到清单就不提示，正文功能不受影响）。
    """
    import hashlib  # noqa: PLC0415

    files: dict[str, dict] = {}
    try:
        for f in sorted(dst.glob("*.json")):
            if f.name == "_meta.json":
                continue
            try:
                raw = f.read_bytes()
            except OSError:
                continue
            st = f.stat()
            files[f.name] = {
                "sha1": hashlib.sha1(raw).hexdigest()[:16],
                "bytes": st.st_size,
                "mtime": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
            }
        manifest = {
            "generatedAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "files": files,
        }
        (dst / "_meta.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        return len(files)
    except Exception as e:  # noqa: BLE001
        print(f"   [warn] 数据指纹清单 _meta.json 生成失败（不阻断发布）：{str(e)[:120]}")
        return 0


def sync_data_to_dist() -> None:
    """把 public/data/*.json 覆盖到 dist/data/（给 `--data-only` 用：不重构建前端，只换数据）。

    为什么需要：一天要刷 3 次销量（08:15 / 14:00 / 18:45），每次都跑 `pnpm build`（约 4 分钟）
    纯属浪费 —— 前端产物没变，变的只有 JSON。
    """
    src = ADMIN / "public" / "data"
    dst = DIST / "data"
    if not (DIST / "index.html").exists():
        raise RuntimeError("dist/index.html 不存在 —— 先跑一次完整构建（--build）再用 --data-only")
    # ★ 门禁必须还在。不在就立刻中止：宁可不发布，也不能把没密码的面板推上线。
    if not gate_present():
        raise RuntimeError(
            "dist/index.html 里没有访问密码门禁（大概是有人手工跑过 pnpm build）——"
            "拒绝用 --data-only 发布裸面板。先跑一次 `publish_admin.py --build --production`"
            "重新注入门禁。"
        )
    dst.mkdir(parents=True, exist_ok=True)
    n = 0
    for f in sorted(src.glob("*.json")):
        shutil.copy2(f, dst / f.name)
        n += 1
    ok(f"数据已同步到 dist/data（{n} 个 JSON，不动前端产物）")
    # 同步完立刻写指纹清单（前端按「本页用到的文件」比对，见 useDataVersionCheck）
    m = write_data_manifest(dst)
    if m:
        print(f"   数据指纹清单已生成：_meta.json（{m} 个文件）")


def deploy(production: bool) -> str:
    branch = "main" if production else PREVIEW_BRANCH
    step(f"上传到 Cloudflare Pages：{CF_PROJECT}（分支 {branch}）")
    args = ["pages", "deploy", str(DIST),
            "--project-name", CF_PROJECT,
            "--branch", branch,
            "--commit-message", "TEMU admin: 加库存建议页面",
            "--commit-dirty=true"]
    # 上传重试：Cloudflare API 会偶发超时（实测 2026-10-16 15:07
    # 「X [ERROR] The request to Cloudflare's API timed out.」），
    # 单次尝试时这一下就把整个定时任务判成失败（TEMU-OMS-Orders-Daily rc=1），
    # 但数据其实已经构建好了 —— 重试一次基本都能过。
    # 每次 deploy 会生成一个新部署记录，重试造出的多余部署无害。
    tries = 3
    for i in range(1, tries + 1):
        p = wrangler(args, timeout=1200)
        out = ((p.stdout or "") + (p.stderr or ""))
        plain = re.sub(r"\x1b\[[0-9;]*m", "", out)
        if p.returncode == 0:
            break
        if i < tries:
            print("   %s第 %d 次上传失败，%d 秒后重试…%s"
                  % (DIM, i, 45 * i, RESET))
            print("   " + "\n   ".join(plain.strip().splitlines()[-4:]))
            time.sleep(45 * i)
    if p.returncode != 0:
        bad("上传失败（已重试 %d 次）" % tries)
        print("   " + "\n   ".join(plain.strip().splitlines()[-12:]))
        return ""
    if i > 1:
        ok("上传成功（第 %d 次尝试）" % i)
    else:
        ok("上传成功")
    urls = re.findall(r"https://[^\s]+", plain)
    for u in urls:
        print("   " + u.rstrip("."))
    return urls[0].rstrip(".") if urls else ""


class _CtrlCShield:
    """忽略 Ctrl+C —— 发布只能由 `PUBLISH_TIMEOUT` / 锁来收尾，不能被控制台中断带走。

    ★ WHY（2026-11-19，用户报「经常性面板失败」，两次实测同一死法）：
      08:03:09 和 08:09:01 两轮 `--build` 都是**外部 Ctrl+C** 打断的
      （cmd 日志 `refresh end rc=-1073741510`），而那时卡着的是
      `build_presale_data.py` 在**等紫鸟窗口锁**（不是报错，是在排队）。
      一次 `--build` 前功尽弃 ⇒ 线上数据停在旧快照 ⇒ 下一班还得整轮重来。
      Ctrl+C 本该只影响人手上那个控制台，不该穿透到无人值守的发布进程；
      而这个子进程若半途死掉，它 spawn 的 python/node 会变成孤儿继续跑，
      `release_lock()` 也跑不到（锁要靠 15 分钟陈旧规则才被接管）。
    ⚠ 只挡 `SIGINT`：**不**挡 `SIGTERM`/任务终止，调度器要杀还是杀得掉。
    """

    _installed = False

    @classmethod
    def install(cls) -> None:
        if cls._installed:
            return
        cls._installed = True
        import signal
        for name in ("SIGINT", "SIGBREAK"):
            sig = getattr(signal, name, None)
            if sig is None:
                continue
            try:
                signal.signal(sig, lambda *_: print(
                    "   [info] 收到 Ctrl+C → 发布不中断（发布只由超时或锁收尾）", flush=True))
            except (OSError, ValueError):
                pass


_CTRL_C_SHIELD = _CtrlCShield


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", action="store_true", help="构建并发布")
    ap.add_argument("--build-only", action="store_true", help="只本地构建")
    ap.add_argument("--skip-data", action="store_true",
                    help="跳过 build_data()（复用 public/data 里已有的 JSON）；"
                         "改前端/部署时用，避免白跑一遍爬取")
    ap.add_argument("--data-only", action="store_true",
                    help="只把 public/data 里最新的 JSON 同步到 dist 再发布（不爬取、不重构建前端）；"
                         "给「一天多刷几次销量」这种场景用")
    ap.add_argument("--production", action="store_true", help="发布到生产分支（覆盖线上站点）")
    ap.add_argument("--skip-presale", action="store_true",
                    help="构建时**不重抓** presale.json（不抢紫鸟窗口）；默认在它够新时自动跳过")
    ap.add_argument("--url-only", action="store_true")
    ap.add_argument("--no-lock", action="store_true",
                    help="跳过发布互斥锁（**只在排查时用**；正常路径都必须持锁，见下方说明）")
    a = ap.parse_args()

    # ★ 发布互斥（2026-10-15 实测事故后加）：发布有多条路径 —— 各任务收尾的 notify_panel、
    #   定时的 run_panel_refresh、run_goods_daily 自己那次、refresh_today_sales 的 --data-only。
    #   只要有人绕过锁，就可能并发部署到同一个 Pages 项目、互相覆盖。当天冷启动后早高峰
    #   6 个任务同时跑，3 个发布进程重叠 ⇒ 两个 wrangler 上传失败
    #   （`X [ERROR] Failed to upload files`）、另一个 `wrangler whoami` 抖动被误判成
    #   "未登录 Cloudflare"（那次 exit 2 就是假的）。
    #   锁放在 publish_admin 这个**唯一出口**上，任何调用路径都绕不过去。
    #
    # ⚠ 例外：panel_refresh.py 的 publish_loop 自己持锁后再 spawn 本脚本，
    #   所以它用 PANEL_PUBLISH_LOCK_HELD=1 告诉子进程"锁已经在父进程手里"，
    #   否则子进程会去抢自己父进程的锁、必然失败（发布全废）。
    parent_holds = os.environ.get("PANEL_PUBLISH_LOCK_HELD") == "1"
    _CTRL_C_SHIELD.install()
    if a.url_only or a.build_only or a.no_lock or parent_holds:
        return _main_body(a)
    try:
        with panel_refresh.publish_lock("publish_admin"):
            rc = _main_body(a)
        # ★ 发布成功就把"待刷新标记"清掉。
        #   为什么需要（2026-10-15 自查发现）：标记只有 panel_refresh.publish_loop() 会取走，
        #   而直接调 publish_admin 的路径（run_goods_daily / refresh_today_sales）不经过它。
        #   于是标记会一直挂着 ⇒ 后续 request() 看到 has_pending() 为真、又抢不到锁时
        #   会走"合并进正在跑的那一轮"分支并把请求**悄悄丢掉**（其实根本没有人在发）。
        if rc == 0:
            try:
                panel_refresh.take_pending()
            except Exception:                            # noqa: BLE001
                pass
        return rc
    except panel_refresh.PublishBusy as e:
        # ★ 6 = 发布被跳过（已有发布在跑）。**不是故障**：正在跑的那一轮会重建同样的
        #   数据（含 goods.json 等），所以本次的数据照样会上线。用 6 而不用 3，
        #   是因为 3 已被别的脚本用作真实失败（watch_focus/flux 的"部分/全部抓取失败"）。
        bad("已有发布在跑，本次并入那一轮（非故障）：%s" % str(e)[:140])
        return 6


def _main_body(a) -> int:

    print()
    if a.url_only:
        print(f"   项目    : {CF_PROJECT}")
        print(f"   生产    : https://{CF_PROJECT}.pages.dev")
        print(f"   预览分支: https://{PREVIEW_BRANCH}.{CF_PROJECT}.pages.dev")
        return 0

    if not (a.build or a.build_only or a.data_only):
        print("用法：publish_admin.py --build --production")
        print("      （或 --build-only / --data-only；见 argparse 的 --help）")
        return 0

    # 进程环境 → 用户级持久化变量（见 dash_password 的事故注释）。
    # 取到就回灌进 os.environ：后面注入门禁 / spawn 子进程都要用。
    pw = dash_password()
    if not pw:
        bad("未设置 DASH_PASSWORD —— 面板含店铺货号/库存/申报价，不许裸奔")
        print('   PowerShell: $env:DASH_PASSWORD="你的密码"; python publish_admin.py --build')
        print("   （无人值守场景请存成**用户级**环境变量："
              "[Environment]::SetEnvironmentVariable('DASH_PASSWORD','…','User')）")
        return 3
    os.environ["DASH_PASSWORD"] = pw

    try:
        # 成本密文必须在 sync_data_to_dist() 之前生成，否则 --data-only 复制的是旧密文
        build_cost_data()
        if a.data_only:
            step("--data-only：不跑爬取、不重构建前端，只换数据")
            sync_data_to_dist()
        elif a.skip_data:
            step("--skip-data：跳过静态数据层刷新（沿用 public/data 现有 JSON）")
            # 订单分布地图（order-geo.json）由 scripts/pw_orders/run_pw_order_geo.py 单独构建：
            # 它是「发货列表 + 逐单收件地址」的重活（3 万单 ≈ 20 分钟），不进每日发布链路。
            geo = ADMIN / "public" / "data" / "order-geo.json"
            if geo.exists():
                print(f"   order-geo.json 已存在（{geo.stat().st_size / 1024:.1f} KB，"
                      f"{datetime.fromtimestamp(geo.stat().st_mtime):%Y-%m-%d %H:%M}）")
            else:
                print("   [warn] 缺 order-geo.json —— 「订单分布」页与美国地图会显示空数据")
        else:
            skip_pre = bool(getattr(a, "skip_presale", False))
            if not skip_pre:
                _ok_pre, _why_pre = _presale_data_fresh()
                if _ok_pre:
                    skip_pre = True
                    print("   [skip] 复用新鲜 presale.json：%s" % _why_pre)
            build_data(skip_presale=skip_pre)
        if a.data_only:
            # ★ 2026-12-05 修（用户报「刷新面板全部要重新填密码，而且密码还是旧的」）：
            #   原来这里直接 pass，注释写着"门禁已在 index.html 里，不重复注入"。
            #   但那样 **门禁脚本永远停留在最后一次 `--build` 时的版本** ——
            #   我们在 GATE 里做的所有修复（跨窗口解锁、cookie 编码、这次的
            #   "解锁过一次就不再问"）在 `--data-only` 发布时统统上不去，
            #   用户看到的还是旧行为（旧标记 + 每次刷新都问密码）。
            #   现在：`--data-only` 也重新注入一遍门禁（纯字符串替换，毫秒级），
            #   保证线上 index.html 的门禁脚本永远是最新的。
            inject_gate(pw)
        else:
            build_frontend()
            inject_gate(pw)
    except Exception as e:  # noqa: BLE001
        bad(str(e))
        return 2

    if a.build_only:
        ok("仅本地构建完成（未发布）")
        print(f"   本地预览：cd {ADMIN} && pnpm preview")
        return 0

    if not check_login():
        return 2

    # ★ 2026-11-09 修（用户报「抓取时间显示 04:21，不正确」）：
    #   --data-only 在**流程开头**同步 public/data → dist/data，然后才跑 wrangler 上传。
    #   若同步之后、上传完成之前，另一个抓取任务恰好写完了新的 JSON
    #   （实测：14:07:47 开始发布，14:07:45~14:08:10 fulfill-daily 的
    #   fetch_pw_stock / fetch_linxing_stock / fetch_stock_track 陆续写完，
    #   14:08:52 发布结束 ⇒ 线上 stock-track.json 停在 04:21 的旧版，
    #   面板「抓取」时间整整慢了 10 小时）—— 那份新数据就**永远**留在本地，
    #   线上一直显示旧抓取时间，直到下次有人再发布。
    #   修法：上传前再同步一遍。刚才那一分钟里新写完的文件这时就能赶上趟；
    #   没有新文件时 re-copy 只是幂等的原地覆盖，无副作用。
    if a.data_only:
        sync_data_to_dist()

    url = deploy(production=a.production)

    print()
    if url:
        ok("访问地址")
        print(f"   {url}")
        print(f"   访问密码: {pw}")
    if not a.production:
        print(f"\n   {DIM}当前是预览分支，线上 {CF_PROJECT}.pages.dev 未受影响。")
        print(f"   确认无误后加 --production 发布到线上。{RESET}")
    return 0 if url else 1


if __name__ == "__main__":
    raise SystemExit(main())