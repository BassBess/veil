@echo off
setlocal DisableDelayedExpansion
if not exist "%~dp0Veil.exe" goto missing
if not exist "%~dp0py\python.exe" goto missing
if not exist "%~dp0setup.py" goto missing
if not exist "%~dp0runtime.json" goto missing
echo Checking Veil and its bundled models. First launch may take a moment.
set "ORT_DISABLE_TELEMETRY=1"
"%~dp0py\python.exe" -I -B -X utf8 "%~dp0setup.py"
if errorlevel 1 goto setupfailed
start "" "%~dp0Veil.exe"
if errorlevel 1 goto startfailed
exit /b 0

:missing
echo VEIL-PACKAGE: Files are missing. Extract the entire ZIP again to a short local folder, such as C:\Veil.
goto failed
:setupfailed
echo VEIL-STARTUP: Setup stopped. Share the VEIL error code above with support.
goto failed
:startfailed
echo VEIL-DESKTOP: Veil could not start. Check that Microsoft Edge WebView2 Runtime is installed.
:failed
pause
exit /b 1
