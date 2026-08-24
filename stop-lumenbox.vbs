Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
root = fso.GetParentFolderName(WScript.ScriptFullName)
pyw = root & "\.venv\Scripts\pythonw.exe"
If Not fso.FileExists(pyw) Then
  pyw = root & "\.venv\Scripts\python.exe"
End If
sh.Run """" & pyw & """ """ & root & "\scripts\lumenbox_stop.py""", 0, False
