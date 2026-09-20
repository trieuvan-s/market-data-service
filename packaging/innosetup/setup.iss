; setup.iss — Installer cho market-data-service (API service + Ⓐ EOD live daemon).
; Build: powershell -File packaging\build_exes.ps1  (tạo packaging\dist\*)
;        rồi: ISCC packaging\innosetup\setup.iss     (tạo packaging\innosetup\Output\*)

#define MyAppName "market-data-service"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "trieuvan-s"
#define DistDir "..\dist"

[Setup]
AppId={{6B7C6C0D-6C7A-4E0B-9C1E-1D9C7B3B4F10}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir=Output
OutputBaseFilename=market-data-service-setup
Compression=lzma2
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Types]
Name: "full"; Description: "Cai dat day du (API Service + EOD Data)"
Name: "custom"; Description: "Tuy chon"; Flags: iscustom

[Components]
Name: "api"; Description: "API Service (Technical/Analysis/Report/...)"; Types: full custom
Name: "eod"; Description: "EOD Data"; Types: full custom
Name: "vnstock"; Description: "VNSTOCK"; Types: custom

[Files]
; --- API service (component: api) ---
Source: "{#DistDir}\MarketDataAPI\*"; DestDir: "{app}\api\MarketDataAPI"; Flags: ignoreversion recursesubdirs createallsubdirs; Components: api
Source: "{#DistDir}\MdsTcbsLogin\*"; DestDir: "{app}\api\MdsTcbsLogin"; Flags: ignoreversion recursesubdirs createallsubdirs; Components: api
Source: "bat\start_api.bat"; DestDir: "{app}"; Components: api
Source: "bat\stop_api.bat"; DestDir: "{app}"; Components: api
Source: "bat\tcbs_login.bat"; DestDir: "{app}"; Components: api
Source: "notes\HUONG_DAN_API.txt"; DestDir: "{app}"; Components: api

; --- Ⓐ EOD live daemon (component: eod) ---
Source: "{#DistDir}\MarketDataEODDaemon\*"; DestDir: "{app}\eod\MarketDataEODDaemon"; Flags: ignoreversion recursesubdirs createallsubdirs; Components: eod
Source: "{#DistDir}\MdsVerifyOle\*"; DestDir: "{app}\eod\MdsVerifyOle"; Flags: ignoreversion recursesubdirs createallsubdirs; Components: eod
Source: "bat\start_eod_daemon.bat"; DestDir: "{app}"; Components: eod
Source: "bat\stop_eod_daemon.bat"; DestDir: "{app}"; Components: eod
Source: "bat\verify_ole.bat"; DestDir: "{app}"; Components: eod
Source: "notes\HUONG_DAN_EOD.txt"; DestDir: "{app}"; Components: eod

; --- vnstock addon installer script (component: vnstock) ---
Source: "..\vnstock_addon\install_vnstock_addon.ps1"; DestDir: "{app}\_vnstock_setup"; Components: vnstock

[Icons]
Name: "{group}\Bat API Service"; Filename: "{app}\start_api.bat"; Components: api
Name: "{group}\Tat API Service"; Filename: "{app}\stop_api.bat"; Components: api
Name: "{group}\Dang nhap TCBS (1 lan)"; Filename: "{app}\tcbs_login.bat"; Components: api
Name: "{group}\Doc huong dan - API Service"; Filename: "{app}\HUONG_DAN_API.txt"; Components: api
Name: "{group}\Bat EOD Data"; Filename: "{app}\start_eod_daemon.bat"; Components: eod
Name: "{group}\Tat EOD Data"; Filename: "{app}\stop_eod_daemon.bat"; Components: eod
Name: "{group}\Kiem tra OLE Import (an toan)"; Filename: "{app}\verify_ole.bat"; Components: eod
Name: "{group}\Doc huong dan - EOD Data"; Filename: "{app}\HUONG_DAN_EOD.txt"; Components: eod
Name: "{group}\Go cai dat"; Filename: "{uninstallexe}"

[Run]
; Cai vnstock (tai tu PyPI) - chi khi component duoc chon. Hien console de user thay tien do.
Filename: "powershell.exe"; \
    Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\_vnstock_setup\install_vnstock_addon.ps1"" -TargetDir ""{app}\api\MarketDataAPI"""; \
    StatusMsg: "Dang tai va cai vnstock tu PyPI (can Internet, co the mat vai phut)..."; \
    Flags: runascurrentuser waituntilterminated; Components: vnstock

; Mo huong dan sau khi cai xong (theo component da chon)
Filename: "{app}\HUONG_DAN_API.txt"; Description: "Doc huong dan API Service"; Flags: postinstall shellexec skipifsilent unchecked; Components: api
Filename: "{app}\HUONG_DAN_EOD.txt"; Description: "Doc huong dan EOD Data"; Flags: postinstall shellexec skipifsilent unchecked; Components: eod

[UninstallRun]
Filename: "{app}\stop_api.bat"; Flags: runhidden skipifdoesntexist; Components: api; RunOnceId: "StopApi"
Filename: "{app}\stop_eod_daemon.bat"; Flags: runhidden skipifdoesntexist; Components: eod; RunOnceId: "StopEod"

[Code]
var
  CompNameLabel: TNewStaticText;
  CompDescLabel: TNewStaticText;

const
  CompDetail0 = 'Du lieu FA+TA cho AI agent (Technical/Analysis/Report/...). Can dang nhap TCBS 1 lan de lay du lieu FA.';
  CompDetail1 = 'Poll gia trong phien, nap AmiBroker (thay the Metakit). Khong can tai khoan.';
  CompDetail2 = 'Nguon FA THAY THE, dung khi KHONG co tai khoan TCBS. Se TAI TU PyPI luc cai dat (can Internet, ~150-250MB). Gioi han: chi 4 ky bao cao gan nhat (ban mien phi). CAN chon kem ''API Service''.';

procedure UpdateComponentDescription;
begin
  if CompNameLabel = nil then exit;
  case WizardForm.ComponentsList.ItemIndex of
    0: begin CompNameLabel.Caption := 'API Service'; CompDescLabel.Caption := CompDetail0; end;
    1: begin CompNameLabel.Caption := 'EOD Data'; CompDescLabel.Caption := CompDetail1; end;
    2: begin CompNameLabel.Caption := 'VNSTOCK'; CompDescLabel.Caption := CompDetail2; end;
  else
    begin CompNameLabel.Caption := ''; CompDescLabel.Caption := ''; end;
  end;
end;

procedure OnComponentsListClickCheck(Sender: TObject);
begin
  UpdateComponentDescription;
end;

procedure InitializeWizard();
var
  ListBottom: Integer;
begin
  // Thu nho danh sach de lay cho hien panel mo ta chi tiet (ten dam + mo ta) ben duoi
  WizardForm.ComponentsList.Height := WizardForm.ComponentsList.Height - 70;
  ListBottom := WizardForm.ComponentsList.Top + WizardForm.ComponentsList.Height;

  CompNameLabel := TNewStaticText.Create(WizardForm);
  CompNameLabel.Parent := WizardForm.SelectComponentsPage;
  CompNameLabel.Left := WizardForm.ComponentsList.Left;
  CompNameLabel.Top := ListBottom + 10;
  CompNameLabel.Width := WizardForm.ComponentsList.Width;
  CompNameLabel.AutoSize := True;
  CompNameLabel.Font.Style := [fsBold];

  CompDescLabel := TNewStaticText.Create(WizardForm);
  CompDescLabel.Parent := WizardForm.SelectComponentsPage;
  CompDescLabel.Left := WizardForm.ComponentsList.Left;
  CompDescLabel.Top := CompNameLabel.Top + CompNameLabel.Height + 4;
  CompDescLabel.Width := WizardForm.ComponentsList.Width;
  CompDescLabel.Height := 48;
  CompDescLabel.AutoSize := False;
  CompDescLabel.WordWrap := True;

  WizardForm.ComponentsList.OnClickCheck := @OnComponentsListClickCheck;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if CurPageID = wpSelectComponents then
  begin
    WizardForm.ComponentsList.ItemIndex := 0;
    UpdateComponentDescription;
  end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if (CurPageID = wpSelectComponents) then
  begin
    if not WizardIsComponentSelected('api') and not WizardIsComponentSelected('eod') then
    begin
      MsgBox('Chon it nhat 1 trong 2: API Service hoac EOD Data.', mbError, MB_OK);
      Result := False;
      exit;
    end;
    if WizardIsComponentSelected('vnstock') and not WizardIsComponentSelected('api') then
    begin
      MsgBox('VNSTOCK can duoc chon kem "API Service" (VNSTOCK la nguon FA thay the cho ' +
             'API Service). Vui long chon them "API Service" hoac bo chon VNSTOCK.',
             mbError, MB_OK);
      Result := False;
      exit;
    end;
  end;
end;
