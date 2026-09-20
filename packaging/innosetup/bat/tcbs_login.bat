@echo off
REM tcbs_login.bat - Dang nhap TCBS (chay 1 lan). Mo trinh duyet, dan URL callback khi duoc hoi.
setlocal
set HERE=%~dp0
"%HERE%api\MdsTcbsLogin\MdsTcbsLogin.exe"
echo.
pause
endlocal
