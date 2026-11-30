@echo off
setlocal DisableDelayedExpansion
if not exist "%~dp0Install_Main_Railway_Map.ps1" (
    echo Extract All from the ZIP first, then run this launcher from the extracted folder.
    pause
    exit /b 1
)
set "RAIL_MAP_POWERSHELL=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if exist "%SystemRoot%\Sysnative\WindowsPowerShell\v1.0\powershell.exe" set "RAIL_MAP_POWERSHELL=%SystemRoot%\Sysnative\WindowsPowerShell\v1.0\powershell.exe"
"%RAIL_MAP_POWERSHELL%" -NoLogo -NoProfile -STA -ExecutionPolicy Bypass -File "%~dp0Install_Main_Railway_Map.ps1" %*
set "RAIL_MAP_EXIT=%errorlevel%"
pause
exit /b %RAIL_MAP_EXIT%
