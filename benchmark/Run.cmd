@echo off
cd /d "%~dp0"
if not defined BLENDER_BIN set "BLENDER_BIN=%ProgramFiles%\Blender Foundation\Blender 5.3\blender.exe"
"%BLENDER_BIN%" -b --factory-startup --disable-autoexec --python-exit-code 1 --python benchmark.py -- auto
if errorlevel 1 (pause & exit /b 1)
pause
