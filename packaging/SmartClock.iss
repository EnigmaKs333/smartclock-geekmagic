; Inno-Setup-Skript fuer SmartClock (wird von build_setup.bat kompiliert)
#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif

[Setup]
AppId={{6F2C9D4E-8B1A-4E77-9C3D-5A0E1B2C3D4F}
AppName=SmartClock
AppVerName=SmartClock {#AppVersion}
AppVersion={#AppVersion}
AppPublisher=EnigmaKs333
DefaultDirName={localappdata}\Programs\SmartClock
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
OutputDir=..\dist_setup
OutputBaseFilename=SmartClock_Setup_{#AppVersion}
SetupIconFile=..\assets\smartclock.ico
UninstallDisplayIcon={app}\SmartClock.exe
UninstallDisplayName=SmartClock
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=no

[Languages]
Name: "german"; MessagesFile: "compiler:Languages\German.isl"

[Tasks]
Name: "autostart"; Description: "SmartClock mit Windows starten (30 s nach der Anmeldung)"
Name: "desktopicon"; Description: "Desktop-Verknüpfung für SmartClock Studio"
Name: "widgetonly"; Description: "Nur Desktop-Widget – keine SmartClock-Uhr ansteuern (für einen zweiten PC)"

[Files]
Source: "..\dist\SmartClock\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\SmartClock\SmartClock Studio"; Filename: "{app}\SmartClock.exe"
Name: "{autoprograms}\SmartClock\SmartClock starten - neu starten"; Filename: "{app}\SmartClock.exe"; Parameters: "--launch"
Name: "{autoprograms}\SmartClock\SmartClock Desktop-Widget"; Filename: "{app}\SmartClock.exe"; Parameters: "--widget"
Name: "{autoprograms}\SmartClock\SmartClock stoppen"; Filename: "{app}\SmartClock.exe"; Parameters: "--stop"
Name: "{autoprograms}\SmartClock\Datenordner (Einstellungen, Log, Bilder)"; Filename: "{localappdata}\SmartClock"
Name: "{autodesktop}\SmartClock Studio"; Filename: "{app}\SmartClock.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\SmartClock.exe"; Parameters: "--widget-only on"; Tasks: widgetonly; Flags: runhidden waituntilterminated
Filename: "{app}\SmartClock.exe"; Parameters: "--widget-only off"; Tasks: not widgetonly; Flags: runhidden waituntilterminated
Filename: "{app}\SmartClock.exe"; Parameters: "--autostart-on 30"; Tasks: autostart; Flags: runhidden waituntilterminated
Filename: "{app}\SmartClock.exe"; Parameters: "--launch"; Description: "SmartClock jetzt starten"; Flags: postinstall nowait
Filename: "{app}\SmartClock.exe"; Parameters: "--widget"; Description: "Desktop-Widget starten (Leiste auf dem PC)"; Flags: postinstall nowait skipifsilent
Filename: "{app}\SmartClock.exe"; Description: "SmartClock Studio öffnen"; Flags: postinstall nowait skipifsilent

[UninstallRun]
Filename: "{app}\SmartClock.exe"; Parameters: "--autostart-off"; Flags: runhidden waituntilterminated; RunOnceId: "AutostartOff"
Filename: "{app}\SmartClock.exe"; Parameters: "--stop"; Flags: runhidden waituntilterminated; RunOnceId: "StopAll"

[Code]
// Laufende SmartClock-Instanz vor dem Kopieren beenden, sonst sind die Dateien gesperrt
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  rc: Integer;
  exe: String;
begin
  exe := ExpandConstant('{app}\SmartClock.exe');
  if FileExists(exe) then
  begin
    Exec(exe, '--stop', '', SW_HIDE, ewWaitUntilTerminated, rc);
    Sleep(1500);
  end;
  Result := '';
end;
