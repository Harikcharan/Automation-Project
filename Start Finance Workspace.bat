@echo off
title Finance Workspace (keep this window open while you work)
cd /d "%~dp0"
set PYTHONUTF8=1
echo Starting the Finance Workspace: automations + chat... your browser will open in a few seconds.
echo Close this window to stop the Finance Workspace.
".venv-rag\Scripts\python.exe" scripts\workspace.py
pause
