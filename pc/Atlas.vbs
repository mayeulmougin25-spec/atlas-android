' Lance Atlas comme une application, sans fenetre noire.
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
dir = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = dir
If fso.FileExists(dir & "\python\pythonw.exe") Then
    ' Version installee avec Atlas_Setup.exe : Python est fourni avec Atlas
    sh.Run """" & dir & "\python\pythonw.exe"" main.py --app", 0, False
ElseIf fso.FileExists(dir & "\.venv\Scripts\pythonw.exe") Then
    sh.Run """" & dir & "\.venv\Scripts\pythonw.exe"" main.py --app", 0, False
Else
    ' 1er lancement : on installe d'abord tout avec la fenetre noire
    sh.Run """" & dir & "\lancer_atlas.bat""", 1, False
End If
