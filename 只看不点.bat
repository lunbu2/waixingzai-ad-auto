@echo off
setlocal
cd /d "%~dp0"
title Etalien Booster - Probe Only (no click)
set "PYTHONUTF8=1"
set "PYEXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not exist "%PYEXE%" set "PYEXE=py -3.12"
%PYEXE% -u etalien_auto.py probe 5
echo.
echo [done] press any key to close
pause >nul
