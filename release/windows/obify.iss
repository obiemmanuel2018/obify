; Per-user, signed Windows installer. CI substitutes AppVersion and signs the final executable.
#define AppName "Obify"
#define AppVersion GetEnv("OBIFY_VERSION")
#define SourceRoot GetEnv("OBIFY_RUNTIME_DIR")

[Setup]
AppId={{4A714597-9B4D-40AC-BAED-9203FCA955BE}
AppName={#AppName}
AppVersion={#AppVersion}
DefaultDirName={localappdata}\Obify\installer\{#AppVersion}
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
OutputDir=..\..\dist\windows
OutputBaseFilename=Obify-Setup-{#AppVersion}-win-x64
Compression=lzma2
SolidCompression=yes

[Files]
Source: "{#SourceRoot}\*"; DestDir: "{tmp}\runtime"; Flags: recursesubdirs ignoreversion

[Run]
Filename: "{tmp}\runtime\bin\obify-runtime-install.exe"; \
    Parameters: "--version \"{#AppVersion}\" --staged-runtime \"{tmp}\runtime\" --plugin \"{tmp}\runtime\plugin\""; \
    Flags: waituntilterminated runhidden

[Code]
function InitializeSetup(): Boolean;
begin
  Result := True;
end;
