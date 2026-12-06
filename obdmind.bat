@echo off
rem Runs OBDMind from this folder.
rem   Double-click it (or type "obdmind" alone): opens the OBDMind window (buttons).
rem   With a command: the command line, e.g. "obdmind --link mx:auto report" in a Command Prompt here.
rem   (PowerShell: .\obdmind --link mx:auto report)
if exist "%~dp0.venv\Scripts\obdmind.exe" goto installed
echo OBDMind is not installed yet: double-click install.bat in this folder first.
pause
exit /b 1
:installed
if not "%~1"=="" goto command
"%~dp0.venv\Scripts\python.exe" -c "import webview" >nul 2>&1 || "%~dp0.venv\Scripts\python.exe" -m pip install --quiet -e "%~dp0.[ui]"
start "" "%~dp0.venv\Scripts\pythonw.exe" -m obdmind ui
exit /b 0
:command
"%~dp0.venv\Scripts\obdmind.exe" %*
