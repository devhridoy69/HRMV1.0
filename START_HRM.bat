@echo off
title HR Management Local Server
cd /d "%~dp0"
echo Starting HR Management local server...
start "" http://localhost:8765/index.html
python server.py
pause
