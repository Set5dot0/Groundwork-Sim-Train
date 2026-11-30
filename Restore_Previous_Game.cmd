@echo off
setlocal DisableDelayedExpansion
set "RAILWAY_SCRIPT=%~dp0Railway_Shuttle.ps1"
if not exist "%RAILWAY_SCRIPT%" (
    echo Right-click the railway ZIP and choose Extract All. Run this command from the extracted folder.
    pause
    exit /b 1
)
set "RAILWAY_POWERSHELL=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if exist "%SystemRoot%\Sysnative\WindowsPowerShell\v1.0\powershell.exe" set "RAILWAY_POWERSHELL=%SystemRoot%\Sysnative\WindowsPowerShell\v1.0\powershell.exe"
"%RAILWAY_POWERSHELL%" -NoLogo -NoProfile -STA -ExecutionPolicy Bypass -File "%RAILWAY_SCRIPT%" -Mode Restore %*
set "RAILWAY_RESULT=%ERRORLEVEL%"
pause
exit /b %RAILWAY_RESULT%
