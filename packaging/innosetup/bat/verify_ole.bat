@echo off
REM verify_ole.bat - Test AN TOAN pipeline OLE import bang ma ao (khong dung du lieu that).
setlocal
set HERE=%~dp0
set /p DBPATH="Nhap duong dan AmiBroker Database (vd E:\Fireant_Database\AmiBroker): "
"%HERE%eod\MdsVerifyOle\MdsVerifyOle.exe" --db "%DBPATH%"
echo.
pause
endlocal
