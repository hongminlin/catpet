; Inno Setup 腳本：把 CatPet.exe 包成一般的 Windows 安裝程式
#define MyAppName "桌面貓咪 CatPet"
#define MyAppVersion "3.0"

[Setup]
AppId={{B7C1F3A2-5D4E-4B8A-9C21-0A7DE7000001}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher=CatPet
DefaultDirName={localappdata}\CatPet
DefaultGroupName={#MyAppName}
PrivilegesRequired=lowest
OutputDir=dist
OutputBaseFilename=CatPet-Setup
SetupIconFile=cat.ico
UninstallDisplayIcon={app}\CatPet.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "chinesetraditional"; MessagesFile: "compiler:Languages\ChineseTraditional.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "建立桌面捷徑"; Flags: unchecked
Name: "autostart"; Description: "開機時自動啟動貓咪"; Flags: unchecked

[Files]
Source: "dist\CatPet.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\CatPet.exe"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\CatPet.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "CatPet"; ValueData: """{app}\CatPet.exe"""; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\CatPet.exe"; Description: "立刻啟動貓咪"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM CatPet.exe"; Flags: runhidden; RunOnceId: "KillCatPet"
