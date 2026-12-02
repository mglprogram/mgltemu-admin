@echo off
REM 2026-11-24: scheduled runs must never pop a Chrome window
set "PW_UNATTENDED=1"
set "PW_HEADED=0"
REM ============================================================
REM  Stock-Track evening refresh (evening, 20:30)
REM
REM  History:
REM    2026-11-11  created: refresh the Lingxing total-stock
REM                numbers once more in the evening.
REM    2026-12-02  briefly switched to `--source nine` ("update the
REM                nine board only"), then ROLLED BACK per user
REM                order: refresh the ten board AND sync nine.
REM                => both boards are refreshed again (--source all).
REM
REM  Why a separate task instead of a third run of
REM  run_temu_stock_track.cmd:
REM    * that pipeline takes ~31 min (Powerwarehouse 58 pages,
REM      ~28 min of reference numbers), so a 20:30 start would
REM      finish around 21:00 -- too late for an evening look;
REM    * the evening only needs a light re-pull (~30 s).
REM
REM  What this task does (two steps, ~30 s):
REM    1) fetch_linxing_stock.py  -- LM739 detail -> linxing-stock.json
REM       Required: the TEN board is GENERATED from Lingxing
REM       (build_ten_from_linxing) and the page's "total stock"
REM       column is Lingxing-only.
REM    2) fetch_stock_track.py --source all --keep-others
REM       Re-pulls NINE from the TTSA-9 board and rebuilds TEN
REM       from the Lingxing json of step 1. Both boards refreshed.
REM
REM  NOT run here on purpose: fetch_pw_stock.py (58 pages, ~2.5 min).
REM  CA3 / Kansas keep their 17:30 numbers until tomorrow -- they are
REM  a separate warehouse source, not "Lingxing total stock".
REM
REM  Log: D:\AI-workplace\TEMU\_logs\stock-lx-evening\evening.log
REM  Keep this file ASCII-only (cmd.exe reads it as GBK).
REM ============================================================
setlocal

set "WORKDIR=D:\AI-workplace\TEMU"
cd /d "%WORKDIR%"
if errorlevel 1 exit /b 1

set "LOGDIR=%WORKDIR%\_logs\stock-lx-evening"
if not exist "%LOGDIR%" mkdir "%LOGDIR%"
set "LOG=%LOGDIR%\evening.log"

set "PY="
for %%P in (python.exe) do if not defined PY set "PY=%%~$PATH:P"
if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" set "PY=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not defined PY (
  echo [%date% %time%] ERROR python not found >> "%LOG%"
  exit /b 1
)

set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1

echo. >> "%LOG%"
echo [%date% %time%] evening-lingxing start >> "%LOG%"

REM ---- 1) Lingxing LM739 detail (feeds the "linxing" tab) ----
echo [%date% %time%] linxing-stock start >> "%LOG%"
"%PY%" -X utf8 "%WORKDIR%\scripts\goods\fetch_linxing_stock.py" >> "%LOG%" 2>&1
set "RC_LX=%ERRORLEVEL%"
echo [%date% %time%] linxing-stock end rc=%RC_LX% >> "%LOG%"

REM ---- 2) refresh BOTH boards (nine + ten) ----
REM 2026-12-02 final order (translated): roll back, i.e. update the ten
REM board AND keep the nine board in sync.
REM => --source all. Nine is re-pulled from the TTSA-9 board AND ten is
REM    rebuilt from the Lingxing json fetched in step 1. Both boards get
REM    their evening refresh; neither goes stale after 17:30.
REM
REM --keep-others is harmless here (nothing is missing when source=all)
REM but stays so a future switch back to a single source cannot silently
REM wipe the other board -- verified 2026-12-02: `--source nine` alone
REM left sources=[nine] only and ten's 115 rows vanished.
REM
REM No --wait-fresh: without it the script takes the board's current
REM version immediately instead of polling up to 8 minutes.
echo [%date% %time%] stock-track all start >> "%LOG%"
"%PY%" -X utf8 "%WORKDIR%\scripts\goods\fetch_stock_track.py" --source all --keep-others >> "%LOG%" 2>&1
set "RC_ST=%ERRORLEVEL%"
echo [%date% %time%] stock-track all end rc=%RC_ST% >> "%LOG%"

REM Both steps must succeed: a stale Lingxing number on the panel is
REM exactly what this task exists to prevent.
set "RC=%RC_LX%"
if not "%RC_ST%"=="0" set "RC=%RC_ST%"
if not "%RC%"=="0" (
  echo [%date% %time%] evening-lingxing FAILED rc=%RC% >> "%LOG%"
) else (
  echo [%date% %time%] evening-lingxing ok >> "%LOG%"
)

REM store RC before calling the hook: notify_panel always returns 0
call "%~dp0notify_panel.cmd" stock-lx-evening
endlocal & exit /b %RC%
