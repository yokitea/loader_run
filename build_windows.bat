@echo off
echo ===================================================
echo LoaderFlow Windows Build Script
echo ===================================================
echo.
echo Please ensure Python 3 and Node.js are installed.
echo This script will download FFmpeg for Windows, build
echo the frontend, and compile everything into an .exe
echo.
pause

python build.py

echo.
echo Build process finished! Check the 'dist' folder.
pause
