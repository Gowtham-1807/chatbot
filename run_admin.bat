@echo off
REM STAFF console (login required) -> http://localhost:8001
python -m uvicorn app.admin_app:app --host 127.0.0.1 --port 8001
