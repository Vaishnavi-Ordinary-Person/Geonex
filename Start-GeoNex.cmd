@echo off
setlocal
cd /d "%~dp0"
title GeoNex - local server
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo Missing .venv. Place this launcher in the project folder containing .venv and backend.
  goto fail
)
for %%F in (backend\main.py backend\environment_report.py backend\fonts\Inter-Regular.ttf backend\fonts\Inter-Bold.ttf web\phase5\dashboard\reports\index.html backend\impact_engine.py backend\reference_validation.py web\phase5\dashboard\impact\index.html backend\download_pair.py backend\preprocess.py backend\detect.py web\phase5\index.html) do (
  if not exist "%%F" (
    echo Missing %%F. Extract the Phase 9 ZIP into your existing Phase 8 project folder.
    goto fail
  )
)
"%PY%" -c "import fastapi, uvicorn; from pydantic import model_validator" >nul 2>&1
if errorlevel 1 (
  echo Installing FastAPI, Uvicorn and Pydantic in the project environment...
  "%PY%" -m pip install --timeout 120 "fastapi>=0.115,<1" "uvicorn>=0.30,<1" "pydantic>=2,<3"
  if errorlevel 1 goto fail
)
"%PY%" -c "from scipy import ndimage; from shapely import segmentize, make_valid, transform" >nul 2>&1
if errorlevel 1 (
  echo Installing SciPy and Shapely in the project environment...
  "%PY%" -m pip install --only-binary=:all: --timeout 120 "scipy>=1.10,<2" "shapely>=2.0,<3"
  if errorlevel 1 goto fail
)
"%PY%" -c "from reportlab.pdfgen import canvas; from reportlab.pdfbase.ttfonts import TTFont" >nul 2>&1
if errorlevel 1 (
  echo Installing ReportLab for local PDF reports...
  "%PY%" -m pip install --only-binary=:all: --timeout 120 "reportlab>=4.2,<5"
  if errorlevel 1 goto fail
)
echo Starting GeoNex. Keep this window open.
echo After application startup completes, visit http://127.0.0.1:8765/dashboard/reports/
echo Press Ctrl+C here to stop the server.
"%PY%" -u backend\main.py
if errorlevel 1 goto fail
exit /b 0
:fail
echo GeoNex stopped. Read the message above.
pause
exit /b 1
