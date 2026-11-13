@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>&1 && (py -3 launch.py start --fixed-port %* & exit /b %ERRORLEVEL%)
where python >nul 2>&1 && (python launch.py start --fixed-port %* & exit /b %ERRORLEVEL%)
where python3 >nul 2>&1 && (python3 launch.py start --fixed-port %* & exit /b %ERRORLEVEL%)
echo Python 3.10 or later is required and was not found on PATH.
echo Install it from https://www.python.org/downloads/ and try again. See INSTALL.txt.
exit /b 1
