@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Création des raccourcis « Atlas AI » (bureau et menu Démarrer)...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=New-Object -ComObject WScript.Shell; foreach($p in @([Environment]::GetFolderPath('Desktop'),[Environment]::GetFolderPath('Programs'))){ $l=$s.CreateShortcut((Join-Path $p 'Atlas AI.lnk')); $l.TargetPath='wscript.exe'; $l.Arguments='\"%~dp0Atlas.vbs\"'; $l.WorkingDirectory='%~dp0'; $l.IconLocation='%~dp0atlas\web\assets\atlas.ico'; $l.Description='Atlas AI'; $l.Save() }"
echo.
choice /c ON /m "Lancer Atlas automatiquement au démarrage de Windows ? (O = oui, N = non)"
if errorlevel 2 goto fin
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=New-Object -ComObject WScript.Shell; $l=$s.CreateShortcut((Join-Path ([Environment]::GetFolderPath('Startup')) 'Atlas AI.lnk')); $l.TargetPath='wscript.exe'; $l.Arguments='\"%~dp0Atlas.vbs\"'; $l.WorkingDirectory='%~dp0'; $l.IconLocation='%~dp0atlas\web\assets\atlas.ico'; $l.Save()"
echo Atlas se lancera tout seul au démarrage.
:fin
echo.
echo C'est fait ! Double-clique sur l'icône « Atlas AI » de ton bureau.
if /i not "%~1"=="auto" pause
