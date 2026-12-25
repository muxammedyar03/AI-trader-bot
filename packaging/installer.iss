; Inno Setup. Versiya: ISCC /DMyAppVersion=1.0.0 packaging\installer.iss
#ifndef MyAppVersion
  #define MyAppVersion "0.0.0"
#endif

[Setup]
AppId={{BF53B318-3203-4261-8F02-33A5662060A5}
AppName=AI Trader
AppVersion={#MyAppVersion}
DefaultDirName={autopf}\AI Trader
DefaultGroupName=AI Trader
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=AITrader-Setup-{#MyAppVersion}
Compression=lzma2
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\AITrader.exe

[Languages]
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"

[Files]
Source: "..\dist\AITrader\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\AI Trader"; Filename: "{app}\AITrader.exe"
Name: "{autodesktop}\AI Trader"; Filename: "{app}\AITrader.exe"

[Run]
Filename: "{app}\AITrader.exe"; Description: "Открыть AI Trader"; Flags: nowait postinstall skipifsilent
