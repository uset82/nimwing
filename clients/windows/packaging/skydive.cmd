@echo off
rem Nimwing for Windows (temporary skydive CLI compatibility alias)
setlocal
set "ROOT=%~dp0.."
if "%~1"=="" goto gui
if /i "%~1"=="bar" goto gui
"%ROOT%\runtime\python\python.exe" -I -m freefall.skydive %*
exit /b %errorlevel%
:gui
start "" "%ROOT%\runtime\python\pythonw.exe" -I -m nimwing bar
