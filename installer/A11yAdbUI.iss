; Inno Setup Script for A11yAdbUI
; Accessible Graphical User Interface for Android Debug Bridge (ADB)

#define MyAppName "A11yAdbUI"
; The release pipeline passes the real version with /DMyAppVersion=<version>
; (taken from a11yadbui.__version__). The value below is only a local fallback.
#ifndef MyAppVersion
  #define MyAppVersion "1.0.0"
#endif
#define MyAppPublisher "tecwindow"
#define MyAppCopyright "Copyright (C) 2026 tecwindow & A11yAdbUI Contributors"
#define MyAppDescription "Accessible Graphical User Interface for Android Debug Bridge (ADB)"
#define MyAppURL "https://github.com/MesterPerfect/A11yAdbUI"
#define MyPublisherURL "https://tecwindow.net"
#define MyAppExeName "A11yAdbUI.exe"
#define SourceDistDir "..\dist\A11yAdbUI"

[Setup]
AppId={{C626A3B9-93C0-4F54-95C4-70EB846C7E20}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppCopyright={#MyAppCopyright}
AppPublisherURL={#MyPublisherURL}
AppSupportURL={#MyAppURL}/issues
AppUpdatesURL={#MyAppURL}/releases
AppComments={#MyAppDescription}
DefaultDirName={autopf}\tecwindow\{#MyAppName}
DefaultGroupName=tecwindow\{#MyAppName}
DisableProgramGroupPage=no
OutputDir=..\dist\installer
OutputBaseFilename=A11yAdbUI_Windows_Installer_v{#MyAppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
MinVersion=10.0.10240
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin

VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription={#MyAppDescription}
VersionInfoProductName={#MyAppName}
VersionInfoProductVersion={#MyAppVersion}
VersionInfoVersion={#MyAppVersion}.0
VersionInfoCopyright={#MyAppCopyright}

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "ar"; MessagesFile: "compiler:Languages\Arabic.isl"

[CustomMessages]
en.CreateDesktopShortcut=Create a desktop shortcut
ar.CreateDesktopShortcut=إنشاء اختصار على سطح المكتب
en.CreateStartMenuFolder=Create a Start Menu folder
ar.CreateStartMenuFolder=إنشاء مجلد في قائمة ابدأ
en.UserGuide=User Guide
ar.UserGuide=دليل المستخدم
en.LaunchProgram=Launch A11yAdbUI
ar.LaunchProgram=تشغيل A11yAdbUI
en.VisitWebsite=Visit tecwindow website
ar.VisitWebsite=زيارة موقع tecwindow
en.RemoveSettings=Remove A11yAdbUI settings and user data
ar.RemoveSettings=إزالة إعدادات وبيانات مستخدم A11yAdbUI
en.ConfirmUninstallPrompt=Are you sure you want to completely remove A11yAdbUI and all of its components?
ar.ConfirmUninstallPrompt=هل أنت متأكد من رغبتك في إزالة A11yAdbUI وكافة مكوناته بالكامل؟

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopShortcut}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "startmenufolder"; Description: "{cm:CreateStartMenuFolder}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#SourceDistDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: startmenufolder
Name: "{group}\{cm:UserGuide}"; Filename: "{app}\docs\user_guide_en.html"; Tasks: startmenufolder; Languages: en
Name: "{group}\{cm:UserGuide}"; Filename: "{app}\docs\user_guide_ar.html"; Tasks: startmenufolder; Languages: ar
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"; Tasks: startmenufolder
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram}"; Flags: postinstall nowait skipifsilent
Filename: "{#MyPublisherURL}"; Description: "{cm:VisitWebsite}"; Flags: postinstall shellexec skipifsilent unchecked

[Code]
var
  ShouldRemoveSettings: Boolean;

procedure PersistSelectedLanguage(LangCode: String);
var
  ConfigDir, ConfigFile: String;
  RawJson, Prefix, Suffix, LangAnsi: AnsiString;
  KeyPos, ColonPos, QuoteStart, QuoteEnd, BracePos, I: Integer;
  HasOtherKeys: Boolean;
begin
  { Persist the installer wizard's selected language into settings.json so the
    application launches in the language chosen during installation, while
    preserving any existing settings in the JSON file. }
  ConfigDir := ExpandConstant('{userappdata}\tecwindow\a11yAdbUI\config');
  ConfigFile := ConfigDir + '\settings.json';

  if not ForceDirectories(ConfigDir) then
    Exit;

  LangAnsi := AnsiString(LangCode);

  if FileExists(ConfigFile) and LoadStringFromFile(ConfigFile, RawJson) then
  begin
    KeyPos := Pos('"language"', RawJson);
    if KeyPos > 0 then
    begin
      ColonPos := 0;
      for I := KeyPos + Length('"language"') to Length(RawJson) do
      begin
        if RawJson[I] = ':' then
        begin
          ColonPos := I;
          Break;
        end
        else if (RawJson[I] <> ' ') and (RawJson[I] <> #9) and (RawJson[I] <> #13) and (RawJson[I] <> #10) then
          Break;
      end;

      if ColonPos > 0 then
      begin
        QuoteStart := 0;
        for I := ColonPos + 1 to Length(RawJson) do
        begin
          if RawJson[I] = '"' then
          begin
            QuoteStart := I;
            Break;
          end;
        end;

        if QuoteStart > 0 then
        begin
          QuoteEnd := 0;
          for I := QuoteStart + 1 to Length(RawJson) do
          begin
            if RawJson[I] = '"' then
            begin
              QuoteEnd := I;
              Break;
            end;
          end;

          if QuoteEnd > QuoteStart then
          begin
            Prefix := Copy(RawJson, 1, QuoteStart);
            Suffix := Copy(RawJson, QuoteEnd, Length(RawJson) - QuoteEnd + 1);
            SaveStringToFile(ConfigFile, Prefix + LangAnsi + Suffix, False);
            Exit;
          end;
        end;
      end;
    end;

    BracePos := Pos('{', RawJson);
    if BracePos > 0 then
    begin
      HasOtherKeys := Pos('"', Copy(RawJson, BracePos + 1, Length(RawJson) - BracePos)) > 0;
      if HasOtherKeys then
      begin
        Prefix := Copy(RawJson, 1, BracePos);
        Suffix := Copy(RawJson, BracePos + 1, Length(RawJson) - BracePos);
        SaveStringToFile(
          ConfigFile,
          Prefix + #13#10 + '  "language": "' + LangAnsi + '",' + Suffix,
          False
        );
        Exit;
      end;
    end;
  end;

  RawJson := '{' + #13#10 +
             '  "language": "' + LangAnsi + '"' + #13#10 +
             '}';
  SaveStringToFile(ConfigFile, RawJson, False);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    PersistSelectedLanguage(ActiveLanguage);
  end;
end;

function InitializeUninstall(): Boolean;
var
  ConfirmForm: TSetupForm;
  PromptLabel: TLabel;
  RemoveSettingsCheck: TNewCheckBox;
  YesBtn, NoBtn: TNewButton;
  ResultCode: Integer;
begin
  ShouldRemoveSettings := False;

  ConfirmForm := CreateCustomForm(ScaleX(440), ScaleY(180), False, True);
  try
    ConfirmForm.Caption := SetupMessage(msgUninstallAppTitle);
    ConfirmForm.Position := poScreenCenter;

    PromptLabel := TLabel.Create(ConfirmForm);
    PromptLabel.Parent := ConfirmForm;
    PromptLabel.Left := ScaleX(20);
    PromptLabel.Top := ScaleY(20);
    PromptLabel.Width := ScaleX(400);
    PromptLabel.Height := ScaleY(50);
    PromptLabel.AutoSize := False;
    PromptLabel.WordWrap := True;
    PromptLabel.Caption := CustomMessage('ConfirmUninstallPrompt');

    RemoveSettingsCheck := TNewCheckBox.Create(ConfirmForm);
    RemoveSettingsCheck.Parent := ConfirmForm;
    RemoveSettingsCheck.Left := ScaleX(20);
    RemoveSettingsCheck.Top := ScaleY(85);
    RemoveSettingsCheck.Width := ScaleX(400);
    RemoveSettingsCheck.Height := ScaleY(24);
    RemoveSettingsCheck.Caption := CustomMessage('RemoveSettings');
    RemoveSettingsCheck.Checked := False;

    YesBtn := TNewButton.Create(ConfirmForm);
    YesBtn.Parent := ConfirmForm;
    YesBtn.Left := ScaleX(240);
    YesBtn.Top := ScaleY(130);
    YesBtn.Width := ScaleX(85);
    YesBtn.Height := ScaleY(30);
    YesBtn.Caption := SetupMessage(msgButtonYes);
    YesBtn.ModalResult := mrOk;
    YesBtn.Default := True;

    NoBtn := TNewButton.Create(ConfirmForm);
    NoBtn.Parent := ConfirmForm;
    NoBtn.Left := ScaleX(335);
    NoBtn.Top := ScaleY(130);
    NoBtn.Width := ScaleX(85);
    NoBtn.Height := ScaleY(30);
    NoBtn.Caption := SetupMessage(msgButtonNo);
    NoBtn.ModalResult := mrCancel;
    NoBtn.Cancel := True;

    ResultCode := ConfirmForm.ShowModal;
    if ResultCode = mrOk then
    begin
      ShouldRemoveSettings := RemoveSettingsCheck.Checked;
      Result := True;
    end
    else
    begin
      Result := False;
    end;
  finally
    ConfirmForm.Free;
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  AppDataDir, ParentDir: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    if ShouldRemoveSettings then
    begin
      AppDataDir := ExpandConstant('{userappdata}\tecwindow\a11yAdbUI');
      if DirExists(AppDataDir) then
      begin
        DelTree(AppDataDir, True, True, True);
      end;
      ParentDir := ExpandConstant('{userappdata}\tecwindow');
      if DirExists(ParentDir) then
      begin
        RemoveDir(ParentDir);
      end;
    end;
  end;
end;
