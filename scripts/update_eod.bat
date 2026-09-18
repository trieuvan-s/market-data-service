@echo off
REM  update_eod.bat  -  Task Scheduler: kéo EOD -> CSV -> nạp AmiBroker.
REM  Đặt DB_PATH cho khớp máy, lên lịch chạy ~15:15 mỗi phiên.
setlocal
set HERE=%~dp0
set PYTHON=python
REM  Bỏ trống để import vào DB đang mở. Vd: set DB_PATH="E:\Fireant_Database\AmiBroker"
set DB_PATH=

echo [%date% %time%] Keo du lieu...
"%PYTHON%" "%HERE%fetch_to_csv.py" --days 40
if errorlevel 2 ( echo [LOI] Keo that bai. & exit /b 2 )

echo [%date% %time%] Nap AmiBroker...
if [%DB_PATH%]==[] (
  cscript //nologo "%HERE%import_amibroker.js"
) else (
  cscript //nologo "%HERE%import_amibroker.js" %DB_PATH%
)
echo [%date% %time%] Xong.
endlocal
