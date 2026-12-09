@echo off
rem Choose a new password for an account. The password is typed here, hidden, and never shown or saved anywhere else.
cd /d "%~dp0"
set /p EMAIL=Email of the account: 
".venv\Scripts\python.exe" manage.py changepassword "%EMAIL%"
pause
