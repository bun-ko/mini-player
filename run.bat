@echo off
cd /d "%~dp0"
set "PYTHON=%~dp0.venv\Scripts\python.exe"

if not exist "%PYTHON%" (
    where py >nul 2>&1
    if not errorlevel 1 (
        py -3 -m venv "%~dp0.venv"
    ) else (
        where python >nul 2>&1
        if errorlevel 1 (
            echo Python was not found. Install Python 3 and try again.
            pause
            exit /b 1
        )
        python -m venv "%~dp0.venv"
    )
)

if not exist "%PYTHON%" (
    echo Failed to create the virtual environment.
    pause
    exit /b 1
)

"%PYTHON%" -c "import PySide6, mutagen" >nul 2>&1
if errorlevel 1 (
    echo Installing application dependencies...
    "%PYTHON%" -m pip install -r "%~dp0requirements.txt"
    if errorlevel 1 (
        echo Failed to install application dependencies.
        pause
        exit /b 1
    )
)

"%PYTHON%" "%~dp0main.py"
if errorlevel 1 (
    echo.
    echo The application could not be started.
    pause
)