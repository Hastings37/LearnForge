@echo off
title LearnForge - personal
wsl.exe --cd "%~dp0." -e bash ./workbench.sh --open --personal
if errorlevel 1 pause
