@echo off
rem Double-click to run the website on this computer.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Setting up for the first time. This takes a few minutes...
  py -3.12 -m venv .venv || goto :nopython
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto :failed
)
if not exist ".env" (
  echo The .env file is missing. Copy .env.example to .env and set SECRET_KEY. See README.md.
  pause
  exit /b 1
)
rem Installs anything new in requirements.txt (quick when nothing changed).
".venv\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check -r requirements.txt || goto :failed
".venv\Scripts\python.exe" manage.py migrate --verbosity 0 || goto :failed
echo.
echo  Website:   http://127.0.0.1:8000
echo  Dashboard: http://127.0.0.1:8000/dashboard/
echo  Keep this window open. Press Ctrl+C to stop.
echo.
rem Open the browser only once the server answers.
start "" /min powershell -NoProfile -Command "for($i=0;$i -lt 60;$i++){try{$c=New-Object Net.Sockets.TcpClient('127.0.0.1',8000);$c.Close();Start-Process 'http://127.0.0.1:8000';break}catch{Start-Sleep -Milliseconds 500}}"
rem "serve" also runs background jobs: backups, exports, courier checks, sale start/end and emails.
".venv\Scripts\python.exe" manage.py serve --port 8000
pause
exit /b 0
:nopython
echo Python 3.12 was not found. Install it from https://www.python.org/downloads/
pause
exit /b 1
:failed
echo Something went wrong. Read the message above.
pause
exit /b 1
