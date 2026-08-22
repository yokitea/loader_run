@echo off
setlocal
chcp 65001 >nul
set PYTHONIOENCODING=utf-8

echo ===================================================
echo LoaderFlow Windows Build Script
echo ===================================================
echo.
echo Please ensure Python 3 and Node.js are installed.
echo This script will download FFmpeg for Windows, build
echo the frontend, and compile everything into an .exe
echo.
pause

set PYTHON_CMD=python
py -3.11 -V >nul 2>&1 && set PYTHON_CMD=py -3.11
if "%PYTHON_CMD%"=="python" (
    py -3.12 -V >nul 2>&1 && set PYTHON_CMD=py -3.12
)
if "%PYTHON_CMD%"=="python" (
    py -3.10 -V >nul 2>&1 && set PYTHON_CMD=py -3.10
)

echo Using Python runtime: %PYTHON_CMD%
echo.

%PYTHON_CMD% build.py
if %ERRORLEVEL% NEQ 0 (
    echo.
    echo ===================================================
    echo BUILD FAILED with error code %ERRORLEVEL%!
    echo ===================================================
    pause
    exit /b %ERRORLEVEL%
)

echo.
echo ===================================================
echo Build process finished! Check the 'dist' folder.
echo ===================================================
pause

