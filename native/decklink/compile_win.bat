@echo off
setlocal enabledelayedexpansion

echo [DeckLink Win Build] Initializing MSVC x64 build environment...

set VCVARS=""
if exist "C:\Program Files\Microsoft Visual Studio\18\Community\VC\Auxiliary\Build\vcvars64.bat" (
    set VCVARS="C:\Program Files\Microsoft Visual Studio\18\Community\VC\Auxiliary\Build\vcvars64.bat"
) else if exist "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" (
    set VCVARS="C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat"
) else if exist "C:\Program Files\Microsoft Visual Studio\2022\Professional\VC\Auxiliary\Build\vcvars64.bat" (
    set VCVARS="C:\Program Files\Microsoft Visual Studio\2022\Professional\VC\Auxiliary\Build\vcvars64.bat"
) else if exist "C:\Program Files (x86)\Microsoft Visual Studio\2019\Community\VC\Auxiliary\Build\vcvars64.bat" (
    set VCVARS="C:\Program Files (x86)\Microsoft Visual Studio\2019\Community\VC\Auxiliary\Build\vcvars64.bat"
)

if %VCVARS%=="" (
    echo [DeckLink Win Build] Warning: vcvars64.bat not found in standard paths. Attempting direct cl.exe call...
) else (
    call %VCVARS% >nul 2>&1
)

cd /d "%~dp0"

echo [DeckLink Win Build] Compiling decklink_output_engine.exe with FFmpeg C API (The Bridge 2.0)...
cl.exe /O2 /std:c++14 /EHsc /utf-8 /MP /I include_win /I ffmpeg_win\include decklink_output_engine_win.cpp include_win\DeckLinkAPI_i.c /Fe:decklink_output_engine.exe /link /LIBPATH:ffmpeg_win\lib avcodec.lib avformat.lib avutil.lib swscale.lib Ole32.lib OleAut32.lib Ws2_32.lib

if %ERRORLEVEL% NEQ 0 (
    echo [DeckLink Win Build] ERROR: Compilation failed with exit code %ERRORLEVEL%
    exit /b %ERRORLEVEL%
)

echo [DeckLink Win Build] SUCCESS: decklink_output_engine.exe built successfully!
del /q *.obj >nul 2>&1
exit /b 0
