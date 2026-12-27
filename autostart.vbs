' Silent auto-start for monitor.pyw (no console window).
' Put a shortcut to this file into the Windows Startup folder: Win+R -> shell:startup
' Requires pythonw on PATH. If it is not, replace "pythonw" below with the full path,
' for example "C:\Python313\pythonw.exe".
Set fso = CreateObject("Scripting.FileSystemObject")
Set ws = CreateObject("WScript.Shell")
here = fso.GetParentFolderName(WScript.ScriptFullName)
ws.CurrentDirectory = here
ws.Run "pythonw """ & here & "\monitor.pyw""", 0, False
