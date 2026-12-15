@echo off
cd /d "%~dp0"
echo Starting Vision Gesture Arm Web Console...
echo Open http://127.0.0.1:5050/?key=YOUR_ACCESS_TOKEN in your browser. (see terminal for the code if ARM_ACCESS_TOKEN is not set)
".venv\Scripts\python.exe" app.py
pause
