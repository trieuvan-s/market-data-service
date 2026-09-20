@echo off
REM start_api.bat - Chay MarketDataAPI.exe nen (PID/log canh file nay).
setlocal
set HERE=%~dp0
set EXE=%HERE%api\MarketDataAPI\MarketDataAPI.exe
set PIDFILE=%HERE%logs\api.pid
set LOGFILE=%HERE%logs\api.log

if not exist "%HERE%logs" mkdir "%HERE%logs"

if exist "%PIDFILE%" (
  for /f %%p in ('type "%PIDFILE%"') do (
    tasklist /FI "PID eq %%p" 2>NUL | find "%%p" >NUL
    if not errorlevel 1 (
      echo API service da chay ^(PID %%p^). Dung stop_api.bat truoc.
      goto :eof
    )
  )
)

start "" /B "%EXE%" > "%LOGFILE%" 2>&1
ping -n 3 127.0.0.1 >NUL
for /f "tokens=2" %%p in ('tasklist /FI "IMAGENAME eq MarketDataAPI.exe" /NH') do echo %%p> "%PIDFILE%"
echo [OK] Da bat API service. Xem log: %LOGFILE%
echo Truy cap: http://localhost:8000/health
endlocal
