@echo off
setlocal
cd /d "%~dp0"

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0check-belche-matsue.ps1"
set "checkExit=%ERRORLEVEL%"

echo.
if "%checkExit%"=="0" (
    echo Matsue check finished: all OK.
) else (
    echo Matsue check finished: NG found.
)

echo.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0fill-belche-matsue-templates.ps1"
set "fillExit=%ERRORLEVEL%"

echo.
if "%fillExit%"=="0" (
    echo Matsue template update finished.
) else (
    echo Matsue template update failed. ExitCode=%fillExit%
)

if not "%fillExit%"=="0" (
    set "exitCode=%fillExit%"
) else (
    set "exitCode=%checkExit%"
)

pause
exit /b %exitCode%
