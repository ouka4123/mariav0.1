@echo off
setlocal

rem Double-click launcher for the Django development server on Windows.
rem %~dp0 is the folder containing this batch file.

cd /d "%~dp0"
set "PYTHON=%~dp0.venv\Scripts\python.exe"

if not exist "%PYTHON%" (
    echo [ERROR] Python virtual environment not found:
    echo         %PYTHON%
    echo.
    echo Create it with: py -m venv .venv
    echo Then install dependencies with: .venv\Scripts\python.exe -m pip install -r requirements.txt
    echo.
    pause
    exit /b 1
)

echo Starting Maira Bijouterie at http://127.0.0.1:8000
echo Press Ctrl+C to stop the server.
echo.

"%PYTHON%" manage.py runserver
set "STATUS=%ERRORLEVEL%"

echo.
echo Django stopped with exit code %STATUS%.
pause
exit /b %STATUS%
