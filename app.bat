@echo off
REM Double-click friendly wrapper around app.ps1.
REM   app.bat            -> start the UI
REM   app.bat stop       -> stop it
REM   app.bat restart
REM   app.bat status
set "ACTION=%~1"
if "%ACTION%"=="" set "ACTION=start"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0app.ps1" %ACTION% %2 %3 %4
if /I "%ACTION%"=="start" pause
