' run_hidden.vbs - chay mot script PowerShell KHONG chop cua so.
' Task Scheduler (task "market-data-api", chay duoi user dang nhap) goi:
'   wscript.exe //B //Nologo "<dir>\run_hidden.vbs" "<script.ps1>" [tham so...]
' Ly do: powershell.exe -WindowStyle Hidden van hien console mot thoang truoc
' khi tu an; wscript.exe khong co console va mo PowerShell voi cua so an (0)
' ngay tu dau. Cho script chay xong va tra ve exit code cua no.
If WScript.Arguments.Count < 1 Then WScript.Quit 2
Dim sh, cmd, i
Set sh = CreateObject("WScript.Shell")
cmd = "powershell.exe -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File """ & WScript.Arguments(0) & """"
For i = 1 To WScript.Arguments.Count - 1
    cmd = cmd & " """ & WScript.Arguments(i) & """"
Next
WScript.Quit sh.Run(cmd, 0, True)
