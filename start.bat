@echo off
title TCM Query System  [build P12.1]
cd /d %~dp0
echo ============================================================
echo   TCM Query System  [build P10]  starting local service ...
echo   A browser window will open automatically.
echo   Close this window to stop the service.
echo ============================================================
echo.
if not exist tcm.kuzu (
  echo First run: building local database from data\ ... about 20 seconds, once only.
  python tcm.py init
  python tcm.py import --dir data
  echo.
)
python serve.py
if errorlevel 1 (
  echo.
  echo  Start failed. Common causes:
  echo    1^) kuzu not installed:
  echo       pip install kuzu -i https://mirrors.aliyun.com/pypi/simple/
  echo    2^) database not initialized:
  echo       python tcm.py init
  echo       python tcm.py import --dir data
  echo.
  pause
)
