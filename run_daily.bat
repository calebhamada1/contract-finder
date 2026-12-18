@echo off
rem Runs the daily Contract Finder job. Windows Task Scheduler calls this file.
cd /d "%~dp0"
python daily_run.py %*
