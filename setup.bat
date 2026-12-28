@echo off
title Subject Agent setup
cd /d "%~dp0"
echo Setting up Subject Agent. The first time takes a few minutes.
echo.

set "PY=py -3.12"
%PY% --version >nul 2>&1 && goto python_ok
set "PY=%LocalAppData%\Programs\Python\Python312\python.exe"
if exist "%PY%" goto python_found
echo Installing Python 3.12...
winget install -e --id Python.Python.3.12 --scope user --accept-source-agreements --accept-package-agreements
if not exist "%PY%" goto failed
:python_found
set PY="%PY%"
:python_ok

if not exist .venv\Scripts\python.exe %PY% -m venv .venv
if not exist .venv\Scripts\python.exe goto failed
echo Installing the app's parts...
.venv\Scripts\python -m pip install -q --disable-pip-version-check -r requirements.txt || goto failed
.venv\Scripts\python -m app.setup || goto failed
echo.
echo Done. Double-click the "Subject Agent" icon on your desktop to open the app.
pause
exit /b 0

:failed
echo.
echo Setup did not finish. Send a photo of this window to the person who shared the app.
pause
exit /b 1
