@echo off
cd /d "%~dp0"
echo JobFit 원형 방사형 그래프 생성 (계층 아님)
if "%~1"=="" (
  .venv\Scripts\python.exe visualization\generate_radial_design.py --max-jobs 420
  start "" "visualization\output\radial_graph.html"
) else (
  .venv\Scripts\python.exe visualization\generate_radial_design.py --company "%~1"
  start "" "visualization\output\radial_graph.html"
)
echo.
