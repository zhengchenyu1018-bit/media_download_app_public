@echo off
rem Build the Windows desktop app. Result: dist\Download Web Media.exe
cd /d "%~dp0.."
py -3 -m pip install -r requirements.txt -r requirements-desktop.txt || exit /b 1
py -3 -m PyInstaller --noconfirm desktop.spec || exit /b 1
echo Built: dist\Download Web Media.exe
