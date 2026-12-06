@echo off
rem OBDMind setup for Windows: double-click this file, or run "install" in this folder.
rem Makes a private Python environment in .venv and installs OBDMind into it.
rem It includes the OBDMind window (double-click obdmind.bat). "install mcp" also installs the MCP
rem server, so AI assistants (Claude) can use OBDMind.
setlocal
cd /d "%~dp0"
set "TARGET=.[ui]"
if /i "%~1"=="mcp" set "TARGET=.[ui,mcp]"

set "CHECK=import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
set "PY=py -3"
py -3 -c "%CHECK%" >nul 2>&1 && goto havepy
set "PY=python"
python -c "%CHECK%" >nul 2>&1 && goto havepy
echo.
echo Python 3.10 or newer was not found.
echo.
echo  1. Download Python from https://www.python.org/downloads/
echo  2. Run the installer and tick "Add python.exe to PATH" on its first screen.
echo  3. Run this file again.
echo.
pause
exit /b 1

:havepy
echo Setting up OBDMind with %PY% ...
if exist ".venv\Scripts\python.exe" goto venvok
%PY% -m venv .venv || goto failed
:venvok
".venv\Scripts\python.exe" -m pip install --quiet --upgrade pip || goto failed
".venv\Scripts\python.exe" -m pip install --quiet -e "%TARGET%" || goto failed
if /i "%~1"=="mcp" echo The MCP server for AI assistants is installed too: see docs\ai-agents.md.

echo.
echo OBDMind is installed. Double-click obdmind.bat to open it (pick the simulated
echo car to try it without an adapter). Or type, for a report in your browser:
echo.
echo     obdmind --link sim:demo report
echo.
echo Type that in a Command Prompt opened in this folder:
echo     %CD%
echo.
pause
exit /b 0

:failed
echo.
echo Setup failed: see the messages above. Check the internet connection and run this file again.
echo.
pause
exit /b 1
