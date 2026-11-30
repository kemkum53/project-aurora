; AuroraSetup: the one Windows setup (Inno Setup 6). Built by build.ps1, which passes AppVersion and Payload.
;
; It installs one of three things:
;   - the Aurora hub and this PC (one computer for everything: the PC pairs with the hub without a code)
;   - only the hub (other computers join it with this same setup, "only this PC")
;   - only this PC, joining a hub that already runs
; The hub runs as a Windows service (hub.ps1, WinSW, LocalService) or in Docker Desktop. Aurora PC is install.ps1
; (machine-wide, elevated) and user.ps1 (as the user who ran the setup). The setup is small: Python and the
; packages are downloaded by the scripts. It keeps the AppId of the older "Aurora PC" setup, so it updates that one.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef Payload
  #define Payload "dist\payload"
#endif
#define PS "--headless powershell.exe -NoProfile -ExecutionPolicy Bypass -File"

[Setup]
AppId={{E5D715BF-3E0B-4485-80BD-6E53D7F80EDF}
AppName=Aurora
AppVersion={#AppVersion}
AppPublisher=Project Aurora
DefaultDirName={autopf}\Aurora
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputBaseFilename=AuroraSetup-{#AppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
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
en.Runtime=Checking the Microsoft Visual C++ runtime...
en.Installing=Installing the Aurora hub (Python and packages: several minutes the first time)...
en.InstallingPc=Installing Aurora PC...
en.Pairing=Pairing this PC with the hub...
en.DoneHub=Aurora's hub runs at %1.%n%nFinish the setup in the browser (the language model, your name, devices): it opens with the setup code already entered. The code is %2, and it is on the clipboard too.
en.DoneHubNoCode=Aurora's hub runs at %1.%n%nOpen it to finish the setup; the setup code is in %2.
en.DonePc=Aurora PC is installed. Open it from the Start menu and connect it to your hub (Connection).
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
tr.Runtime=Microsoft Visual C++ çalışma zamanı denetleniyor...
tr.Installing=Aurora hub'ı kuruluyor (Python ve paketler: ilk seferde birkaç dakika)...
tr.InstallingPc=Aurora PC kuruluyor...
tr.Pairing=Bu PC hub'a eşleştiriliyor...
tr.DoneHub=Aurora'nın hub'ı %1 adresinde çalışıyor.%n%nKurulumu tarayıcıda bitirin (dil modeli, adınız, cihazlar): sayfa kurulum kodu girilmiş olarak açılır. Kod: %2 (panoya da kopyalandı).
tr.DoneHubNoCode=Aurora'nın hub'ı %1 adresinde çalışıyor.%n%nKurulumu bitirmek için açın; kurulum kodu %2 içinde.
tr.DonePc=Aurora PC kuruldu. Başlat menüsünden açıp hub'ınıza bağlayın (Bağlantı).
tr.OpenSetup=Aurora'nın kurulumunu tarayıcıda aç
tr.KeepData=Aurora'nın verileri de silinsin mi (ayarlar, hafıza, cihazlar ve kasa)?%n%nHayır derseniz yeni bir kurulum için saklanır.

[Files]
; Into a staging folder; the scripts put everything in place (and run again on every update).
Source: "{#Payload}\*"; DestDir: "{app}\setup"; Flags: recursesubdirs ignoreversion

[Run]
Filename: "{sys}\conhost.exe"; Parameters: "{#PS} ""{app}\setup\vcredist.ps1"""; \
  StatusMsg: "{cm:Runtime}"; Flags: runhidden waituntilterminated
Filename: "{sys}\conhost.exe"; Parameters: "{#PS} ""{app}\setup\hub.ps1"" {code:HubArgs}"; \
  StatusMsg: "{cm:Installing}"; Flags: runhidden waituntilterminated; Check: WantHub
Filename: "{sys}\conhost.exe"; \
  Parameters: "{#PS} ""{app}\setup\pc\install.ps1"" -Source ""{app}\setup\pc"" -Prefix ""{autopf}\Aurora PC"""; \
  StatusMsg: "{cm:InstallingPc}"; Flags: runhidden waituntilterminated; Check: WantPc
Filename: "{sys}\conhost.exe"; \
  Parameters: "{#PS} ""{app}\setup\pc\user.ps1"" -Prefix ""{autopf}\Aurora PC"" {code:PairArg}"; \
  StatusMsg: "{cm:InstallingPc}"; Flags: runhidden waituntilterminated runasoriginaluser; Check: WantPc
Filename: "{sys}\conhost.exe"; Parameters: "{#PS} ""{app}\setup\pair.ps1"" -Prefix ""{autopf}\Aurora Hub"""; \
  StatusMsg: "{cm:Pairing}"; Flags: runhidden waituntilterminated; Check: WantBoth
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

[Code]
var
  RolePage, ModePage, OptPage, LangPage: TInputOptionWizardPage;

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

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := ((PageID = ModePage.ID) or (PageID = OptPage.ID) or (PageID = LangPage.ID)) and not WantHub;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Code: Integer;
begin
  Result := True;
  if (CurPageID = ModePage.ID) and (ModePage.SelectedValueIndex = 1) then
    if not Exec(ExpandConstant('{cmd}'), '/c docker info >nul 2>&1', '', SW_HIDE, ewWaitUntilTerminated, Code) or (Code <> 0) then
    begin
      SuppressibleMsgBox(CustomMessage('NoDocker'), mbError, MB_OK, IDOK);
      Result := False;
    end;
end;

function HubArgs(Param: String): String;
begin
  Result := '-Source "' + ExpandConstant('{app}\setup') + '" -Prefix "' + ExpandConstant('{autopf}\Aurora Hub') + '"';
  if ModePage.SelectedValueIndex = 1 then Result := Result + ' -Mode docker' else Result := Result + ' -Mode service';
  if LangPage.SelectedValueIndex = 1 then Result := Result + ' -Language tr' else Result := Result + ' -Language en';
  if not OptPage.Values[0] then Result := Result + ' -NoMemory';
  if not OptPage.Values[1] then Result := Result + ' -NoVoice';
  if OptPage.Values[2] then Result := Result + ' -Https';
end;

function PairArg(Param: String): String;
begin
  if WantBoth then Result := '-PairHub 127.0.0.1' else Result := '';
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

// the setup page with the code after # (it stays in the browser): the page enters it itself
function HubUrl(Param: String): String;
var
  Code: String;
begin
  Result := SetupValue('url');
  Code := SetupValue('code');
  if Result <> '' then Result := Result + '/setup';
  if (Result <> '') and (Code <> '') then Result := Result + '#code=' + Code;
end;

function HubRuns: Boolean;
begin
  Result := WantHub and (SetupValue('url') <> '');
end;

procedure CurPageChanged(CurPageID: Integer);
var
  Url, Code: String;
  R: Integer;
begin
  if CurPageID <> wpFinished then Exit;
  if WantHub then
  begin
    Url := SetupValue('url');
    Code := SetupValue('code');
    if Code <> '' then
    begin
      WizardForm.FinishedLabel.Caption := FmtMessage(CustomMessage('DoneHub'), [Url, Code]);
      // on the clipboard too, for a browser on another computer
      Exec(ExpandConstant('{cmd}'), '/c echo ' + Code + '| clip', '', SW_HIDE, ewWaitUntilTerminated, R);
    end
    else if Url <> '' then
      WizardForm.FinishedLabel.Caption := FmtMessage(CustomMessage('DoneHubNoCode'), [Url, ExpandConstant('{commonappdata}\Aurora\hub\state\setup_code.txt')]);
  end
  else
    WizardForm.FinishedLabel.Caption := CustomMessage('DonePc');
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Code: Integer;
  Purge: String;
begin
  if CurUninstallStep <> usUninstall then Exit;
  Purge := '';
  // silent (/VERYSILENT /SUPPRESSMSGBOXES): keeps the data
  if SuppressibleMsgBox(CustomMessage('KeepData'), mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then Purge := ' -Purge';
  Exec(ExpandConstant('{sys}\conhost.exe'), ExpandConstant('{#PS} "{app}\setup\hub.ps1" -Uninstall -Prefix "{autopf}\Aurora Hub"') + Purge,
       '', SW_HIDE, ewWaitUntilTerminated, Code);
  Exec(ExpandConstant('{sys}\conhost.exe'), ExpandConstant('{#PS} "{app}\setup\pc\install.ps1" -Prefix "{autopf}\Aurora PC" -Uninstall'),
       '', SW_HIDE, ewWaitUntilTerminated, Code);
end;
