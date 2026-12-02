; Installatore di Local Finance (Inno Setup 6).
; Installazione per il solo utente corrente: niente permessi di amministratore.
; Si compila dalla radice del progetto, dopo PyInstaller:
;   iscc /DVersione=0.1.0 installer\LocalFinance.iss

#ifndef Versione
  #define Versione "0.0.0"
#endif

[Setup]
AppId={{C3A1E7B2-5D4F-4A8E-9B61-2F7D0C9E4A13}
AppName=Local Finance
AppVersion={#Versione}
AppVerName=Local Finance {#Versione}
AppPublisher=Local Finance
DefaultDirName={autopf}\Local Finance
DefaultGroupName=Local Finance
DisableDirPage=no
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=Output
OutputBaseFilename=LocalFinance-Setup-{#Versione}
SetupIconFile=..\localfinance\risorse\app.ico
UninstallDisplayIcon={app}\LocalFinance.exe
UninstallDisplayName=Local Finance
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Languages]
Name: "italiano"; MessagesFile: "compiler:Languages\Italian.isl"

[Tasks]
Name: "iconadesktop"; Description: "Crea un'icona sul desktop"; GroupDescription: "Icone:"

[Files]
Source: "..\dist\LocalFinance\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Local Finance"; Filename: "{app}\LocalFinance.exe"
Name: "{group}\Disinstalla Local Finance"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Local Finance"; Filename: "{app}\LocalFinance.exe"; Tasks: iconadesktop

[Run]
Filename: "{app}\LocalFinance.exe"; Description: "Avvia Local Finance"; Flags: nowait postinstall skipifsilent
; aggiornamento lanciato dall'app (Setup /SILENT /RIAVVIA=1): alla fine riapre Local Finance
Filename: "{app}\LocalFinance.exe"; Flags: nowait; Check: RiavviaDopoAggiornamento

; I dati dell'utente (archivio, preferenze, copie) NON stanno nella cartella del programma:
; la disinstallazione toglie solo il programma e non tocca i tuoi dati.

[Code]
function RiavviaDopoAggiornamento: Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:RIAVVIA|0}') = '1');
end;

