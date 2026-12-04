@echo off
REM One-click run of the Aaryatech public data engine (Windows).
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo The virtual environment was not found. Follow "First-time setup" in public_data_engine\README.md
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m public_data_engine run %*
echo.
echo Finished. Open public_data\reports\data_quality_latest.md for the result.
pause
