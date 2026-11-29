@echo off
rem Starts Ren'Py Voice Creator and opens it in the browser. Double-click it.
rem The first time, it may offer to install uv, which runs the app's Python
rem side and downloads Python for it. Closing this window stops the app.
setlocal
title Ren'Py Voice Creator
cd /d "%~dp0"

set "UV=uv"
where uv >nul 2>nul && goto have_uv
set "UV=%USERPROFILE%\.local\bin\uv.exe"
if exist "%UV%" goto have_uv

echo.
echo Ren'Py Voice Creator needs uv, a small program that runs its Python side
echo and downloads the Python it needs. It installs into your user folder and
echo doesn't need administrator rights. More about it: https://docs.astral.sh/uv/
echo.
choice /c YN /m "Install uv now"
if errorlevel 2 goto no_uv
powershell -NoProfile -ExecutionPolicy ByPass -Command "irm https://astral.sh/uv/install.ps1 | iex"
if not exist "%UV%" goto no_uv

:have_uv
if exist "frontend\dist\index.html" goto start
rem A copy of the source code rather than a release: its pages are built once, with Node.js.
where npm >nul 2>nul || goto no_pages
echo Building the app's pages. This happens once.
pushd frontend
call npm install
call npm run build
popd
if not exist "frontend\dist\index.html" goto no_pages

:start
echo.
echo Starting Ren'Py Voice Creator. The first start takes a minute or two while
echo it gets Python ready; your browser opens when it's ready.
echo Keep this window open while you use the app. Close it to stop the app.
echo.
cd backend
"%UV%" run voicecreator --open
if errorlevel 1 (
    echo.
    echo The app stopped with an error. The messages above say why.
    pause
)
exit /b

:no_uv
echo.
echo uv isn't installed, so the app can't start. Install it from
echo https://docs.astral.sh/uv/ and double-click this file again.
pause
exit /b 1

:no_pages
echo.
echo This copy of the app has no built pages, and Node.js isn't installed to build
echo them. Download a release zip instead, which has them, or install Node.js 20
echo or later from https://nodejs.org/ and double-click this file again.
pause
exit /b 1
