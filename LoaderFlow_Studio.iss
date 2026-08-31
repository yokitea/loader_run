[Setup]
AppName=LoaderFlow Studio
AppVersion=1.1.0
AppPublisher=LoaderFlow
DefaultDirName={autopf}\LoaderFlow Studio
DefaultGroupName=LoaderFlow Studio
OutputDir=dist
OutputBaseFilename=LoaderFlow_Studio_Setup_Windows
SetupIconFile=Icon\loaderflow_final_orange.ico
Compression=lzma2/ultra64
SolidCompression=yes
UninstallDisplayIcon={app}\LoaderFlow Studio.exe

[Files]
Source: "dist\LoaderFlow Studio.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "LICENSES.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "LoaderFlow_User_Guide.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\LoaderFlow Studio"; Filename: "{app}\LoaderFlow Studio.exe"
Name: "{group}\Uninstall LoaderFlow Studio"; Filename: "{uninstallexe}"
Name: "{autodesktop}\LoaderFlow Studio"; Filename: "{app}\LoaderFlow Studio.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Additional icons:"

[Run]
Filename: "{app}\LoaderFlow Studio.exe"; Description: "Launch LoaderFlow Studio"; Flags: nowait postinstall skipifsilent
