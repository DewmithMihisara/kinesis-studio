@echo off
title Kinesis Studio
cd /d "%~dp0"
set UV_CACHE_DIR=%~dp0tools\cache\uv
uv run python -m studio.server --open
if errorlevel 1 pause
