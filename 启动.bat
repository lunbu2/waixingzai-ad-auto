@echo off
setlocal
cd /d "%~dp0"
title Etalien Booster - Auto Ads
set "PYTHONUTF8=1"
set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not exist "%PYEXE%" set "PYEXE=py -3.12"
%PYEXE% -u etalien_auto.py %*
if errorlevel 1 (
    echo.
    echo [ERROR] Python did not run properly.
    echo   1^) install Python 3.12
    echo   2^) pip install -r requirements.txt
)
echo.
echo [done] press any key to close
pause >nul
