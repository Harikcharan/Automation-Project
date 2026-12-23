@echo off
title Finance Assistant (keep this window open while you chat)
cd /d "%~dp0"
set PYTHONUTF8=1
echo Starting the Finance Assistant... your browser will open in a few seconds.
echo Close this window to stop Finance Assistant.
".venv-rag\Scripts\python.exe" scripts\agent_chat.py
pause
