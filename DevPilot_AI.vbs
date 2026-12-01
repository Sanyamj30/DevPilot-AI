' DevPilot AI Silent Desktop Launcher
' Double-click this file from Windows Explorer to launch the Desktop App.
Dim fso, WshShell, appDir, electronExe, procEnv

Set fso = CreateObject("Scripting.FileSystemObject")
Set WshShell = CreateObject("WScript.Shell")

appDir = fso.GetParentFolderName(WScript.ScriptFullName)
WshShell.CurrentDirectory = appDir

electronExe = fso.BuildPath(appDir, "node_modules\electron\dist\electron.exe")

If Not fso.FileExists(electronExe) Then
    MsgBox "Electron binary not found at:" & vbCrLf & electronExe & vbCrLf & vbCrLf & "Please run 'npm install' first.", 16, "DevPilot AI Launcher Error"
    WScript.Quit 1
End If

' Properly REMOVE ELECTRON_RUN_AS_NODE if inherited from an IDE environment
On Error Resume Next
Set procEnv = WshShell.Environment("PROCESS")
procEnv.Remove "ELECTRON_RUN_AS_NODE"
On Error GoTo 0

WshShell.Run Chr(34) & electronExe & Chr(34) & " .", 1, False
