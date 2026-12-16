@echo off
rem Nimwing for Windows - Your AI has hands now.
setlocal
set "ROOT=%~dp0.."
if "%~1"=="" goto gui
if /i "%~1"=="bar" goto gui
if /i "%~1"=="register-clients" goto clients
"%ROOT%\runtime\python\python.exe" -I -m nimwing %*
exit /b %errorlevel%
:clients
"%ROOT%\runtime\python\python.exe" -I "%ROOT%\scripts\nimwing_clients.py" --python "%ROOT%\runtime\python\python.exe" %2 %3 %4 %5 %6 %7 %8 %9
exit /b %errorlevel%
:gui
start "" "%ROOT%\runtime\python\pythonw.exe" -I -m nimwing bar
