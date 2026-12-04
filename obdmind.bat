@echo off
rem Runs OBDMind from this folder: "obdmind --link mx:COM12 report" in a Command Prompt here.
rem (PowerShell: .\obdmind --link mx:COM12 report)
if exist "%~dp0.venv\Scripts\obdmind.exe" goto run
echo OBDMind is not installed yet: double-click install.bat in this folder first.
exit /b 1
:run
"%~dp0.venv\Scripts\obdmind.exe" %*
