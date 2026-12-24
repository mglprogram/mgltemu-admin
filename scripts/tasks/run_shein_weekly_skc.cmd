@echo off
REM ============================================================
REM  SHEIN weekly SKC refresh + auto-include in stock management
REM  Trigger: Monday 07:40 (Windows Task Scheduler)
REM  Task name: TEMU-SHEIN- weekly-SKC-Refresh
REM
REM  1) SHEIN OpenAPI -> temu-admin/public/data/shein-goods.json
REM     (product/query + spu-info + query-sku-sales + stock-query)
REM  2) build_export_api.py -> data/shein-export/merchant-stock-export-*-api.xlsx
REM     (same 13 columns as official export, newly listed SKCs included)
REM  3) run_shein_pool.py --strategy v34 --apply --push
REM     (refresh stocks, compute, apply, readback, push Feishu)
REM
REM  ASCII-only: cmd.exe reads .cmd as GBK.
REM ============================================================
setlocal EnableExtensions

set "WORKDIR=D:\AI-workplace\TEMU"
set "LOGDIR=%WORKDIR%\_logs\shein-weekly-skc"
if not exist "%LOGDIR%" mkdir "%LOGDIR%"

set "PY="
where py >nul 2>&1 && set "PY=py -3"
if not defined PY where python >nul 2>&1 && set "PY=python"
if not defined PY (
  echo [FATAL] python not found >> "%LOGDIR%\run_fatal.log"
  exit /b 90
)

for /f %%i in ('%PY% -c "import datetime;print(datetime.date.today().strftime('%%Y%%m%%d'))"') do set "D=%%i"
if not defined D set "D=unknown"
set "LOG=%LOGDIR%\run_%D%.log"

cd /d "%WORKDIR%"
set "PYTHONIOENCODING=utf-8"
echo [START] %DATE% %TIME% >> "%LOG%"

echo ---- [1/3] OpenAPI export shein-goods.json >> "%LOG%"
%PY% "%WORKDIR%\scripts\goods\fetch_shein_sales.py" --no-publish >> "%LOG%" 2>&1
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
  echo [END] %DATE% %TIME% exit=%RC% at step 1 >> "%LOG%"
  endlocal & exit /b %RC%
)

echo ---- [2/3] build merchant-stock-export-*-api.xlsx >> "%LOG%"
%PY% "%WORKDIR%\scripts\goods\build_export_api.py" >> "%LOG%" 2>&1
set "RC=%ERRORLEVEL%"
if not "%RC%"=="0" (
  echo [END] %DATE% %TIME% exit=%RC% at step 2 >> "%LOG%"
  endlocal & exit /b %RC%
)

echo ---- [3/3] stock management apply (BD+BAN+BS+BE) >> "%LOG%"
%PY% "%WORKDIR%\scripts\goods\run_shein_pool.py" --stores BD,BAN,BS,BE --policy v2 --store-daily auto --export api --strategy v34 --apply --push >> "%LOG%" 2>&1
set "RC=%ERRORLEVEL%"

echo [END] %DATE% %TIME% exit=%RC% >> "%LOG%"
endlocal & exit /b %RC%
