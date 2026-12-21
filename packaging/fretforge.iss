; Inno-Setup-Skript für den Windows-Installer (wird von .github/workflows/windows-app.yml gebaut).
; Installiert ohne Adminrechte nach %LOCALAPPDATA%\Programs\FretForge.

#define AppVersion GetEnv("FF_VERSION")
#if AppVersion == ""
  #define AppVersion "0.0.0"
#endif
#define AppBuild GetEnv("FF_BUILD")
#if AppBuild == ""
  #define AppBuild "0"
#endif
#ifndef OutName
  #define OutName "FretForge-Setup"
#endif

[Setup]
AppId={{6B3F2C1E-8D4A-4F7B-9E2C-F12E0A5D7C31}
AppName=FretForge
AppVersion={#AppVersion}
AppPublisher=FretForge
; Build-Nummer in der Versionsinfo: daran erkennt die App beim Einspielen aus einer Datei, ob der Installer passt
VersionInfoVersion={#AppVersion}.{#AppBuild}
VersionInfoDescription=FretForge Setup Build {#AppBuild}
DefaultDirName={localappdata}\Programs\FretForge
DefaultGroupName=FretForge
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename={#OutName}
SetupIconFile=fretforge.ico
UninstallDisplayIcon={app}\FretForge.exe
Compression=lzma2/fast
SolidCompression=no
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
WizardStyle=modern

[Languages]
Name: "german"; MessagesFile: "compiler:Languages\German.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; alte Programmdateien bei Updates entfernen, damit keine Reste alter Versionen geladen werden
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\FretForge\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\FretForge"; Filename: "{app}\FretForge.exe"
Name: "{autodesktop}\FretForge"; Filename: "{app}\FretForge.exe"; Tasks: desktopicon
Name: "{autoprograms}\FretForge (Konsole)"; Filename: "{app}\FretForge-Konsole.exe"

[Run]
Filename: "{app}\FretForge.exe"; Description: "{cm:LaunchProgram,FretForge}"; Flags: nowait postinstall
