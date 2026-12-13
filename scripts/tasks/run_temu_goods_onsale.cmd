@echo off
REM ---- DIRECT NETWORK (2026-11-08) ----
REM Proxy is optional here: this box is on a domestic IP. A stale
REM HTTP(S)_PROXY pointing at a dead 127.0.0.1:7897 made every child
REM fail with WinError 10061. Clear it so children go direct.
set "HTTP_PROXY="
set "HTTPS_PROXY="
set "http_proxy="
set "https_proxy="
set "NO_PROXY=*"
REM 2026-11-24: scheduled runs must never pop a Chrome window
set "PW_UNATTENDED=1"
set "PW_HEADED=0"
set "no_proxy=*"
REM ============================================================
REM  TEMU on-sale goods list: daily re-export + panel rebuild.
REM
REM  Steps:
REM   1. run_goods_export.py --store all  -> official "download query
REM      result" export (xlsx) for BEL + BHY  [on-sale rows only]
REM   2. build_goods_data.py             -> public/data/goods.json
REM      (adds the low-stock list: SKU stock < 10)
REM   3. publish_admin.py --build --production -> rebuild + deploy
REM      mgltemu.us.ci (so the 08:00 snapshot is what the panel shows)
REM
REM  Called by Windows Task Scheduler: TEMU-Goods-OnSale-Daily
REM  Trigger: 08:00 daily
REM  Log: D:\AI-workplace\TEMU\_logs\goods-onsale\daily.log
REM
REM  NOTE: keep this file ASCII-only. cmd.exe reads .cmd as the OEM
REM  codepage (GBK here), so UTF-8 Chinese comments break it.
REM ============================================================
setlocal

set "WORKDIR=D:\AI-workplace\TEMU"
cd /d "%WORKDIR%"
if errorlevel 1 exit /b 1

set "LOGDIR=%WORKDIR%\_logs\goods-onsale"
if not exist "%LOGDIR%" mkdir "%LOGDIR%"
set "LOG=%LOGDIR%\daily.log"

REM ---- locate python ----
set "PY="
for %%P in (python.exe) do if not defined PY set "PY=%%~$PATH:P"
if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" set "PY=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not defined PY (
  echo [%date% %time%] ERROR python not found >> "%LOG%"
  exit /b 1
)

set PYTHONIOENCODING=utf-8

REM ---- console Ctrl+C / Ctrl+Break shield (2026-12-05) ----
REM A stray external console CTRL_C/CTRL_BREAK (rc 0xC000013A=3221225786) hits this
REM chain ~60-120s in, exactly while the KinglamanSport auth-guard subprocess runs.
REM python then raises KeyboardInterrupt inside subprocess._communicate and the whole
REM export is voided (2026-12-04 two runs, 2026-12-05 two runs, all rc=-1073741510).
REM cmd.exe itself survives (it still writes the [end] line), so shielding the python
REM processes is enough. Same sitecustomize that run_fulfill_daily_inner.py uses.
if defined PYTHONPATH (
  set "PYTHONPATH=%WORKDIR%\scripts\power\lib\ctrlc_shield;%PYTHONPATH%"
) else (
  set "PYTHONPATH=%WORKDIR%\scripts\power\lib\ctrlc_shield"
)

REM ---- get DASH_PASSWORD from user-level env (process env may lack it) ----
if not defined DASH_PASSWORD (
  for /f "usebackq delims=" %%A in (`powershell -NoProfile -Command "[Environment]::GetEnvironmentVariable('DASH_PASSWORD','User')"`) do set "DASH_PASSWORD=%%A"
)
if not defined DASH_PASSWORD (
  echo [%date% %time%] ERROR DASH_PASSWORD not set; will export data but skip publish >> "%LOG%"
)

echo [%date% %time%] goods-onsale start >> "%LOG%"

REM ---- window lock (fixed 2026-10-29) ----
REM The registry has always declared the BHY+BEL window lock for this task, but
REM the launcher never actually took it: run_goods_export.py drives BOTH ziniao
REM windows (OwnPage -> probe_port_by_window + open_tab) with no mutual
REM exclusion. So an overlapping task (Presale / Today-Sales / Overdue) could
REM navigate or scrape the same window at the same time -- the exact class of
REM interference that produced the 2026-09-28 "47 runs / 24 failures" incident.
REM
REM Only the EXPORT is wrapped: the publish step below must stay OUTSIDE the
REM lock, otherwise a 3-minute Cloudflare upload would hold the ziniao windows
REM hostage for the whole deploy. rc=5 = window busy -> skip the export and
REM keep the previous goods.json (next run catches up).
"%PY%" "%WORKDIR%\scripts\run_with_window_lock.py" --window "BHY+BEL+KinglamanSport" --action goods-onsale --wait 240 -- "%PY%" "%WORKDIR%\scripts\goods\run_goods_export.py" --store all --timeout 420 >> "%LOG%" 2>&1
set "RC_EXPORT=%ERRORLEVEL%"
echo [%date% %time%] export rc=%RC_EXPORT% >> "%LOG%"
if not "%RC_EXPORT%"=="0" goto :skip_export

"%PY%" "%WORKDIR%\scripts\goods\build_goods_data.py" >> "%LOG%" 2>&1
set "RC_BUILD=%ERRORLEVEL%"
echo [%date% %time%] build rc=%RC_BUILD% >> "%LOG%"

REM Enrich: judge "can we add stock" for every low-stock style-size
REM using the overseas-warehouse board + Feishu Lingxing arrival tables.
REM Non-blocking: if the board/Feishu are unreachable the panel still
REM publishes with the plain low-stock list.
"%PY%" "%WORKDIR%\scripts\goods\enrich_restock.py" >> "%LOG%" 2>&1
set "RC_ENRICH=%ERRORLEVEL%"
echo [%date% %time%] enrich rc=%RC_ENRICH% >> "%LOG%"

REM Pricing: join the TEMU supply price / TEMU ROI from the pricing-summary
REM workbook (user 2026-11-02). Runs AFTER enrich so it lands on the final
REM goods.json. Non-blocking: a missing/locked workbook leaves the fields
REM null and the panel still publishes.
"%PY%" "%WORKDIR%\scripts\goods\add_temu_pricing.py" >> "%LOG%" 2>&1
set "RC_PRICE=%ERRORLEVEL%"
echo [%date% %time%] pricing rc=%RC_PRICE% >> "%LOG%"

REM Publish only when the data layer is good: a failed export must not
REM push a half-refreshed panel. build_goods_data keeps the previous
REM goods.json when no channel has data, so rc=0 there is meaningful.
set "RC_PUB=0"
if not "%RC_BUILD%"=="0" goto :skip_pub
if not defined DASH_PASSWORD goto :skip_pub
REM ---- 2026-12-13: publish via panel_refresh.py, NOT a hardcoded --build ----
REM Root cause of the 08:00 267014 timeouts (2026-12-12 / 2026-12-13): this box
REM routinely has only ~400-500 MB free (31 chrome + 15 node + hubstudio), while
REM `publish_admin.py --build` needs 1.2-1.6 GB for the vite build => the export
REM finished but the build crawled until Windows killed the task at the 45-min cap.
REM panel_refresh.py picks --data-only when dist + gate are present and the JSONs
REM are fresh (saves ~1.5 GB), and only falls back to --build when it must.
REM It also takes the publish lock, so it can't deploy concurrently with others.
"%PY%" "%WORKDIR%\scripts\panel_refresh.py" --request --wait --reason "goods-onsale" >> "%LOG%" 2>&1
set "RC_PUB=%ERRORLEVEL%"
goto :after_pub

:skip_pub
echo [%date% %time%] skip publish (build rc=%RC_BUILD%, password defined=%DASH_PASSWORD%) >> "%LOG%"

:after_pub
echo [%date% %time%] publish rc=%RC_PUB% >> "%LOG%"

set "RC=0"
if not "%RC_EXPORT%"=="0" set "RC=%RC_EXPORT%"
if not "%RC_BUILD%"=="0" set "RC=%RC_BUILD%"
if not "%RC_PUB%"=="0" set "RC=%RC_PUB%"

echo [%date% %time%] goods-onsale end rc=%RC% >> "%LOG%"

REM ---- refresh the admin panel now that this task finished (success OR failure) ----
REM Coalesced + lock-guarded; always exits 0 and never blocks. See scripts\notify_panel.cmd
call "%~dp0notify_panel.cmd" goods-onsale
endlocal & exit /b %RC%

:skip_export
REM Export failed (5 = window busy / other = scrape failure). Do NOT rebuild
REM goods.json from a stale xlsx and do NOT publish: the previous panel data is
REM the last known-good snapshot. rc propagates so health/panel show it.
echo [%date% %time%] skip build+publish (export rc=%RC_EXPORT%) >> "%LOG%"
echo [%date% %time%] goods-onsale end rc=%RC_EXPORT% >> "%LOG%"
call "%~dp0notify_panel.cmd" goods-onsale
endlocal & exit /b %RC_EXPORT%
