@echo off
rem Tries the microphone, the wake phrase and every brain, and says what is wrong.
set "APP=%USERPROFILE%\.friday\app"
title Checking FRIDAY
if not exist "%APP%\.venv\Scripts\python.exe" (
  echo Run setup.bat first.
  pause
  exit /b 1
)
cd /d "%APP%"
".venv\Scripts\python.exe" -m friday check
echo.
pause
