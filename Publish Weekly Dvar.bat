@echo off
title Diburim weekly upload
cd /d "%~dp0"
python scripts\publish_weekly.py --serve --open
echo.
echo The uploader has stopped.
pause
