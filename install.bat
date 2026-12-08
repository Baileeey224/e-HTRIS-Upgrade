@echo off
rem Creates the Python environment in this folder and installs the packages
cd /d "%~dp0"
python -m venv .venv || goto error
.venv\Scripts\python -m pip install -r requirements.txt || goto error
echo Done. Start the program with run.bat
pause
exit /b
:error
echo Install failed. Check that Python 3.12 is installed and on PATH.
pause
