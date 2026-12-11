; Per-user installer for cLockedIn (no administrator rights). Built by packaging\build.py:
;   ISCC /DAppVersion=x /DSourceDir=dist\cLockedIn /DIconFile=... /DOutputDir=dist clockedin.iss

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6B3E6A2B-8C1D-4E59-9F43-2E5D0C7A1F10}
AppName=cLockedIn
AppVersion={#AppVersion}
AppPublisher=cLockedIn
AppPublisherURL=https://github.com/cosfederico/cLockedIn
AppSupportURL=https://github.com/cosfederico/cLockedIn/issues
AppUpdatesURL=https://github.com/cosfederico/cLockedIn/releases
VersionInfoVersion={#AppVersion}
UninstallDisplayName=cLockedIn {#AppVersion}
DefaultDirName={localappdata}\Programs\cLockedIn
DefaultGroupName=cLockedIn
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir={#OutputDir}
OutputBaseFilename=cLockedIn-{#AppVersion}-setup
SetupIconFile={#IconFile}
LicenseFile=..\LICENSE
UninstallDisplayIcon={app}\cLockedIn.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "italian"; MessagesFile: "compiler:Languages\Italian.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\cLockedIn"; Filename: "{app}\cLockedIn.exe"
Name: "{group}\{cm:UninstallProgram,cLockedIn}"; Filename: "{uninstallexe}"
Name: "{userdesktop}\cLockedIn"; Filename: "{app}\cLockedIn.exe"; Tasks: desktopicon

[Registry]
; the app writes this value itself (Settings -> Start with Windows); remove it when uninstalling
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "cLockedIn"; Flags: uninsdeletevalue dontcreatekey
; the app registers its name and icon for Windows notifications; remove them when uninstalling
Root: HKCU; Subkey: "Software\Classes\AppUserModelId\cLockedIn"; Flags: uninsdeletekey dontcreatekey

[Run]
Filename: "{app}\cLockedIn.exe"; Description: "{cm:LaunchProgram,cLockedIn}"; Flags: nowait postinstall skipifsilent
; silent = the in-app update (the app closed itself to let it run): open the new version when done
Filename: "{app}\cLockedIn.exe"; Flags: nowait; Check: WizardSilent

; Your data (%APPDATA%\cLockedIn) and your archive folder are kept when uninstalling.
