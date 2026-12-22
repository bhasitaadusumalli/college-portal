@echo off
setlocal
set "HERE=%~dp0"
rem Windows limits full file paths to about 260 characters, so a long folder path breaks the setup.
if not "%HERE:~120,1%"=="" goto toolong
cd /d "%~dp0"
if exist .venv\ready.txt goto run

where python >nul 2>nul
if errorlevel 1 goto nopython
python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
if errorlevel 1 goto nopython

echo First start: setting things up. This needs internet and takes a minute or two.
python -m venv --clear .venv
if errorlevel 1 goto failed
.venv\Scripts\python.exe -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto failed
echo ok> .venv\ready.txt

:run
if "%~1"=="setup" exit /b 0
.venv\Scripts\python.exe run.py
pause
exit /b

:toolong
echo This folder's path is too long for Windows. The portal can't run from here,
echo and some files may not have been unzipped.
echo.
echo Please unzip college-portal.zip again in a short folder, such as:
echo   %USERPROFILE%
echo Then run start.bat from there.
pause
exit /b 1

:nopython
echo.
echo Python 3.10 or newer was not found. Install it from https://www.python.org/downloads/
echo and tick "Add python.exe to PATH" during installation. Then run this file again.
pause
exit /b 1

:failed
echo.
echo The setup could not finish. The message above says why.
echo Check your internet connection, then run this file again.
pause
exit /b 1