@echo off
rem Double-click to create your administrator account.
cd /d "%~dp0"
".venv\Scripts\python.exe" manage.py migrate --verbosity 0
echo Enter the email you want to use for the dashboard.
echo If you are asked for a password, it stays invisible while you type. That is normal.
".venv\Scripts\python.exe" manage.py create_admin
pause
