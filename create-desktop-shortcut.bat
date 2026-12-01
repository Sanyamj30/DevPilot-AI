@echo off
title Create DevPilot AI Desktop Shortcut
echo Creating shortcut on your Windows Desktop...
powershell -Command "$ws = New-Object -ComObject WScript.Shell; $s = $ws.CreateShortcut([System.IO.Path]::Combine([System.Environment]::GetFolderPath('Desktop'), 'DevPilot AI.lnk')); $s.TargetPath = [System.IO.Path]::Combine('%~dp0', 'DevPilot_AI.vbs'); $s.WorkingDirectory = '%~dp0'; $s.IconLocation = [System.IO.Path]::Combine('%~dp0', 'electron\assets\icon.ico'); $s.Description = 'DevPilot AI — Enterprise Codebase Intelligence & Autonomous Engineering Platform'; $s.Save()"
echo ✅ Desktop shortcut created successfully on your Desktop!
pause
