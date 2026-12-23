@echo off
cd /d "%~dp0"
echo Open http://127.0.0.1:8768 in your browser after startup.
wsl.exe -d Ubuntu-24.04 -- bash run.sh start
pause
