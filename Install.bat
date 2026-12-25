@echo off
setlocal EnableExtensions DisableDelayedExpansion
title QS7 Workbench, install
set "HERE=%~dp0"
rem What another program has set for its own Python would hide ours. This counts for this window only.
set "PYTHONHOME="
set "PYTHONPATH="
echo.
echo   QS7 Workbench
echo.
if not exist "%HERE%setup\install.py" goto zipped
if not exist "%HERE%workbench\__main__.py" goto zipped

rem Look for Python 3.12 for ordinary 64-bit PCs: the usual folders, then the py launcher, then whatever is called python.exe.
:look
set "RUN="
set "TEST=import sys; sys.exit(not (sys.version_info[:2] == (3, 12) and 'AMD64' in sys.version))"
for %%P in ("%LocalAppData%\Programs\Python\Python312\python.exe" "%ProgramFiles%\Python312\python.exe" "%SystemDrive%\Python312\python.exe") do if not defined RUN if exist %%P (%%P -c "%TEST%" >nul 2>nul && set RUN=%%P)
if defined RUN goto found
echo   Looking for Python 3.12. If this takes a while, please leave the window open.
echo.
py.exe -3.12 -c "%TEST%" >nul 2>nul && set "RUN=py.exe -3.12"
if defined RUN goto found
python.exe -c "%TEST%" >nul 2>nul && set "RUN=python.exe"
if defined RUN goto found
if defined ASKED goto still

echo   This program needs Python 3.12, which is free, and this PC does not have it yet.
for /d %%D in ("%LocalAppData%\Programs\Python\Python3*" "%ProgramFiles%\Python3*") do if exist "%%~D\python.exe" echo   This PC has %%~nxD, but the program needs the 64-bit 3.12. They get along, both can stay.
echo.
echo   Your browser can get it from its makers at python.org. It is 27 MB.
echo.
echo   Press a key, and the download starts in your browser.
pause >nul
if not defined QS7_TEST_DESKTOP start "" "https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe"
echo.
echo     1. Open the file your browser gets: python-3.12.10-amd64.exe
echo     2. Click "Install Now".
echo     3. When it says "Setup was successful", close it, come back to this window and press a key.
echo.
set "ASKED=1"
pause >nul
goto look

:still
echo   Python 3.12 is not there yet. Wait until its setup says "Setup was successful", close it,
echo   and press a key here. No file python-3.12.10-amd64.exe? Then close this window and
echo   double-click Install.bat again.
echo.
set "DONE=1"
if defined QS7_TEST_NO_KEYS goto end
pause >nul
goto look

:zipped
echo   The program is still inside the zip: close this window, right-click QS7-Workbench.zip,
echo   choose Extract All, and double-click Install.bat in the folder you get.
echo.
set "DONE=1"
goto end

:found
%RUN% "%HERE%setup\install.py" --from-bat
set "DONE=%ERRORLEVEL%"
echo.

:end
if not defined QS7_TEST_DESKTOP pause
exit /b %DONE%
