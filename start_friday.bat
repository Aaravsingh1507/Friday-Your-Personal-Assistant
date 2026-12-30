@echo off
rem Starts Friday in the background, or calls her if she is already running.
set "APP=%USERPROFILE%\.friday\app"
if not exist "%APP%\.venv\Scripts\pythonw.exe" (
  echo Run setup.bat first.
  pause
  exit /b 1
)
start "" "%APP%\.venv\Scripts\pythonw.exe" "%APP%\friday_background.pyw"
