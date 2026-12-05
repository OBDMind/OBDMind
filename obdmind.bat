@echo off
rem Runs OBDMind from this folder. Double-click it (or type "obdmind") for the menu; commands
rem work too: "obdmind --link mx:auto report" in a Command Prompt here.
rem (PowerShell: .\obdmind --link mx:auto report)
if exist "%~dp0.venv\Scripts\obdmind.exe" goto run
echo OBDMind is not installed yet: double-click install.bat in this folder first.
exit /b 1
:run
"%~dp0.venv\Scripts\obdmind.exe" %*
