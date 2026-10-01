@echo off
cd /d "%~dp0"
echo 발표용 방사형 (디자인 HTML)
if "%~1"=="" (
  .venv\Scripts\python.exe visualization\generate_radial_design.py --overview
  start "" "visualization\output\radial_design_overview.html"
) else (
  .venv\Scripts\python.exe visualization\generate_radial_design.py --company "%~1"
  for %%f in (visualization\output\radial_design_*.html) do start "" "%%f" & goto :done
)
:done
echo.
