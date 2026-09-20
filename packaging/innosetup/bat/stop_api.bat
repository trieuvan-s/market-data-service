@echo off
setlocal
set HERE=%~dp0
set PIDFILE=%HERE%logs\api.pid
if not exist "%PIDFILE%" (
  echo Khong thay PID file - API service co dang chay khong?
  goto :eof
)
for /f %%p in ('type "%PIDFILE%"') do taskkill /PID %%p /F >NUL 2>&1
del "%PIDFILE%" >NUL 2>&1
echo [OK] Da tat API service.
endlocal
