@echo off
title LearnForge - demo
wsl.exe --cd "%~dp0." -e bash ./workbench.sh --open
if errorlevel 1 pause
