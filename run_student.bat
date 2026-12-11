@echo off
REM PUBLIC student chat (no login) -> http://localhost:8000
python -m uvicorn app.student_app:app --host 0.0.0.0 --port 8000
