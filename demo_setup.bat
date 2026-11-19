@echo off
chcp 65001 >nul
rem 시연 준비: 시연 계정 + 직군별 예시 지원자 자동 입력 (scripts\demo_seed.py)
rem 지우기: demo_setup.bat --reset
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (set PY=.venv\Scripts\python.exe) else (set PY=python)
%PY% scripts\demo_seed.py %*
pause
