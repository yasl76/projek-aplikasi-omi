@echo off
title Install Dependensi Aplikasi Pareto
echo ========================================================
echo  Menginstall library pendukung untuk Aplikasi Pareto...
echo ========================================================
echo.
cd /d "%~dp0"

:: Cek Python Laragon atau Python sistem
set "PY_CMD="

if exist "C:\laragon\bin\python\python-3.10\python.exe" (
    set "PY_CMD=C:\laragon\bin\python\python-3.10\python.exe"
) else (
    where python >nul 2>nul
    if %ERRORLEVEL% equ 0 (
        set "PY_CMD=python"
    ) else (
        where py >nul 2>nul
        if %ERRORLEVEL% equ 0 (
            set "PY_CMD=py -3"
        )
    )
)

if "%PY_CMD%"=="" (
    echo [ERROR] Python tidak ditemukan!
    echo Silakan install Python terlebih dahulu dan centang "Add Python to PATH".
    pause
    exit /b 1
)

echo Menggunakan Python: %PY_CMD%
echo.
%PY_CMD% -m pip install --upgrade pip
%PY_CMD% -m pip install -r requirements.txt

echo.
echo ========================================================
echo  Instalasi selesai! Anda sekarang bisa menjalankan run.bat
echo ========================================================
pause
