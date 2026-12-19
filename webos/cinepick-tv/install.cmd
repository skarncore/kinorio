@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist "%~dp0install.ps1" (
  echo install.ps1 not found
  pause
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
set STATUS=%ERRORLEVEL%
echo.
pause
exit /b %STATUS%
