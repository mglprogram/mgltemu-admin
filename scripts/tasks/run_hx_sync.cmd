@echo off
REM 2026-11-24: scheduled runs must never pop a Chrome window
set "PW_UNATTENDED=1"
set "PW_HEADED=0"
REM ============================================================
REM  TEMU inventory READ-ONLY sync -- 06:30 / 12:30 / 18:30.
REM
REM  !! 2026-12-10: THIS TASK MUST NEVER WRITE STOCK !!
REM  It used to run run_hx_stock.py --all --apply, which wrote all
REM  three stores (BHY/BEL/KLS) every run. That violated the user's
REM  rule (only read stock + publish the presale panel; the user
REM  changes stock / opens presale / clears by themselves).
REM  Even though this task is Disabled, auto-repair re-enabled and
REM  ran it on 2026-12-10 06:30 -> stock was written. So the entry
REM  itself is now made read-only as a hard guarantee:
REM    call the read-only panel sync (no --apply anywhere).
REM  Log: _logs\hx-sync\sync.log
REM  NOTE: ASCII only (cmd.exe reads this file with the local codepage).
REM ============================================================
setlocal

set "PROJ=D:\AI-workplace\TEMU"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"

set "PY=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not exist "%PY%" set "PY=python"

set "LOG=%PROJ%\_logs\hx-sync\sync.log"
if not exist "%PROJ%\_logs\hx-sync" mkdir "%PROJ%\_logs\hx-sync"

echo [START] %date% %time% >> "%LOG%"
pushd "%PROJ%"
REM 2026-12-10: READ-ONLY. No --apply. No api_hx_ca3. No api_presale.
REM Reuse the same read-only sync used by TEMU-Presale-Panel-Sync:
REM it only reads the three stores and publishes the panel.
"%PY%" "%PROJ%\scripts\goods\presale_sync_readonly.py" --all --publish >> "%LOG%" 2>&1
set "RC=%ERRORLEVEL%"
popd
echo [END] %date% %time% exit=%RC% >> "%LOG%"

endlocal & exit /b %RC%
