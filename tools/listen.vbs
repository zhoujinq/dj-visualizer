' listen.vbs -- start listen.ps1 with NO window at all.
'
' Why a .vbs: wscript.exe is a GUI process, so double-clicking this file never
' creates a console window. WScript.Shell.Run(cmd, 0, False) then starts
' PowerShell with SW_HIDE in STARTUPINFO, so PowerShell has no window either.
'
' Measured on this machine (Windows 11, Windows Terminal as default console host):
'   start "" powershell -WindowStyle Hidden ...   -> 2 windows, 3-4 s (CASCADIA + PseudoConsole)
'   conhost.exe --headless powershell ...         -> command never ran
'   wscript.exe + Run(..., 0, False)              -> 0 windows, command runs   <-- this file
'   pythonw.exe                                   -> 0 windows, command runs
'
' All arguments are forwarded to listen.ps1 (e.g. -NoBrowser, -Port 8799).
' Keep this file pure ASCII: wscript reads .vbs as ANSI, non-ASCII breaks it.

Option Explicit

Dim fso, here, ps1, args, i, cmd
Set fso = CreateObject("Scripting.FileSystemObject")
here = fso.GetParentFolderName(WScript.ScriptFullName)
ps1 = here & "\listen.ps1"

If Not fso.FileExists(ps1) Then
  MsgBox "listen.ps1 not found next to listen.vbs:" & vbCrLf & here, 48, "DJ Music"
  WScript.Quit 1
End If

args = ""
For i = 0 To WScript.Arguments.Count - 1
  args = args & " """ & WScript.Arguments(i) & """"
Next

cmd = "powershell -NoProfile -ExecutionPolicy Bypass -File """ & ps1 & """" & args
' 0 = hidden window, False = do not wait (this script returns immediately)
CreateObject("WScript.Shell").Run cmd, 0, False
