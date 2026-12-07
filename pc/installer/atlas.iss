; Installateur Windows d'Atlas (compilé automatiquement par GitHub avec Inno Setup).
; Il contient Atlas + son propre Python : l'utilisateur n'a rien d'autre à installer.
#define MyVersion GetEnv("ATLAS_VERSION")
#if MyVersion == ""
  #define MyVersion "1.0.0"
#endif

[Setup]
AppId={{8C1F3A2E-5B7D-4E9A-9C2F-A71B3D5E6F10}
AppName=Atlas AI
AppVersion={#MyVersion}
AppVerName=Atlas AI {#MyVersion}
AppPublisher=Atlas
VersionInfoVersion={#MyVersion}
; Installé dans le dossier de l'utilisateur : pas besoin d'être administrateur,
; et Atlas peut se mettre à jour tout seul.
DefaultDirName={localappdata}\Programs\Atlas
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
DisableDirPage=auto
DisableReadyPage=yes
OutputDir=..\..\out
OutputBaseFilename=Atlas_Setup
SetupIconFile=..\atlas\web\assets\atlas.ico
UninstallDisplayIcon={app}\atlas\web\assets\atlas.ico
UninstallDisplayName=Atlas AI
Compression=lzma2/max
SolidCompression=yes
LZMAUseSeparateProcess=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
CloseApplications=no

[Languages]
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "bureau"; Description: "Créer une icône « Atlas AI » sur le bureau"
Name: "demarrage"; Description: "Lancer Atlas au démarrage de Windows"; Flags: unchecked

[Files]
Source: "..\..\dist\atlas\*"; DestDir: "{app}"; Excludes: ".env,\data,\installer"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\.env.example"; DestDir: "{app}"; DestName: ".env"; Flags: onlyifdoesntexist uninsneveruninstall

[Icons]
Name: "{autoprograms}\Atlas AI"; Filename: "{sys}\wscript.exe"; Parameters: """{app}\Atlas.vbs"""; WorkingDir: "{app}"; IconFilename: "{app}\atlas\web\assets\atlas.ico"; Comment: "Atlas AI"
Name: "{autodesktop}\Atlas AI"; Filename: "{sys}\wscript.exe"; Parameters: """{app}\Atlas.vbs"""; WorkingDir: "{app}"; IconFilename: "{app}\atlas\web\assets\atlas.ico"; Tasks: bureau
Name: "{userstartup}\Atlas AI"; Filename: "{sys}\wscript.exe"; Parameters: """{app}\Atlas.vbs"""; WorkingDir: "{app}"; IconFilename: "{app}\atlas\web\assets\atlas.ico"; Tasks: demarrage

[Run]
Filename: "{sys}\wscript.exe"; Parameters: """{app}\Atlas.vbs"""; WorkingDir: "{app}"; Description: "Lancer Atlas maintenant"; Flags: postinstall nowait skipifsilent

[UninstallRun]
Filename: "powershell.exe"; Parameters: "-NoProfile -Command ""Get-Process python,pythonw -ErrorAction SilentlyContinue | Where-Object {{ $_.Path -like '{app}\*' } | Stop-Process -Force"""; Flags: runhidden; RunOnceId: "ArreterAtlas"

[UninstallDelete]
; Les fichiers ajoutés par les mises à jour automatiques (tes conversations dans data\ et ton .env sont gardés)
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\atlas"
Type: filesandordirs; Name: "{app}\__pycache__"
Type: files; Name: "{userstartup}\Atlas veilleur.lnk"

[Code]
// Ferme Atlas s'il tourne déjà (mise à jour par-dessus une ancienne version)
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  Exec('powershell.exe', '-NoProfile -Command "Get-Process python,pythonw -ErrorAction SilentlyContinue | Where-Object { $_.Path -like ''' +
       ExpandConstant('{app}') + '\*'' } | Stop-Process -Force"', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Result := '';
end;
