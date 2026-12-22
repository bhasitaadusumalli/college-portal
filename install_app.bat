@echo off
setlocal
cd /d "%~dp0"
call "%~dp0start.bat" setup
if errorlevel 1 exit /b 1
set "APP=%CD%"
powershell -NoProfile -Command "$s = (New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop') + '\College Portal.lnk'); $s.TargetPath = $env:APP + '\.venv\Scripts\pythonw.exe'; $s.Arguments = 'windows_app.py'; $s.WorkingDirectory = $env:APP; $s.IconLocation = $env:APP + '\portal\static\icon.ico'; $s.Save(); $p = (New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop') + '\College Portal for phones.lnk'); $p.TargetPath = $s.TargetPath; $p.Arguments = 'windows_app.py --phone'; $p.WorkingDirectory = $env:APP; $p.IconLocation = $s.IconLocation; $p.Description = 'Lets phones on the same Wi-Fi open the portal'; $p.Save()"
if errorlevel 1 (
  echo The desktop icon could not be made. You can still use start.bat.
  if not "%~1"=="quiet" pause
  exit /b 1
)
echo.
echo College Portal is installed. Double-click its icon on your desktop to open it.
echo Keep this folder where it is, because the app runs from it.
if not "%~1"=="quiet" pause
