@echo off
cd /d "%~dp0"
title Setting up FRIDAY
py -3 -c "import sys" >nul 2>nul
if errorlevel 1 (python setup_friday.py %*) else (py -3 setup_friday.py %*)
if errorlevel 1 goto done
rem Python from the Microsoft Store keeps its registry changes to itself, so log-in start is set here as well.
set "APP=%USERPROFILE%\.friday\app"
echo %* | find "--no-start" >nul
if not errorlevel 1 goto done
if exist "%APP%\.venv\Scripts\pythonw.exe" reg add "HKCU\Software\Microsoft\Windows\CurrentVersion\Run" /v FRIDAY /t REG_SZ /d "\"%APP%\.venv\Scripts\pythonw.exe\" \"%APP%\friday_background.pyw\"" /f >nul
if exist "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\FRIDAY.vbs" del "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\FRIDAY.vbs"
:done
pause
