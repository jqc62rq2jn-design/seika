@echo off
setlocal
cd /d "%~dp0"

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0fill-belche-matsue-templates.ps1"
set "exitCode=%ERRORLEVEL%"

echo.
if "%exitCode%"=="0" (
    echo Matsue template update finished.
) else (
    echo Matsue template update failed. ExitCode=%exitCode%
)

pause
exit /b %exitCode%
