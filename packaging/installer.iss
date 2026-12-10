; Inno Setup 6 script. Built by packaging/build_windows.py, which passes these with /D:
;   AppVersion, SourceDir (the PyInstaller output folder), RepoDir, OutputDir, OutputBase
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\dist\PatchStation2"
#endif
#ifndef RepoDir
  #define RepoDir ".."
#endif
#ifndef OutputDir
  #define OutputDir "..\dist\release"
#endif
#ifndef OutputBase
  #define OutputBase "PatchStation2-" + AppVersion + "-windows-x64-setup"
#endif

[Setup]
AppId={{6C1B7E52-3F0A-4D6E-9B8A-5E2D7A41C9F3}
AppName=PatchStation2
AppVersion={#AppVersion}
AppVerName=PatchStation2 {#AppVersion}
AppPublisher=PatchStation2
DefaultDirName={autopf}\PatchStation2
DefaultGroupName=PatchStation2
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
LicenseFile={#RepoDir}\LICENSE
OutputDir={#OutputDir}
OutputBaseFilename={#OutputBase}
UninstallDisplayIcon={app}\patchstation2-gui.exe
SetupIconFile={#RepoDir}\assets\icon.ico
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ChangesAssociations=yes
; The build is not code-signed.

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "openwith"; Description: "Add 'Open with PatchStation2' for .iso, .chd and .cue files"; GroupDescription: "File types:"; Flags: unchecked
Name: "patches"; Description: "Download PCSX2's patch collection (about 2 MB, from GitHub)"; GroupDescription: "Patches:"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\PatchStation2"; Filename: "{app}\patchstation2-gui.exe"
Name: "{autodesktop}\PatchStation2"; Filename: "{app}\patchstation2-gui.exe"; Tasks: desktopicon

[Registry]
; Only adds PatchStation2 to the "Open with" list. It never becomes the default program.
Root: HKA; Subkey: "Software\Classes\PatchStation2.Game"; ValueType: string; ValueName: ""; ValueData: "PS2 game image"; Flags: uninsdeletekey; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\PatchStation2.Game\shell\open"; ValueType: string; ValueName: "FriendlyAppName"; ValueData: "PatchStation2"; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\PatchStation2.Game\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\patchstation2-gui.exe"" ""%1"""; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\.iso\OpenWithProgids"; ValueType: none; ValueName: "PatchStation2.Game"; Flags: uninsdeletevalue; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\.chd\OpenWithProgids"; ValueType: none; ValueName: "PatchStation2.Game"; Flags: uninsdeletevalue; Tasks: openwith
Root: HKA; Subkey: "Software\Classes\.cue\OpenWithProgids"; ValueType: none; ValueName: "PatchStation2.Game"; Flags: uninsdeletevalue; Tasks: openwith

[UninstallDelete]
; The downloaded patch collection, and the saved settings.
Type: filesandordirs; Name: "{localappdata}\PatchStation2\Cache"
Type: filesandordirs; Name: "{userappdata}\PatchStation2"

[Code]
// Saves the answer to the "patches" task, ticked or not, so the app doesn't ask again.
procedure CurStepChanged(CurStep: TSetupStep);
var
  Dir, Value: String;
begin
  if CurStep = ssPostInstall then
  begin
    Dir := ExpandConstant('{userappdata}\PatchStation2');
    ForceDirectories(Dir);
    if WizardIsTaskSelected('patches') then
      Value := 'true'
    else
      Value := 'false';
    SaveStringToFile(Dir + '\settings.json', '{"download_patches": ' + Value + '}' + #13#10, False);
  end;
end;

[Run]
; Runs during the install. Inno Setup ignores the exit code of a [Run] program unless the
; script reads ResultCode, so a failed download never fails the install.
Filename: "{app}\patchstation2.exe"; Parameters: "update-patches"; StatusMsg: "Downloading PCSX2's patch collection..."; Flags: runhidden waituntilterminated; Tasks: patches
Filename: "{app}\patchstation2-gui.exe"; Description: "{cm:LaunchProgram,PatchStation2}"; Flags: nowait postinstall skipifsilent unchecked
