@echo off
cd /d "%~dp0"
if not defined BLENDER_BIN set "BLENDER_BIN=%ProgramFiles%\Blender Foundation\Blender 5.3\blender.exe"
if "%~1"=="" (
    "%BLENDER_BIN%" -b --factory-startup --disable-autoexec --python-exit-code 1 --python benchmark.py -- auto
) else (
    "%BLENDER_BIN%" -b --factory-startup --disable-autoexec --python-exit-code 1 --python benchmark.py -- %*
)
if errorlevel 1 (pause & exit /b 1)
pause
