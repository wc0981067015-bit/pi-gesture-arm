@echo off
cd /d "%~dp0"
echo Starting Vision Gesture Arm Web Console...
echo Open http://127.0.0.1:5050 in your browser.
".venv\Scripts\python.exe" app.py
pause
