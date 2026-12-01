@echo off
setlocal
set "prusa_repo=%~dp0.."
uv run --locked --python 3.10 --project "%prusa_repo%" prusa-market collect --open %*
if errorlevel 1 pause
