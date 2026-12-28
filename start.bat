@echo off
title Subject Agent - keep this window open
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe goto setup
curl -s -o nul -f http://127.0.0.1:8600/health && goto open
start "" /b powershell -NoProfile -WindowStyle Hidden -Command "for($i=0;$i -lt 90;$i++){Start-Sleep 1; curl.exe -s -f -o NUL http://127.0.0.1:8600/health; if($LASTEXITCODE -eq 0){Start-Process 'http://localhost:8600'; break}}"
echo Starting Subject Agent. The page opens by itself. Close this window to stop it.
.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8600
pause
exit /b
:open
start "" http://localhost:8600
exit /b
:setup
call "%~dp0setup.bat"
