@echo off
rem Starts QS7 Workbench without the icon on the desktop. It looks first whether all of it is there, because the program itself could not say so.
setlocal EnableExtensions DisableDelayedExpansion
set "HERE=%~dp0"
if not exist "%HERE%.venv\done" goto missing
pushd "%HERE%" || goto missing
".venv\Scripts\python.exe" -E -c "import workbench.__main__, mido, rtmidi" >nul 2>nul || goto missing
start "" ".venv\Scripts\pythonw.exe" -E -m workbench
exit /b 0

:missing
echo.
echo   QS7 Workbench is not installed yet, or a part of it is missing: double-click Install.bat in this folder.
echo.
if not defined QS7_TEST_DESKTOP pause
exit /b 1
