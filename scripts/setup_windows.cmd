@echo off
REM JobFit 초기 세팅 자동화 - 더블클릭 실행용 진입점.
REM 실제 로직은 setup_windows.ps1 (PowerShell)에 있고, 이 파일은 실행 정책 우회 래퍼일 뿐입니다.
setlocal
set SCRIPT_DIR=%~dp0
powershell -NoProfile -ExecutionPolicy Bypass -File "%SCRIPT_DIR%setup_windows.ps1" %*
endlocal
