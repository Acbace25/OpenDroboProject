@echo off
title OpenDrobo Web Dashboard
echo Starting OpenDrobo Web Dashboard on http://127.0.0.1:8085 ...
echo (Press Ctrl+C in this window to stop.)
py "%~dp0opendrobo_web.py" %*
pause
