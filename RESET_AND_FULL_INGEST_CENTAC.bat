@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Virtual environment not found. First create it and install requirements.
  pause
  exit /b 1
)
echo.
echo IMPORTANT: Close run_student.bat, run_admin.bat, and run_sync_worker.bat first.
echo This operation backs up the old knowledge base, then rebuilds it from the live CENTAC website.
echo.
".venv\Scripts\python.exe" clean_start_sync.py
set RESULT=%ERRORLEVEL%
echo.
if not "%RESULT%"=="0" echo Operation did not complete successfully. Read the message above.
pause
exit /b %RESULT%
