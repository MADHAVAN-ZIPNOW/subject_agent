@echo off
cd /d %~dp0
start "" http://localhost:8600
.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8600
