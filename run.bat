@echo off
title Sistem Analisa Pareto & Tren Toko
echo Memulai Sistem Analisa Pareto & Tren Toko...
cd /d "%~dp0"

:: 0. Cek Virtual Environment lokal proyek (.venv)
if exist "%~dp0.venv\Scripts\pythonw.exe" (
    start "" "%~dp0.venv\Scripts\pythonw.exe" main.py
    exit /b 0
)
if exist "%~dp0.venv\Scripts\python.exe" (
    start "" "%~dp0.venv\Scripts\python.exe" main.py
    exit /b 0
)

:: 1. Cek Python Laragon
if exist "C:\laragon\bin\python\python-3.10\pythonw.exe" (
    start "" "C:\laragon\bin\python\python-3.10\pythonw.exe" main.py
    exit /b 0
)
if exist "C:\laragon\bin\python\python-3.10\python.exe" (
    start "" "C:\laragon\bin\python\python-3.10\python.exe" main.py
    exit /b 0
)

:: 2. Cek pythonw di PATH
where pythonw >nul 2>nul
if %ERRORLEVEL% equ 0 (
    start "" pythonw main.py
    exit /b 0
)

:: 3. Cek python di PATH
where python >nul 2>nul
if %ERRORLEVEL% equ 0 (
    start "" python main.py
    exit /b 0
)

:: 4. Cek py launcher
where py >nul 2>nul
if %ERRORLEVEL% equ 0 (
    start "" py -3 main.py
    exit /b 0
)

echo.
echo ========================================================
echo  [PERINGATAN] Python belum terdeteksi di komputer ini!
echo ========================================================
echo  Pastikan Python 3.10+ telah terinstal dan terdaftar di PATH.
echo ========================================================
echo.
pause

