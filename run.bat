@echo off
rem Windows launcher: creates a virtual environment on first run, then starts the journal.
rem Usage: run.bat [options]     e.g.  run.bat --lan      run.bat --demo
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo First run: creating virtual environment...
  python -m venv .venv || (echo Python 3.10+ is required: https://www.python.org/downloads/ & pause & exit /b 1)
  .venv\Scripts\python.exe -m pip install --quiet --upgrade pip
  .venv\Scripts\python.exe -m pip install --quiet -r requirements.txt
  .venv\Scripts\python.exe -m pip install --quiet -r requirements-mt5.txt 2>nul
)
.venv\Scripts\python.exe dashboard.py --open %*
pause
