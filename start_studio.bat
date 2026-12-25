@echo off
cd /d "%~dp0"
set UV_CACHE_DIR=%~dp0tools\cache\uv
start "" http://127.0.0.1:8500
uv run python -m studio.server
pause
