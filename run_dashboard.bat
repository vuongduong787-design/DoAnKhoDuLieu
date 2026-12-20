@echo off
chcp 65001 >nul
title DW_TrafficAccident - Web Dashboard ^& ML Demo

echo ======================================================================
echo   KHO DU LIEU TAI NAN GIAO THONG (GALAXY-SNOWFLAKE + OLAP + ML)
echo ======================================================================

:: Check if MySQL (port 3306) is running; if not, start XAMPP MySQL automatically
netstat -ano | findstr ":3306 " | findstr "LISTENING" >nul 2>&1
if errorlevel 1 (
    if exist "C:\xampp\mysql\bin\mysqld.exe" (
        echo [1/2] Dang khoi dong MySQL Server tu XAMPP...
        start "XAMPP_MySQL" /MIN "C:\xampp\mysql\bin\mysqld.exe" --defaults-file="C:\xampp\mysql\bin\my.ini" --standalone
        timeout /t 4 /nobreak >nul
    ) else (
        echo [!] Khong tim thay C:\xampp\mysql\bin\mysqld.exe - Dashboard se dung Offline Cache neu MySQL chua bat.
    )
) else (
    echo [1/2] MySQL Server tren cong 3306 da san sang.
)

echo [2/2] Dang khoi dong Web Dashboard tai http://127.0.0.1:5000 ...
start "" "http://127.0.0.1:5000"
"%~dp0.venv\Scripts\python.exe" "%~dp0app\app.py"
pause
