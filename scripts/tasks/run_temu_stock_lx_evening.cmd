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
REM    2026-12-02  USER ORDER: "cancel refreshing Lingxing,
REM                change it to updating the NINE-board data".
REM                => step 2 now runs `--source nine` (was `all`).
REM
REM  Why a separate task instead of a third run of
REM  run_temu_stock_track.cmd:
REM    * that pipeline takes ~31 min (Powerwarehouse 58 pages,
REM      ~28 min of reference numbers), so a 20:30 start would
REM      finish around 21:00 -- too late for an evening look;
REM    * the evening only needs a light re-pull (~30 s).
REM
REM  What this task does now (two steps, ~30 s):
REM    1) fetch_linxing_stock.py  -- LM739 detail -> linxing-stock.json
REM       KEPT ON PURPOSE even though the user said "cancel
REM       Lingxing": the TEN board is generated FROM Lingxing
REM       (build_ten_from_linxing), and the page's "total stock"
REM       column is Lingxing-only. Dropping it would blank both.
REM       The user chose "nine-board only, keep Lingxing as the
REM       data source for ten" after being shown this trade-off.
REM    2) fetch_stock_track.py --source nine
REM       Re-pulls the NINE board only. TEN is still rebuilt
REM       from the Lingxing data fetched in step 1 (that is how
REM       build_ten_from_linxing works), so ten does not go stale
REM       -- but we no longer do a full `--source all` re-grab.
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

REM ---- 2) re-pull the NINE board (2026-12-02 user order) ----
REM Was --source all. Now only nine: the user asked for "update the
REM nine-board data" instead of "refresh Lingxing". Ten is still
REM rebuilt from the Lingxing json fetched in step 1 (that is what
REM build_ten_from_linxing does), so nothing goes stale.
REM
REM --keep-others IS MANDATORY here. Without it a single-source run
REM OVERWRITES the whole file and the ten board disappears -- verified
REM on 2026-12-02: `--source nine` alone left sources=[nine] only,
REM ten's 115 rows vanished. With --keep-others the previous ten is
REM carried over verbatim (it keeps its own generatedAt).
REM
REM No --wait-fresh: without it the script takes the board's current
REM version immediately instead of polling up to 8 minutes.
echo [%date% %time%] stock-track nine start >> "%LOG%"
"%PY%" -X utf8 "%WORKDIR%\scripts\goods\fetch_stock_track.py" --source nine --keep-others >> "%LOG%" 2>&1
set "RC_ST=%ERRORLEVEL%"
echo [%date% %time%] stock-track nine end rc=%RC_ST% >> "%LOG%"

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
