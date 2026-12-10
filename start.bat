@echo off
rem ============================================================================
rem  W-ZERO launcher. Double-click this file, or run it from a prompt.
rem
rem  It serves the repository root over HTTP and opens the interface.
rem
rem  Why a server and not just opening index.html: Pyodide fetches its runtime
rem  and the core/ sources with fetch(), which browsers refuse over file://.
rem  Opening the HTML directly gives a permanently stuck loading screen.
rem
rem  No dependencies are needed to run the application. The server only hands
rem  over static files -- core/ is executed by Pyodide inside the browser, not
rem  by this Python. The venv is used if it exists, purely so the same
rem  interpreter serves as runs the tests.
rem
rem  Options:
rem    start.bat            serve and open the browser
rem    start.bat /noopen    serve without opening a browser (for testing)
rem ============================================================================

setlocal enabledelayedexpansion
cd /d "%~dp0"

set "TITLE=W-ZERO server"
set "PAGE=web/index.html"

set "OPEN=1"
if /i "%~1"=="/noopen" set "OPEN=0"

echo.
echo   W-ZERO  preliminary aircraft sizing
echo   ----------------------------------
echo.

rem --- 1. the files we are about to serve -------------------------------------

if not exist "web\index.html" goto :missing_files
if not exist "core\api.py"    goto :missing_files

rem --- 2. find an interpreter -------------------------------------------------
rem Prefer the project venv so the browser and the test suite agree on which
rem core/ they are looking at. Fall back to whatever is installed.

set "PY="
if exist ".venv\Scripts\python.exe" (
  set "PY=.venv\Scripts\python.exe"
  set "PYWHERE=project venv"
)
if not defined PY (
  where py >nul 2>&1 && (
    set "PY=py -3"
    set "PYWHERE=py launcher"
  )
)
if not defined PY (
  where python >nul 2>&1 && (
    set "PY=python"
    set "PYWHERE=python on PATH"
  )
)
if not defined PY goto :no_python

echo   interpreter  !PYWHERE!

rem --- 3. find a free port ----------------------------------------------------
rem 8123 first, then walk upwards. Someone may already have a server up -- the
rem dev preview uses this port too.

set "PORT="
for %%P in (8123 8124 8125 8126 8127) do (
  if not defined PORT (
    netstat -ano | findstr /r /c:":%%P .*LISTENING" >nul 2>&1
    if errorlevel 1 set "PORT=%%P"
  )
)
if not defined PORT goto :no_port

set "URL=http://localhost:!PORT!/!PAGE!"
echo   port         !PORT!
echo   address      !URL!
echo.

rem --- 4. serve ---------------------------------------------------------------
rem Its own minimised window, so this one stays free to wait for you and to
rem clean up afterwards.

start "%TITLE%" /min cmd /c "!PY! -m http.server !PORT! --bind 127.0.0.1"

rem Give it a moment to bind before the browser asks for the page, otherwise
rem the first request races the socket and shows a connection error.
ping -n 3 127.0.0.1 >nul

if "!OPEN!"=="1" (
  start "" "!URL!"
  echo   The interface is opening in your browser.
) else (
  echo   Server up. Open the address above yourself.
)
echo.
echo   First load fetches the Python runtime from a CDN, about 10 MB, so it
echo   needs an internet connection and takes a few seconds. After that it
echo   runs entirely on your machine.
echo.
echo   Also available while the server is up:
echo     !URL:index.html=design-plan.html!
echo.
echo   ----------------------------------------------------------------
echo   Press any key to stop the server and close this window.
echo   ----------------------------------------------------------------
pause >nul

echo.
echo   Stopping the server...
taskkill /FI "WINDOWTITLE eq %TITLE%*" /T /F >nul 2>&1
echo   Stopped.
goto :eof

rem --- failure paths ----------------------------------------------------------

:missing_files
echo   [error] This does not look like the W-ZERO folder.
echo.
echo   Expected to find web\index.html and core\api.py next to this script,
echo   but at least one is missing. Run start.bat from the folder it ships in
echo   rather than copying it elsewhere.
echo.
echo   Looking in: %~dp0
echo.
pause
exit /b 1

:no_python
echo   [error] No Python interpreter found.
echo.
echo   W-ZERO needs Python only to serve the files; the engineering runs in
echo   your browser. Any Python 3 will do.
echo.
echo   Install it from https://www.python.org/downloads/ and tick
echo   "Add Python to PATH" during setup, then run this again.
echo.
pause
exit /b 1

:no_port
echo   [error] Ports 8123 to 8127 are all in use.
echo.
echo   Another W-ZERO server is probably already running -- check your open
echo   windows for one titled "%TITLE%" and use that, or close it and try
echo   again.
echo.
pause
exit /b 1
