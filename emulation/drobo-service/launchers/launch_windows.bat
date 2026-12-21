@echo off
cd /d "%~dp0\.."
py drobo_service_gui.py || python drobo_service_gui.py
