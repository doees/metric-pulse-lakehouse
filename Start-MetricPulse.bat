@echo off
setlocal
cd /d "%~dp0"

set "VENV_PY=%LOCALAPPDATA%\metric-pulse-venv\Scripts\python.exe"
if not exist "%VENV_PY%" (
    echo [MetricPulse] Creating local SSD Python 3.11 venv at %LOCALAPPDATA%\metric-pulse-venv ...
    python -m venv "%LOCALAPPDATA%\metric-pulse-venv"
    "%VENV_PY%" -m pip install --upgrade pip
    "%VENV_PY%" -m pip install -r requirements.txt
)

if not exist "data\metric_pulse.duckdb" (
    echo [MetricPulse] Materializing Medallion Lakehouse + 14 Data Quality Contracts...
    "%VENV_PY%" -m src.pipeline
)

if not exist "reports\evals_report.json" (
    echo [MetricPulse] Running 25 Golden + 10 Red-Team Evals Benchmark...
    "%VENV_PY%" -m src.evals_benchmark
)

echo [MetricPulse] Launching FastAPI on http://127.0.0.1:8002 ...
start "MetricPulse API" "%VENV_PY%" -m uvicorn api.main:app --host 0.0.0.0 --port 8002

timeout /t 3 /nobreak >nul
echo [MetricPulse] Launching Streamlit Studio on http://127.0.0.1:8502 ...
start "MetricPulse Studio" "%VENV_PY%" -m streamlit run dashboard/app.py --server.address 0.0.0.0 --server.port 8502 --server.headless true

echo [MetricPulse] Running in background. Close those two terminal windows to stop.
endlocal
