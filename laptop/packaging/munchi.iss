; The installer. It needs no administrator: Munchi goes into the user's own folder.
[Setup]
AppId={{7B1B6B0E-5B2C-4F0B-9C6D-3E1E6C0A8D11}
AppName=Munchi
AppVersion={#Version}
AppPublisher=Munchi
VersionInfoVersion={#Version}
DefaultDirName={localappdata}\Programs\Munchi
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
OutputBaseFilename=Munchi-Setup
OutputDir=..\dist
SetupIconFile=munchi.ico
UninstallDisplayIcon={app}\Munchi.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=force

[Files]
Source: "..\dist\Munchi\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Munchi"; Filename: "{app}\Munchi.exe"
Name: "{autodesktop}\Munchi"; Filename: "{app}\Munchi.exe"

[Run]
Filename: "{app}\Munchi.exe"; Description: "Start Munchi"; Flags: nowait postinstall skipifsilent
; After an update that Munchi started itself, it comes back by itself
Filename: "{app}\Munchi.exe"; Flags: nowait; Check: Updating

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/im Munchi.exe /f"; Flags: runhidden; RunOnceId: "stop"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "Munchi"; Flags: uninsdeletevalue dontcreatekey

[Code]
function Updating: Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:UPDATE|0}') = '1');
end;
