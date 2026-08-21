[Setup]
AppName=LoaderFlow
AppVersion=1.1.0
AppPublisher=LoaderFlow
DefaultDirName={autopf}\LoaderFlow
DefaultGroupName=LoaderFlow
OutputDir=dist
OutputBaseFilename=LoaderFlow_Setup_Windows
SetupIconFile=Icon\loaderflow_final_orange.ico
Compression=lzma2/ultra64
SolidCompression=yes
UninstallDisplayIcon={app}\LoaderFlow.exe

[Files]
Source: "dist\LoaderFlow.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "LICENSES.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "LoaderFlow_User_Guide.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\LoaderFlow"; Filename: "{app}\LoaderFlow.exe"
Name: "{group}\Uninstall LoaderFlow"; Filename: "{uninstallexe}"
Name: "{autodesktop}\LoaderFlow"; Filename: "{app}\LoaderFlow.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Additional icons:"

[Run]
Filename: "{app}\LoaderFlow.exe"; Description: "Launch LoaderFlow"; Flags: nowait postinstall skipifsilent
