@echo off
REM start_eod_daemon.bat - Chay MarketDataEODDaemon.exe nen (poll trong phien).
REM Sua DBPATH ben duoi neu muon tu nap AmiBroker (mac dinh TAT - an toan).
setlocal
set HERE=%~dp0
set EXE=%HERE%eod\MarketDataEODDaemon\MarketDataEODDaemon.exe
set PIDFILE=%HERE%logs\eod.pid
set LOGFILE=%HERE%logs\eod.log
set AUTOIMPORT=0
set DBPATH=

if not exist "%HERE%logs" mkdir "%HERE%logs"

if exist "%PIDFILE%" (
  for /f %%p in ('type "%PIDFILE%"') do (
    tasklist /FI "PID eq %%p" 2>NUL | find "%%p" >NUL
    if not errorlevel 1 (
      echo EOD daemon da chay ^(PID %%p^). Dung stop_eod_daemon.bat truoc.
      goto :eof
    )
  )
)

if "%DBPATH%"=="" (
  start "" /B "%EXE%" --auto-import %AUTOIMPORT% > "%LOGFILE%" 2>&1
) else (
  start "" /B "%EXE%" --auto-import %AUTOIMPORT% --db "%DBPATH%" > "%LOGFILE%" 2>&1
)
ping -n 3 127.0.0.1 >NUL
for /f "tokens=2" %%p in ('tasklist /FI "IMAGENAME eq MarketDataEODDaemon.exe" /NH') do echo %%p> "%PIDFILE%"
echo [OK] Da bat EOD live daemon. Xem log: %LOGFILE%
endlocal
