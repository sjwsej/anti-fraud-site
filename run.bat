@echo off
setlocal
set PROJECT_DIR=%~dp0
set PYTHON="C:\Users\rench\.workbuddy\binaries\python\versions\3.13.12\python.exe"
cd /d "%PROJECT_DIR%"
echo ============================================
echo  Anti-Fraud Learning Site - starting...
echo  Open in browser: http://localhost:8501
echo  First run: go to Admin page, click "Manual Crawl"
echo  Press Ctrl+C to stop
echo ============================================
%PYTHON% -m streamlit run app.py --server.port 8501
endlocal
pause
