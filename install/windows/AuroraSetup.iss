; AuroraSetup: the one Windows setup (Inno Setup 6.7). Built by build.ps1, which passes AppVersion and Payload.
;
; It installs one of three things:
;   - the Aurora hub and this PC (one computer for everything: the PC pairs with the hub without a code)
;   - only the hub (other computers join it with this same setup, "only this PC")
;   - only this PC, joining a hub that already runs
; The hub runs as a Windows service (hub.ps1, WinSW, LocalService) or in Docker Desktop. Aurora PC is install.ps1
; (machine-wide, elevated) and user.ps1 (as the user who ran the setup). The setup is small: Python and the
; packages are downloaded by the scripts. It keeps the AppId of the older "Aurora PC" setup, so it updates that one.
;
; The scripts run from [Code] (RunSteps), not [Run]: their output comes line by line (ExecAndLogOutput) into the
; installing page, which lists the steps ("STEP <key>" lines from the scripts move it on) with the time each takes
; and the last lines of the log. The first install downloads Python and several hundred MB of packages (2 GB more
; for Aurora PC with an NVIDIA card); a page that only said "Installing..." looked frozen.
;
; Settings > Apps gets "Aurora Hub" and "Aurora PC", each removed on its own (uninstall.ps1); the setup's own entry
; is hidden, and the last part removed runs its uninstaller.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef Payload
  #define Payload "dist\payload"
#endif
#define AppKey "{E5D715BF-3E0B-4485-80BD-6E53D7F80EDF}_is1"
#define Arp "Software\Microsoft\Windows\CurrentVersion\Uninstall"
#define Uninst "{sys}\conhost.exe"

[Setup]
AppId={{E5D715BF-3E0B-4485-80BD-6E53D7F80EDF}
AppName=Aurora
AppVersion={#AppVersion}
AppPublisher=Project Aurora
AppPublisherURL=https://github.com/kemkum53/project-aurora
DefaultDirName={autopf}\Aurora
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputBaseFilename=AuroraSetup-{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
; follows Windows' light or dark mode
WizardStyle=modern dynamic
WizardSizePercent=130
DisableWelcomePage=no
WizardImageFile=art\wizard.png
WizardSmallImageFile=art\small.png
SetupIconFile=..\..\web\public\aurora.ico
UninstallDisplayIcon={app}\aurora.ico
UninstallDisplayName=Aurora
CloseApplications=no

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "tr"; MessagesFile: "compiler:Languages\Turkish.isl"

[CustomMessages]
en.RoleTitle=What do you want to install?
en.RoleSub=Every home needs one Aurora hub: Aurora's brain, on a computer that is on when you use Aurora.
en.RoleBoth=The Aurora hub and this PC (one computer for everything)
en.RoleHub=Only the Aurora hub (other PCs join it later with this setup)
en.RolePc=Only this PC: join an Aurora hub that already runs
en.ModeTitle=How should the hub run?
en.ModeSub=Both start with Windows and run in the background.
en.ModeService=As a Windows service (recommended, nothing else needed)
en.ModeDocker=In Docker Desktop (must be installed and running; it cannot find the phone on the Wi-Fi or wake PCs)
en.OptTitle=Hub options
en.OptSub=These can be changed later on Aurora's Settings.
en.OptMemory=Long-term memory (notes Aurora keeps)
en.OptVoice=Spoken replies (Piper voice, about 150 MB)
en.OptHttps=HTTPS on the home network (the phone app's microphone needs it)
en.LangTitle=Aurora's language
en.LangSub=The language Aurora speaks and understands.
en.NoDocker=Docker Desktop was not found. Install and start it, or choose the Windows service.
en.StepRuntime=Microsoft Visual C++ runtime
en.StepRuntimeHint=
en.StepHubPython=Python for the hub
en.StepHubPythonHint=
en.StepHubPackages=The hub's packages
en.StepHubPackagesHint=speech recognition, memory and voice; a few minutes the first time
en.StepHubImage=Building the hub in Docker
en.StepHubImageHint=a few minutes
en.StepHubFiles=The hub's files and keys
en.StepHubFilesHint=its vault key and certificate
en.StepHubStart=Starting the hub
en.StepHubStartHint=the first start takes up to a minute
en.StepPcPython=Python for Aurora PC
en.StepPcPythonHint=
en.StepPcPackages=Aurora PC's packages
en.StepPcPackagesHint=a few minutes the first time
en.StepPcPackagesCuda=Aurora PC's packages
en.StepPcPackagesCudaHint=with the graphics card's libraries for speech recognition: about 2 GB the first time
en.StepPcFiles=Aurora PC's app and helper
en.StepPcFilesHint=
en.StepPcStart=Starting Aurora PC
en.StepPcStartHint=
en.StepPair=Pairing this PC with the hub
en.StepPairHint=
en.StepOf=Step %1 of %2: %3
en.AllDone=Done.
en.Failed=Failed: %1
en.DoneHub=Aurora's hub runs at %1.%n%nFinish the setup in the browser (the language model, your name, devices): it opens with the setup code already entered. The code is %2, and it is on the clipboard too.
en.DoneHubNoCode=Aurora's hub runs at %1.%n%nOpen it to finish the setup; the setup code is in %2.
en.DonePc=Aurora PC is installed. Open it from the Start menu and connect it to your hub (Connection).
en.DoneFailed=Something went wrong at "%1":%n%2%n%nThe log has every line: %3. Running the setup again is safe. Send the log (or the file from install/windows/diagnose.ps1) to whoever helps you.
en.OpenLog=Open the log
en.OpenSetup=Open Aurora's setup in the browser
en.KeepData=Delete Aurora's data too (settings, memory, devices and the vault)?%n%nNo keeps it for a new install.
tr.RoleTitle=Neyi kurmak istiyorsunuz?
tr.RoleSub=Her evin bir Aurora hub'ı olur: Aurora'nın beyni, Aurora'yı kullandığınız sürece açık olan bir bilgisayarda.
tr.RoleBoth=Aurora hub'ı ve bu PC (her şey tek bilgisayarda)
tr.RoleHub=Yalnızca Aurora hub'ı (diğer PC'ler sonra bu kurulumla katılır)
tr.RolePc=Yalnızca bu PC: çalışan bir Aurora hub'ına bağlan
tr.ModeTitle=Hub nasıl çalışsın?
tr.ModeSub=İkisi de Windows'la başlar ve arka planda çalışır.
tr.ModeService=Windows servisi olarak (önerilen, başka bir şey gerekmez)
tr.ModeDocker=Docker Desktop içinde (kurulu ve açık olmalı; telefonu Wi-Fi'da bulamaz, PC'leri uyandıramaz)
tr.OptTitle=Hub seçenekleri
tr.OptSub=Bunlar sonra Aurora'nın Ayarlar sayfasından değiştirilebilir.
tr.OptMemory=Uzun süreli hafıza (Aurora'nın tuttuğu notlar)
tr.OptVoice=Sesli yanıtlar (Piper sesi, yaklaşık 150 MB)
tr.OptHttps=Ev ağında HTTPS (telefon uygulamasının mikrofonu için gerekli)
tr.LangTitle=Aurora'nın dili
tr.LangSub=Aurora'nın konuştuğu ve anladığı dil.
tr.NoDocker=Docker Desktop bulunamadı. Kurup açın ya da Windows servisini seçin.
tr.StepRuntime=Microsoft Visual C++ çalışma zamanı
tr.StepRuntimeHint=
tr.StepHubPython=Hub için Python
tr.StepHubPythonHint=
tr.StepHubPackages=Hub'ın paketleri
tr.StepHubPackagesHint=konuşma tanıma, hafıza ve ses; ilk seferde birkaç dakika
tr.StepHubImage=Hub Docker'da hazırlanıyor
tr.StepHubImageHint=birkaç dakika
tr.StepHubFiles=Hub'ın dosyaları ve anahtarları
tr.StepHubFilesHint=kasa anahtarı ve sertifika
tr.StepHubStart=Hub başlatılıyor
tr.StepHubStartHint=ilk açılış bir dakikayı bulabilir
tr.StepPcPython=Aurora PC için Python
tr.StepPcPythonHint=
tr.StepPcPackages=Aurora PC'nin paketleri
tr.StepPcPackagesHint=ilk seferde birkaç dakika
tr.StepPcPackagesCuda=Aurora PC'nin paketleri
tr.StepPcPackagesCudaHint=ekran kartının konuşma tanıma kütüphaneleriyle: ilk seferde yaklaşık 2 GB
tr.StepPcFiles=Aurora PC uygulaması ve yardımcısı
tr.StepPcFilesHint=
tr.StepPcStart=Aurora PC başlatılıyor
tr.StepPcStartHint=
tr.StepPair=Bu PC hub'a eşleştiriliyor
tr.StepPairHint=
tr.StepOf=Adım %1/%2: %3
tr.AllDone=Bitti.
tr.Failed=Olmadı: %1
tr.DoneHub=Aurora'nın hub'ı %1 adresinde çalışıyor.%n%nKurulumu tarayıcıda bitirin (dil modeli, adınız, cihazlar): sayfa kurulum kodu girilmiş olarak açılır. Kod: %2 (panoya da kopyalandı).
tr.DoneHubNoCode=Aurora'nın hub'ı %1 adresinde çalışıyor.%n%nKurulumu bitirmek için açın; kurulum kodu %2 içinde.
tr.DonePc=Aurora PC kuruldu. Başlat menüsünden açıp hub'ınıza bağlayın (Bağlantı).
tr.DoneFailed="%1" adımında bir sorun çıktı:%n%2%n%nTüm satırlar logda: %3. Kurulumu yeniden çalıştırmak güvenlidir. Logu (ya da install/windows/diagnose.ps1'in dosyasını) size yardım edecek kişiye gönderin.
tr.OpenLog=Logu aç
tr.OpenSetup=Aurora'nın kurulumunu tarayıcıda aç
tr.KeepData=Aurora'nın verileri de silinsin mi (ayarlar, hafıza, cihazlar ve kasa)?%n%nHayır derseniz yeni bir kurulum için saklanır.

[Files]
; Into a staging folder; the scripts put everything in place (and run again on every update).
Source: "{#Payload}\*"; DestDir: "{app}\setup"; Flags: recursesubdirs ignoreversion
Source: "..\..\web\public\aurora.ico"; DestDir: "{app}"; Flags: ignoreversion

[Run]
Filename: "{code:HubUrl}"; Description: "{cm:OpenSetup}"; Flags: shellexec postinstall skipifsilent nowait; Check: HubRuns

[UninstallDelete]
Type: filesandordirs; Name: "{app}\setup"
Type: filesandordirs; Name: "{autopf}\Aurora PC\python"
Type: filesandordirs; Name: "{autopf}\Aurora PC\venv"
Type: filesandordirs; Name: "{autopf}\Aurora PC\app"
Type: files; Name: "{autopf}\Aurora PC\uv.exe"
Type: files; Name: "{autopf}\Aurora PC\install.json"
; Aurora PC makes its own Start menu link (agent.py), the setup does not know it otherwise
Type: files; Name: "{userprograms}\Aurora PC.url"
; the program folders once the scripts emptied them (the data is in ProgramData and LOCALAPPDATA)
Type: dirifempty; Name: "{autopf}\Aurora PC"
Type: dirifempty; Name: "{autopf}\Aurora Hub"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "Aurora PC"; ValueType: none; Flags: uninsdeletevalue
; Settings > Apps: the hub and the PC, each removed on its own (uninstall.ps1 asks for administrator rights itself)
Root: HKLM; Subkey: "{#Arp}\AuroraHub"; Flags: uninsdeletekey; Check: HubPart
Root: HKLM; Subkey: "{#Arp}\AuroraHub"; ValueType: string; ValueName: "DisplayName"; ValueData: "Aurora Hub"; Check: HubPart
Root: HKLM; Subkey: "{#Arp}\AuroraHub"; ValueType: string; ValueName: "DisplayVersion"; ValueData: "{#AppVersion}"; Check: HubPart
Root: HKLM; Subkey: "{#Arp}\AuroraHub"; ValueType: string; ValueName: "Publisher"; ValueData: "Project Aurora"; Check: HubPart
Root: HKLM; Subkey: "{#Arp}\AuroraHub"; ValueType: string; ValueName: "DisplayIcon"; ValueData: "{app}\aurora.ico"; Check: HubPart
Root: HKLM; Subkey: "{#Arp}\AuroraHub"; ValueType: string; ValueName: "InstallLocation"; ValueData: "{autopf}\Aurora Hub"; Check: HubPart
Root: HKLM; Subkey: "{#Arp}\AuroraHub"; ValueType: string; ValueName: "UninstallString"; ValueData: """{#Uninst}"" --headless powershell.exe -NoProfile -ExecutionPolicy Bypass -File ""{app}\setup\uninstall.ps1"" -Part hub"; Check: HubPart
Root: HKLM; Subkey: "{#Arp}\AuroraHub"; ValueType: string; ValueName: "QuietUninstallString"; ValueData: """{#Uninst}"" --headless powershell.exe -NoProfile -ExecutionPolicy Bypass -File ""{app}\setup\uninstall.ps1"" -Part hub -Quiet"; Check: HubPart
Root: HKLM; Subkey: "{#Arp}\AuroraHub"; ValueType: dword; ValueName: "NoModify"; ValueData: 1; Check: HubPart
Root: HKLM; Subkey: "{#Arp}\AuroraHub"; ValueType: dword; ValueName: "NoRepair"; ValueData: 1; Check: HubPart
Root: HKLM; Subkey: "{#Arp}\AuroraPC"; Flags: uninsdeletekey; Check: PcPart
Root: HKLM; Subkey: "{#Arp}\AuroraPC"; ValueType: string; ValueName: "DisplayName"; ValueData: "Aurora PC"; Check: PcPart
Root: HKLM; Subkey: "{#Arp}\AuroraPC"; ValueType: string; ValueName: "DisplayVersion"; ValueData: "{#AppVersion}"; Check: PcPart
Root: HKLM; Subkey: "{#Arp}\AuroraPC"; ValueType: string; ValueName: "Publisher"; ValueData: "Project Aurora"; Check: PcPart
Root: HKLM; Subkey: "{#Arp}\AuroraPC"; ValueType: string; ValueName: "DisplayIcon"; ValueData: "{app}\aurora.ico"; Check: PcPart
Root: HKLM; Subkey: "{#Arp}\AuroraPC"; ValueType: string; ValueName: "InstallLocation"; ValueData: "{autopf}\Aurora PC"; Check: PcPart
Root: HKLM; Subkey: "{#Arp}\AuroraPC"; ValueType: string; ValueName: "UninstallString"; ValueData: """{#Uninst}"" --headless powershell.exe -NoProfile -ExecutionPolicy Bypass -File ""{app}\setup\uninstall.ps1"" -Part pc"; Check: PcPart
Root: HKLM; Subkey: "{#Arp}\AuroraPC"; ValueType: string; ValueName: "QuietUninstallString"; ValueData: """{#Uninst}"" --headless powershell.exe -NoProfile -ExecutionPolicy Bypass -File ""{app}\setup\uninstall.ps1"" -Part pc -Quiet"; Check: PcPart
Root: HKLM; Subkey: "{#Arp}\AuroraPC"; ValueType: dword; ValueName: "NoModify"; ValueData: 1; Check: PcPart
Root: HKLM; Subkey: "{#Arp}\AuroraPC"; ValueType: dword; ValueName: "NoRepair"; ValueData: 1; Check: PcPart

[Code]
var
  RolePage, ModePage, OptPage, LangPage: TInputOptionWizardPage;
  // the installing page: the steps, the current one's time, the log's last lines
  StepKeys: TArrayOfString;
  StepNames: TArrayOfString;
  StepHints: TArrayOfString;
  StepLabels: array of TNewStaticText;
  StepCount, Cur: Integer;
  StepStart: DWORD;
  LogMemo: TNewMemo;
  TimerId: LongWord;
  Failed: Boolean;
  FailStep, FailLine, FailLog: String;
  OpenLogButton: TNewButton;

function SetTimer(hWnd, nIDEvent, uElapse, lpTimerFunc: LongWord): LongWord; external 'SetTimer@user32.dll stdcall';
function KillTimer(hWnd, uIDEvent: LongWord): BOOL; external 'KillTimer@user32.dll stdcall';
function GetTickCount: DWORD; external 'GetTickCount@kernel32.dll stdcall';
function EnableWindow(hWnd: LongWord; bEnable: BOOL): BOOL; external 'EnableWindow@user32.dll stdcall';
function IsWindowEnabled(hWnd: LongWord): BOOL; external 'IsWindowEnabled@user32.dll stdcall';

procedure InitializeWizard;
var
  S, Tail: String;
begin
  RolePage := CreateInputOptionPage(wpWelcome, CustomMessage('RoleTitle'), CustomMessage('RoleSub'), '', True, False);
  RolePage.Add(CustomMessage('RoleBoth'));
  RolePage.Add(CustomMessage('RoleHub'));
  RolePage.Add(CustomMessage('RolePc'));
  RolePage.SelectedValueIndex := 0;

  ModePage := CreateInputOptionPage(RolePage.ID, CustomMessage('ModeTitle'), CustomMessage('ModeSub'), '', True, False);
  ModePage.Add(CustomMessage('ModeService'));
  ModePage.Add(CustomMessage('ModeDocker'));
  ModePage.SelectedValueIndex := 0;

  OptPage := CreateInputOptionPage(ModePage.ID, CustomMessage('OptTitle'), CustomMessage('OptSub'), '', False, False);
  OptPage.Add(CustomMessage('OptMemory'));
  OptPage.Add(CustomMessage('OptVoice'));
  OptPage.Add(CustomMessage('OptHttps'));
  OptPage.Values[0] := True;
  OptPage.Values[1] := True;
  OptPage.Values[2] := True;

  LangPage := CreateInputOptionPage(OptPage.ID, CustomMessage('LangTitle'), CustomMessage('LangSub'), '', True, False);
  LangPage.Add('English');
  LangPage.Add('Türkçe');
  if ActiveLanguage = 'tr' then LangPage.SelectedValueIndex := 1 else LangPage.SelectedValueIndex := 0;

  // Without the wizard (AuroraSetup.exe /VERYSILENT /ROLE=both|hub|pc /MODE=service|docker /AURORALANG=en|tr
  // /NOMEMORY /NOVOICE /NOHTTPS): the same choices from the command line.
  S := Lowercase(ExpandConstant('{param:ROLE|}'));
  if S = 'hub' then RolePage.SelectedValueIndex := 1 else if S = 'pc' then RolePage.SelectedValueIndex := 2;
  if Lowercase(ExpandConstant('{param:MODE|}')) = 'docker' then ModePage.SelectedValueIndex := 1;
  S := Lowercase(ExpandConstant('{param:AURORALANG|}'));
  if S = 'tr' then LangPage.SelectedValueIndex := 1 else if S = 'en' then LangPage.SelectedValueIndex := 0;
  Tail := Uppercase(GetCmdTail);
  if Pos('/NOMEMORY', Tail) > 0 then OptPage.Values[0] := False;
  if Pos('/NOVOICE', Tail) > 0 then OptPage.Values[1] := False;
  if Pos('/NOHTTPS', Tail) > 0 then OptPage.Values[2] := False;
end;

function WantHub: Boolean;
begin
  Result := RolePage.SelectedValueIndex <= 1;
end;

function WantPc: Boolean;
begin
  Result := RolePage.SelectedValueIndex <> 1;
end;

function WantBoth: Boolean;
begin
  Result := RolePage.SelectedValueIndex = 0;
end;

function Docker: Boolean;
begin
  Result := ModePage.SelectedValueIndex = 1;
end;

// a part is listed under Settings > Apps when it is installed now or was before (an update of only the other one)
function HubPart: Boolean;
begin
  Result := WantHub or DirExists(ExpandConstant('{autopf}\Aurora Hub\app')) or DirExists(ExpandConstant('{autopf}\Aurora Hub\docker'));
end;

function PcPart: Boolean;
begin
  Result := WantPc or DirExists(ExpandConstant('{autopf}\Aurora PC\app'));
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := ((PageID = ModePage.ID) or (PageID = OptPage.ID) or (PageID = LangPage.ID)) and not WantHub;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Code: Integer;
begin
  Result := True;
  if (CurPageID = ModePage.ID) and Docker then
    if not Exec(ExpandConstant('{cmd}'), '/c docker info >nul 2>&1', '', SW_HIDE, ewWaitUntilTerminated, Code) or (Code <> 0) then
    begin
      SuppressibleMsgBox(CustomMessage('NoDocker'), mbError, MB_OK, IDOK);
      Result := False;
    end;
end;

function HubArgs: String;
begin
  Result := '-Source "' + ExpandConstant('{app}\setup') + '" -Prefix "' + ExpandConstant('{autopf}\Aurora Hub') + '"';
  if Docker then Result := Result + ' -Mode docker' else Result := Result + ' -Mode service';
  if LangPage.SelectedValueIndex = 1 then Result := Result + ' -Language tr' else Result := Result + ' -Language en';
  if not OptPage.Values[0] then Result := Result + ' -NoMemory';
  if not OptPage.Values[1] then Result := Result + ' -NoVoice';
  if OptPage.Values[2] then Result := Result + ' -Https';
end;

// setup.json from hub.ps1: "url", "code" and "mode", one line per key (ConvertTo-Json)
function SetupValue(Key: String): String;
var
  Lines: TArrayOfString;
  I, P: Integer;
  S: String;
begin
  Result := '';
  if not LoadStringsFromFile(ExpandConstant('{autopf}\Aurora Hub\setup.json'), Lines) then Exit;
  for I := 0 to GetArrayLength(Lines) - 1 do
  begin
    S := Trim(Lines[I]);
    if Pos('"' + Key + '"', S) = 1 then
    begin
      P := Pos(':', S);
      S := Trim(Copy(S, P + 1, Length(S)));
      if (Length(S) > 0) and (S[Length(S)] = ',') then S := Copy(S, 1, Length(S) - 1);
      if (Length(S) >= 2) and (S[1] = '"') then S := Copy(S, 2, Length(S) - 2);
      Result := S;
    end;
  end;
end;

// the setup page with the code after # (it stays in the browser): the page enters it itself. This computer's own
// browser gets http://127.0.0.1:<port>: the home CA is not trusted here, and https:// to the hub showed "Your
// connection isn't private" first; loopback is a secure context for the browser, the hub serves it without HTTPS.
function HubUrl(Param: String): String;
var
  Code, Url: String;
  P: Integer;
begin
  Result := '';
  Url := SetupValue('url');
  Code := SetupValue('code');
  P := Length(Url);
  while (P > 0) and (Url[P] <> ':') do P := P - 1;
  if P > 6 then Result := 'http://127.0.0.1' + Copy(Url, P, Length(Url)) + '/setup';
  if (Result <> '') and (Code <> '') then Result := Result + '#code=' + Code;
end;

function HubRuns: Boolean;
begin
  Result := WantHub and (SetupValue('url') <> '');
end;

// ---- the steps ----------------------------------------------------------------------------------------------------

// Msg: the step's CustomMessage; the list shows its short name, the line above it the hint (<Msg>Hint)
procedure AddStep(Key, Msg: String);
begin
  SetArrayLength(StepKeys, StepCount + 1);
  SetArrayLength(StepNames, StepCount + 1);
  SetArrayLength(StepHints, StepCount + 1);
  StepKeys[StepCount] := Key;
  StepNames[StepCount] := CustomMessage(Msg);
  StepHints[StepCount] := CustomMessage(Msg + 'Hint');
  StepCount := StepCount + 1;
end;

function Elapsed: String;
var
  S: Integer;
begin
  S := (GetTickCount - StepStart) div 1000;
  Result := IntToStr(S div 60) + ':' + Copy(IntToStr(100 + S mod 60), 2, 2);
end;

procedure ShowSteps;
var
  I: Integer;
begin
  for I := 0 to StepCount - 1 do
  begin
    if I < Cur then
    begin
      StepLabels[I].Caption := #$2713 + '  ' + StepNames[I];
      StepLabels[I].Font.Style := [];
      StepLabels[I].Enabled := True;
    end
    else if I = Cur then
    begin
      StepLabels[I].Caption := #$25B6 + '  ' + StepNames[I] + '   ' + Elapsed;
      StepLabels[I].Font.Style := [fsBold];
      StepLabels[I].Enabled := True;
    end
    else
    begin
      StepLabels[I].Caption := #$2022 + '  ' + StepNames[I];
      StepLabels[I].Font.Style := [];
      StepLabels[I].Enabled := False;      // greyed: still to come
    end;
  end;
  if (Cur >= 0) and (Cur < StepCount) then
  begin
    WizardForm.StatusLabel.Caption := FmtMessage(CustomMessage('StepOf'), [IntToStr(Cur + 1), IntToStr(StepCount), StepNames[Cur]]);
    if StepHints[Cur] <> '' then WizardForm.StatusLabel.Caption := WizardForm.StatusLabel.Caption + ' (' + StepHints[Cur] + ')';
  end;
end;

// Exec disables the wizard while a script runs (against clicks that would start something again): the page still
// drew, but it could not be moved, scrolled or clicked and looked hung. Its buttons stay off on their own.
procedure KeepUsable;
begin
  if not IsWindowEnabled(WizardForm.Handle) then EnableWindow(WizardForm.Handle, True);
end;

procedure Tick(H, Msg, IdEvent, Time: LongWord);
begin
  KeepUsable;
  if (Cur >= 0) and (Cur < StepCount) then
    StepLabels[Cur].Caption := #$25B6 + '  ' + StepNames[Cur] + '   ' + Elapsed;
end;

procedure GoStep(Key: String);
var
  I: Integer;
begin
  if Key = 'pc-packages-cuda' then
  begin
    Key := 'pc-packages';
    for I := 0 to StepCount - 1 do
      if StepKeys[I] = Key then
      begin
        StepNames[I] := CustomMessage('StepPcPackagesCuda');
        StepHints[I] := CustomMessage('StepPcPackagesCudaHint');
      end;
  end;
  for I := 0 to StepCount - 1 do
    if (StepKeys[I] = Key) and (I <> Cur) then
    begin
      Cur := I;
      StepStart := GetTickCount;
      ShowSteps;
      Exit;
    end;
end;

procedure AddLog(L: String);
begin
  LogMemo.Lines.Add(L);
  if LogMemo.Lines.Count > 400 then LogMemo.Lines.Delete(0);
  LogMemo.SelStart := Length(LogMemo.Text);
  SendMessage(LogMemo.Handle, $00B7, 0, 0);       // EM_SCROLLCARET: the newest line in view
end;

procedure OnLog(const S: String; const Error, FirstLine: Boolean);
var
  L: String;
begin
  KeepUsable;
  L := Trim(S);
  if L = '' then Exit;
  // the scripts' own lines start with a time (2026-11-30T19:03:12): left out on the page
  if (Length(L) > 20) and (L[5] = '-') and (L[11] = 'T') and (L[20] = ' ') then L := Trim(Copy(L, 21, Length(L)));
  if Pos('STEP ', L) = 1 then
  begin
    GoStep(Trim(Copy(L, 6, Length(L))));
    Exit;
  end;
  if Pos('FAILED: ', L) = 1 then FailLine := Copy(L, 9, Length(L));
  AddLog(L);
end;

procedure MakeStepsPage;
var
  I, Top, Half: Integer;
  Page: TNewNotebookPage;
begin
  Page := WizardForm.InstallingPage;
  Top := WizardForm.ProgressGauge.Top + WizardForm.ProgressGauge.Height + ScaleY(14);
  Half := Page.Width * 50 div 100;
  SetArrayLength(StepLabels, StepCount);
  for I := 0 to StepCount - 1 do
  begin
    StepLabels[I] := TNewStaticText.Create(WizardForm);
    StepLabels[I].Parent := Page;
    StepLabels[I].Left := 0;
    StepLabels[I].Top := Top + I * ScaleY(19);
    StepLabels[I].Width := Half - ScaleX(8);
    StepLabels[I].AutoSize := False;
    StepLabels[I].WordWrap := False;
  end;
  LogMemo := TNewMemo.Create(WizardForm);
  LogMemo.Parent := Page;
  LogMemo.Left := Half;
  LogMemo.Top := Top;
  LogMemo.Width := Page.Width - Half;
  LogMemo.Height := Page.Height - Top;
  LogMemo.ReadOnly := True;
  LogMemo.ScrollBars := ssVertical;
  LogMemo.WordWrap := False;
  LogMemo.Font.Name := 'Consolas';
  LogMemo.Font.Size := 8;
  WizardForm.FilenameLabel.Visible := False;
  WizardForm.ProgressGauge.Style := npbstMarquee;
  Cur := -1;
  ShowSteps;
end;

function PowerShell: String;
begin
  Result := ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe');
end;

// one script, its output on the page; False when it failed (its last FAILED line says why)
function RunScript(Script, Params, FirstStep, Log: String): Boolean;
var
  Code: Integer;
begin
  GoStep(FirstStep);
  FailLine := '';
  try
    Result := ExecAndLogOutput(PowerShell, '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{app}\setup\') + Script + '" ' + Params,
                               '', SW_HIDE, ewWaitUntilTerminated, Code, @OnLog) and (Code = 0);
  except
    FailLine := GetExceptionMessage;
    Result := False;
  end;
  if not Result then
  begin
    Failed := True;
    FailStep := StepNames[Cur];
    FailLog := Log;
    if FailLine = '' then FailLine := 'exit code ' + IntToStr(Code);
    AddLog(FmtMessage(CustomMessage('Failed'), [FailLine]));
  end;
end;

procedure RunSteps;
var
  HubOk, PcOk: Boolean;
  Code: Integer;
  Logs: String;
begin
  Logs := ExpandConstant('{commonappdata}\Aurora\');
  StepCount := 0;
  AddStep('runtime', 'StepRuntime');
  if WantHub then
    if Docker then
    begin
      AddStep('hub-image', 'StepHubImage');
      AddStep('hub-start', 'StepHubStart');
    end
    else
    begin
      AddStep('hub-python', 'StepHubPython');
      AddStep('hub-packages', 'StepHubPackages');
      AddStep('hub-files', 'StepHubFiles');
      AddStep('hub-start', 'StepHubStart');
    end;
  if WantPc then
  begin
    AddStep('pc-python', 'StepPcPython');
    AddStep('pc-packages', 'StepPcPackages');
    AddStep('pc-files', 'StepPcFiles');
    AddStep('pc-start', 'StepPcStart');
  end;
  if WantBoth then AddStep('pair', 'StepPair');
  MakeStepsPage;
  TimerId := SetTimer(0, 0, 500, CreateCallback(@Tick));

  RunScript('vcredist.ps1', '', 'runtime', Logs + 'install.log');
  HubOk := True;
  PcOk := True;
  if WantHub then
    if Docker then HubOk := RunScript('hub.ps1', HubArgs, 'hub-image', Logs + 'hub-install.log')
    else HubOk := RunScript('hub.ps1', HubArgs, 'hub-python', Logs + 'hub-install.log');
  if WantPc then
  begin
    PcOk := RunScript('pc\install.ps1', '-Source "' + ExpandConstant('{app}\setup\pc') + '" -Prefix "' + ExpandConstant('{autopf}\Aurora PC') + '"',
                      'pc-python', Logs + 'install.log');
    if PcOk then
    begin
      // as the user who ran the setup (their sign-in start, their settings): no output to show, it is short
      GoStep('pc-start');
      if WantBoth and HubOk then
        ExecAsOriginalUser(PowerShell, '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{app}\setup\pc\user.ps1') + '" -Prefix "' +
                           ExpandConstant('{autopf}\Aurora PC') + '" -PairHub 127.0.0.1', '', SW_HIDE, ewWaitUntilTerminated, Code)
      else
        ExecAsOriginalUser(PowerShell, '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{app}\setup\pc\user.ps1') + '" -Prefix "' +
                           ExpandConstant('{autopf}\Aurora PC') + '"', '', SW_HIDE, ewWaitUntilTerminated, Code);
    end;
  end;
  if WantBoth and HubOk and PcOk then
    RunScript('pair.ps1', '-Prefix "' + ExpandConstant('{autopf}\Aurora Hub') + '"', 'pair', Logs + 'hub-install.log');

  KillTimer(0, TimerId);
  if not Failed then
  begin
    Cur := StepCount;
    ShowSteps;
    WizardForm.StatusLabel.Caption := CustomMessage('AllDone');
  end;
  WizardForm.ProgressGauge.Style := npbstNormal;
  WizardForm.ProgressGauge.Position := WizardForm.ProgressGauge.Max;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then RunSteps;
  // Settings > Apps lists "Aurora Hub" and "Aurora PC" ([Registry]); the setup's own entry is hidden behind them
  if CurStep = ssDone then RegWriteDWordValue(HKLM, '{#Arp}\{#AppKey}', 'SystemComponent', 1);
end;

procedure OpenLogClick(Sender: TObject);
var
  R: Integer;
begin
  ShellExec('', ExpandConstant('{win}\notepad.exe'), '"' + FailLog + '"', '', SW_SHOWNORMAL, ewNoWait, R);
end;

procedure CurPageChanged(CurPageID: Integer);
var
  Url, Code: String;
  R: Integer;
begin
  if CurPageID <> wpFinished then Exit;
  if Failed then
  begin
    WizardForm.FinishedLabel.Caption := FmtMessage(CustomMessage('DoneFailed'), [FailStep, FailLine, FailLog]);
    OpenLogButton := TNewButton.Create(WizardForm);
    OpenLogButton.Parent := WizardForm.FinishedPage;
    OpenLogButton.Caption := CustomMessage('OpenLog');
    OpenLogButton.Left := WizardForm.FinishedLabel.Left;
    OpenLogButton.Top := WizardForm.FinishedLabel.Top + WizardForm.FinishedLabel.Height + ScaleY(16);
    OpenLogButton.Width := ScaleX(140);
    OpenLogButton.Height := WizardForm.NextButton.Height;
    OpenLogButton.OnClick := @OpenLogClick;
    Exit;
  end;
  if WantHub then
  begin
    Url := SetupValue('url');
    Code := SetupValue('code');
    if Code <> '' then
    begin
      WizardForm.FinishedLabel.Caption := FmtMessage(CustomMessage('DoneHub'), [Url, Code]);
      WizardForm.FinishedLabel.AdjustHeight;
      WizardForm.RunList.Top := WizardForm.FinishedLabel.Top + WizardForm.FinishedLabel.Height + ScaleY(16);
      // on the clipboard too, for a browser on another computer
      Exec(ExpandConstant('{cmd}'), '/c echo ' + Code + '| clip', '', SW_HIDE, ewWaitUntilTerminated, R);
    end
    else if Url <> '' then
      WizardForm.FinishedLabel.Caption := FmtMessage(CustomMessage('DoneHubNoCode'), [Url, ExpandConstant('{commonappdata}\Aurora\hub\state\setup_code.txt')]);
  end
  else
    WizardForm.FinishedLabel.Caption := CustomMessage('DonePc');
end;

// The setup's own uninstaller: Settings > Apps no longer shows it; uninstall.ps1 runs it after the last part, with
// both entries gone, and it removes only the setup's files. Run some other way it removes the parts still listed.
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Code: Integer;
  Purge, Ps: String;
begin
  if CurUninstallStep <> usUninstall then Exit;
  Ps := ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe');
  if RegKeyExists(HKLM, '{#Arp}\AuroraHub') then
  begin
    Purge := '';
    // silent (/VERYSILENT /SUPPRESSMSGBOXES): keeps the data
    if SuppressibleMsgBox(CustomMessage('KeepData'), mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then Purge := ' -Purge';
    Exec(Ps, '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{app}\setup\hub.ps1') + '" -Uninstall -Prefix "' +
         ExpandConstant('{autopf}\Aurora Hub') + '"' + Purge, '', SW_HIDE, ewWaitUntilTerminated, Code);
  end;
  if RegKeyExists(HKLM, '{#Arp}\AuroraPC') then
    Exec(Ps, '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{app}\setup\pc\install.ps1') + '" -Prefix "' +
         ExpandConstant('{autopf}\Aurora PC') + '" -Uninstall', '', SW_HIDE, ewWaitUntilTerminated, Code);
end;
