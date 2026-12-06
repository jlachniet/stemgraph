; Inno Setup script: stemgraph's per-user Windows installer. packaging/build.py compiles it after building
; dist\stemgraph, defining the version, texts and paths below on the command line.

#ifndef AppVersion
  #error Run packaging/build.py instead of compiling this script directly
#endif

[Setup]
; Identifies stemgraph across versions, so a new version installs over the old one. Never change it.
AppId={{3cfdafc2-67f4-453c-9468-c685fa54dde0}
AppName=stemgraph
AppVersion={#AppVersion}
AppPublisher={#Publisher}
AppPublisherURL={#Url}
AppSupportURL={#Url}
AppUpdatesURL={#Url}
AppCopyright={#Copyright}
VersionInfoVersion={#AppVersion}
UninstallDisplayName=stemgraph
UninstallDisplayIcon={app}\stemgraph.exe
; Per user, without an admin prompt: {autopf} is then %LOCALAPPDATA%\Programs
PrivilegesRequired=lowest
DefaultDirName={autopf}\stemgraph
DisableProgramGroupPage=yes
; Inno Setup skips the welcome page by default; show it, so the installer says what it installs before asking where
DisableWelcomePage=no
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; Qt 6 needs Windows 10
MinVersion=10.0
; Dark like the app, with the lockup on the app's background in place of the stock pictures
WizardStyle=modern dark
WizardImageFile={#WizardImages}
WizardSmallImageFile={#WizardSmallImages}
WizardImageBackColor=#191919
SetupIconFile={#IconFile}
OutputDir={#OutputDir}
OutputBaseFilename=stemgraph-{#AppVersion}-windows-x64-setup
Compression=lzma2/ultra64
SolidCompression=yes
ChangesAssociations=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Messages]
WelcomeLabel2={#Welcome}

[CustomMessages]
DeleteDataPrompt={#DeleteDataPrompt}

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[InstallDelete]
; The previous version's libraries, so an upgrade leaves none of them behind
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#AppDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#LicenseFile}"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
; The app sets the same AppUserModelID (main.py), so its window groups and pins with these shortcuts
Name: "{autoprograms}\stemgraph"; Filename: "{app}\stemgraph.exe"; AppUserModelID: "stemgraph"
Name: "{autodesktop}\stemgraph"; Filename: "{app}\stemgraph.exe"; AppUserModelID: "stemgraph"; Tasks: desktopicon

[Registry]
Root: HKA; Subkey: "Software\Classes\.sgp"; ValueType: string; ValueName: ""; ValueData: "stemgraph.project"; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\.sgp\OpenWithProgids"; ValueType: string; ValueName: "stemgraph.project"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\stemgraph.project"; ValueType: string; ValueName: ""; ValueData: "{#ProjectTypeName}"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\stemgraph.project\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\stemgraph.exe,0"
Root: HKA; Subkey: "Software\Classes\stemgraph.project\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\stemgraph.exe"" ""%1"""

[Run]
Filename: "{app}\stemgraph.exe"; Description: "{cm:LaunchProgram,stemgraph}"; Flags: nowait postinstall skipifsilent

[Code]
{ Deletes what stemgraph keeps per user: preferences (QSettings), the data folder (MVSEP catalog, results cache,
  alignments) and the MVSEP API key. keyring names the credential after the service, or username@service when the
  service name was already taken. }
procedure DeleteUserData();
var
  ResultCode: Integer;
begin
  DelTree(ExpandConstant('{userappdata}\stemgraph'), True, True, True);
  DelTree(ExpandConstant('{localappdata}\stemgraph'), True, True, True);
  Exec(ExpandConstant('{sys}\cmdkey.exe'), '/delete:stemgraph', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec(ExpandConstant('{sys}\cmdkey.exe'), '/delete:mvsep-api-key@stemgraph', '', SW_HIDE, ewWaitUntilTerminated,
    ResultCode);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if (CurUninstallStep = usPostUninstall) and not UninstallSilent and
     (MsgBox(CustomMessage('DeleteDataPrompt'), mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES) then
    DeleteUserData();
end;
