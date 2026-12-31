; Jellyfin DB Editor — Windows x86/x64 machine-wide installer
; Build with NSIS 3.11 (makensis). Contains both the x64 and x86 portable
; payloads and installs the one matching the current Windows architecture.

Unicode true
!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"
!include "WinVer.nsh"
!include "FileFunc.nsh"
!include "nsDialogs.nsh"

!ifndef PAYLOAD_X64
  !define PAYLOAD_X64 "installer-payload-x64"
!endif
!ifndef PAYLOAD_X86
  !define PAYLOAD_X86 "installer-payload-x86"
!endif
!ifndef APP_VERSION
  !define APP_VERSION "1.0.5"
!endif
!ifndef OUT_FILE
  !define OUT_FILE "jellyfin-db-editor_${APP_VERSION}_windows_x86_x64_setup.exe"
!endif
!ifndef ICON_FILE
  !define ICON_FILE ""
!endif

!define APP_NAME "Jellyfin DB Editor"
!define APP_EXE "jellyfin-db-editor.exe"
!define APP_PUBLISHER "Jellyfin DB Editor contributors"
!define APP_URL "https://github.com/falezor/Jellyfin-Database-editor"
!define UNINST_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\JellyfinDbEditor"
!define WEBVIEW2_BOOTSTRAPPER_URL "https://go.microsoft.com/fwlink/p/?LinkId=2124703"

!ifdef WEBVIEW2_OFFLINE_X64
  !define INSTALLER_FLAVOR "x86/x64, offline WebView2 x64"
!else
  !define INSTALLER_FLAVOR "x86/x64"
!endif

Var WebView2Page
Var WebView2Check
Var WebView2Selected
Var WebView2File
Var WebView2Dir

Name "${APP_NAME}"
OutFile "${OUT_FILE}"
InstallDir "$PROGRAMFILES\Jellyfin DB Editor"
InstallDirRegKey HKLM "${UNINST_KEY}" "InstallLocation"
RequestExecutionLevel admin
SetCompressor /SOLID lzma
SetCompressorDictSize 64
BrandingText "${APP_NAME} ${APP_VERSION} — x86/x64"
ShowInstDetails show
ShowUninstDetails show
XPStyle on
ManifestDPIAware true

; Windows requires four fields. Fill in zero only for stable X.Y.Z releases.
!searchparse "v${APP_VERSION}.0." "v" JF_MAJOR "." JF_MINOR "." JF_PATCH "." JF_BUILD "."
VIProductVersion "${JF_MAJOR}.${JF_MINOR}.${JF_PATCH}.${JF_BUILD}"
VIAddVersionKey "ProductName" "${APP_NAME}"
VIAddVersionKey "FileDescription" "${APP_NAME} installer (${INSTALLER_FLAVOR})"
VIAddVersionKey "FileVersion" "${APP_VERSION}"
VIAddVersionKey "ProductVersion" "${APP_VERSION}"
VIAddVersionKey "LegalCopyright" "MIT License — ${APP_PUBLISHER}"
!ifdef WEBVIEW2_OFFLINE_X64
  VIAddVersionKey "OriginalFilename" "jellyfin-db-editor_${APP_VERSION}_windows_x64_offline_setup.exe"
!else
  VIAddVersionKey "OriginalFilename" "jellyfin-db-editor_${APP_VERSION}_windows_x86_x64_setup.exe"
!endif

!if "${ICON_FILE}" != ""
  Icon "${ICON_FILE}"
  !define MUI_ICON "${ICON_FILE}"
  !define MUI_UNICON "${ICON_FILE}"
!endif

!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_LINK "Project page"
!define MUI_FINISHPAGE_LINK_LOCATION "${APP_URL}"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_LICENSE "${PAYLOAD_X64}\LICENSE"
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_DIRECTORY
Page custom WebView2PageCreate WebView2PageLeave
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_UNPAGE_FINISH

!insertmacro MUI_LANGUAGE "English"
!insertmacro MUI_LANGUAGE "Polish"

LangString RequiresWin10 ${LANG_ENGLISH} "Jellyfin DB Editor requires Windows 10 or newer."
LangString RequiresWin10 ${LANG_POLISH} "Jellyfin DB Editor wymaga systemu Windows 10 lub nowszego."
LangString WebViewMissing ${LANG_ENGLISH} "Microsoft Edge WebView2 Runtime was not detected.$\r$\n$\r$\nThe application will still start and open in your default browser. Install WebView2 for the native window:$\r$\nhttps://go.microsoft.com/fwlink/p/?LinkId=2124703"
LangString WebViewMissing ${LANG_POLISH} "Nie wykryto środowiska Microsoft Edge WebView2.$\r$\n$\r$\nAplikacja nadal uruchomi się i otworzy w domyślnej przeglądarce. Zainstaluj WebView2, aby korzystać z natywnego okna:$\r$\nhttps://go.microsoft.com/fwlink/p/?LinkId=2124703"
LangString WebViewPageTitle ${LANG_ENGLISH} "Microsoft Edge WebView2"
LangString WebViewPageTitle ${LANG_POLISH} "Microsoft Edge WebView2"
LangString WebViewPageSubtitle ${LANG_ENGLISH} "Install the runtime for the native window"
LangString WebViewPageSubtitle ${LANG_POLISH} "Zainstaluj środowisko dla natywnego okna"
LangString WebViewPageTextOnline ${LANG_ENGLISH} "The Microsoft Edge WebView2 Runtime was not detected. Jellyfin DB Editor can still run in your default browser, but the native window needs this runtime.$\r$\n$\r$\nInstalling it now requires an internet connection."
LangString WebViewPageTextOnline ${LANG_POLISH} "Nie wykryto środowiska Microsoft Edge WebView2. Jellyfin DB Editor może nadal działać w domyślnej przeglądarce, ale natywne okno wymaga tego środowiska.$\r$\n$\r$\nInstalacja wymaga połączenia z internetem."
LangString WebViewPageTextOffline ${LANG_ENGLISH} "The Microsoft Edge WebView2 Runtime was not detected. Jellyfin DB Editor can still run in your default browser, but the native window needs this runtime.$\r$\n$\r$\nThis installer contains the WebView2 x64 offline package; no internet connection is required."
LangString WebViewPageTextOffline ${LANG_POLISH} "Nie wykryto środowiska Microsoft Edge WebView2. Jellyfin DB Editor może nadal działać w domyślnej przeglądarce, ale natywne okno wymaga tego środowiska.$\r$\n$\r$\nTen instalator zawiera pakiet offline WebView2 x64; połączenie z internetem nie jest wymagane."
LangString WebViewInstallCheckOnline ${LANG_ENGLISH} "Install Microsoft Edge WebView2 Runtime (download from Microsoft)"
LangString WebViewInstallCheckOnline ${LANG_POLISH} "Zainstaluj Microsoft Edge WebView2 Runtime (pobierz z Microsoftu)"
LangString WebViewInstallCheckOffline ${LANG_ENGLISH} "Install Microsoft Edge WebView2 Runtime (included offline package)"
LangString WebViewInstallCheckOffline ${LANG_POLISH} "Zainstaluj Microsoft Edge WebView2 Runtime (pakiet offline w instalatorze)"
LangString WebViewDownloading ${LANG_ENGLISH} "Downloading the Microsoft Edge WebView2 bootstrapper..."
LangString WebViewDownloading ${LANG_POLISH} "Pobieranie instalatora Microsoft Edge WebView2..."
LangString WebViewPreparing ${LANG_ENGLISH} "Preparing the included WebView2 package..."
LangString WebViewPreparing ${LANG_POLISH} "Przygotowywanie dołączonego pakietu WebView2..."
LangString WebViewInstalling ${LANG_ENGLISH} "Installing Microsoft Edge WebView2 Runtime..."
LangString WebViewInstalling ${LANG_POLISH} "Instalowanie środowiska Microsoft Edge WebView2..."
LangString WebViewInstalled ${LANG_ENGLISH} "Microsoft Edge WebView2 Runtime is installed."
LangString WebViewInstalled ${LANG_POLISH} "Środowisko Microsoft Edge WebView2 zostało zainstalowane."
LangString WebViewVerifying ${LANG_ENGLISH} "Verifying the Microsoft signature of the WebView2 installer..."
LangString WebViewVerifying ${LANG_POLISH} "Sprawdzanie podpisu Microsoftu na instalatorze WebView2..."
LangString WebViewDownloadFailed ${LANG_ENGLISH} "Could not download or verify the Microsoft Edge WebView2 bootstrapper. The editor will use the default browser if WebView2 is unavailable."
LangString WebViewDownloadFailed ${LANG_POLISH} "Nie udało się pobrać lub zweryfikować bootstrappera Microsoft Edge WebView2. Jeśli WebView2 jest niedostępne, edytor otworzy się w domyślnej przeglądarce."
LangString WebViewInstallFailed ${LANG_ENGLISH} "The Microsoft Edge WebView2 Runtime installation did not complete. The editor will use the default browser if WebView2 is unavailable."
LangString WebViewInstallFailed ${LANG_POLISH} "Instalacja środowiska Microsoft Edge WebView2 nie została ukończona. Jeśli WebView2 jest niedostępne, edytor otworzy się w domyślnej przeglądarce."
LangString WebViewOfflineUnsupported ${LANG_ENGLISH} "This offline installer contains the WebView2 x64 package. On 32-bit Windows, use the online installer or the Microsoft download link instead."
LangString WebViewOfflineUnsupported ${LANG_POLISH} "Ten instalator offline zawiera pakiet WebView2 x64. W 32-bitowym Windows użyj instalatora online albo linku do pobrania od Microsoftu."
LangString SecApp ${LANG_ENGLISH} "Application (required)"
LangString SecApp ${LANG_POLISH} "Aplikacja (wymagane)"
LangString SecAppDesc ${LANG_ENGLISH} "Installs Jellyfin DB Editor ${APP_VERSION} and its Start Menu shortcut for all users. The x64 or x86 payload is selected automatically."
LangString SecAppDesc ${LANG_POLISH} "Instaluje Jellyfin DB Editor ${APP_VERSION} i skrót w menu Start dla wszystkich użytkowników. Wersja x64 lub x86 jest wybierana automatycznie."
LangString SecDesktop ${LANG_ENGLISH} "Desktop shortcut"
LangString SecDesktop ${LANG_POLISH} "Skrót na pulpicie"
LangString SecDesktopDesc ${LANG_ENGLISH} "Creates a Jellyfin DB Editor shortcut on the desktop."
LangString SecDesktopDesc ${LANG_POLISH} "Tworzy skrót Jellyfin DB Editor na pulpicie."

Function .onInit
  !insertmacro MUI_LANGDLL_DISPLAY
  InitPluginsDir
  ${IfNot} ${AtLeastWin10}
    MessageBox MB_ICONSTOP "$(RequiresWin10)"
    Abort
  ${EndIf}
  ; Standard machine-wide location. The x64 payload goes to Program Files;
  ; the x86 payload goes to Program Files on 32-bit Windows.
  ReadRegStr $0 HKLM "${UNINST_KEY}" "InstallLocation"
  ${If} $0 == ""
    ${If} ${RunningX64}
      StrCpy $INSTDIR "$PROGRAMFILES64\Jellyfin DB Editor"
    ${Else}
      StrCpy $INSTDIR "$PROGRAMFILES32\Jellyfin DB Editor"
    ${EndIf}
  ${Else}
    StrCpy $INSTDIR $0
  ${EndIf}
FunctionEnd

Function ReadWebView2Version
  StrCpy $0 ""
  SetRegView 64
  ReadRegStr $0 HKLM "SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}" "pv"
  ${If} $0 == ""
    ReadRegStr $0 HKLM "SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}" "pv"
  ${EndIf}
  SetRegView 32
  ${If} $0 == ""
    ReadRegStr $0 HKLM "SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}" "pv"
  ${EndIf}
  ${If} $0 == ""
    ReadRegStr $0 HKCU "Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}" "pv"
  ${EndIf}
FunctionEnd

Function CheckWebView2
  Call ReadWebView2Version
  ${If} $0 == ""
    ${IfNot} ${Silent}
      MessageBox MB_ICONINFORMATION|MB_OK "$(WebViewMissing)"
    ${EndIf}
  ${EndIf}
FunctionEnd

Function WebView2PageCreate
  StrCpy $WebView2Selected ${BST_UNCHECKED}
  Call ReadWebView2Version
  ${If} $0 != ""
    Abort
  ${EndIf}
!ifdef WEBVIEW2_OFFLINE_X64
  ${IfNot} ${RunningX64}
    Abort
  ${EndIf}
!endif
  !insertmacro MUI_HEADER_TEXT "$(WebViewPageTitle)" "$(WebViewPageSubtitle)"
  nsDialogs::Create 1018
  Pop $WebView2Page
  ${If} $WebView2Page == error
    Abort
  ${EndIf}

!ifdef WEBVIEW2_OFFLINE_X64
  ${NSD_CreateLabel} 0 0 100% 42u "$(WebViewPageTextOffline)"
!else
  ${NSD_CreateLabel} 0 0 100% 42u "$(WebViewPageTextOnline)"
!endif
  Pop $0

!ifdef WEBVIEW2_OFFLINE_X64
  ${NSD_CreateCheckBox} 0 48u 100% 22u "$(WebViewInstallCheckOffline)"
!else
  ${NSD_CreateCheckBox} 0 48u 100% 22u "$(WebViewInstallCheckOnline)"
!endif
  Pop $WebView2Check

  nsDialogs::Show
FunctionEnd

Function WebView2PageLeave
  ${NSD_GetState} $WebView2Check $WebView2Selected
FunctionEnd

!ifndef WEBVIEW2_OFFLINE_X64
Function DownloadWebView2
  StrCpy $R0 "$SYSDIR\curl.exe"
  ${If} ${RunningX64}
    IfFileExists "$WINDIR\Sysnative\curl.exe" 0 +2
      StrCpy $R0 "$WINDIR\Sysnative\curl.exe"
  ${EndIf}
  IfFileExists "$R0" 0 dw_fail

  StrCpy $WebView2File "$WebView2Dir\MicrosoftEdgeWebview2Setup.exe"
  DetailPrint "$(WebViewDownloading)"
  nsExec::Exec /TIMEOUT=310000 '"$R0" -q --proto =https --proto-redir =https --location --fail --retry 2 --retry-max-time 300 --connect-timeout 15 --max-time 300 --silent --show-error --output "$WebView2File" "${WEBVIEW2_BOOTSTRAPPER_URL}"'
  Pop $R1
  StrCmp $R1 "0" 0 dw_fail

  Goto dw_done
dw_fail:
  DetailPrint "$(WebViewDownloadFailed)"
  ${If} $WebView2File != ""
    Delete "$WebView2File"
    StrCpy $WebView2File ""
  ${EndIf}
dw_done:
FunctionEnd
!endif

Function InstallWebView2
  DetailPrint "$(WebViewVerifying)"
  System::Call 'kernel32::SetEnvironmentVariableW(w "JF_WEBVIEW2_FILE", w "$WebView2File") i.r0'
  StrCmp $0 0 verify_failed
  ; Hold a read-only handle through verification and process startup.
  DetailPrint "$(WebViewInstalling)"
  nsExec::Exec /TIMEOUT=720000 `"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -NonInteractive -Command "$$ErrorActionPreference='Stop'; $$p=$$env:JF_WEBVIEW2_FILE; $$f=[IO.File]::OpenRead($$p); try { $$s=Get-AuthenticodeSignature -LiteralPath $$p; if ($$s.Status -ne 'Valid' -or $$s.SignerCertificate.GetNameInfo('SimpleName',$$false) -ne 'Microsoft Corporation' -or $$s.SignerCertificate.Subject -notmatch '(^|, )O=Microsoft Corporation(,|$$)') { exit 1 }; $$proc=Start-Process -FilePath $$p -ArgumentList '/silent /install' -PassThru -Wait; exit $$proc.ExitCode } finally { $$f.Dispose() }"`
  Pop $R0
  System::Call 'kernel32::SetEnvironmentVariableW(w "JF_WEBVIEW2_FILE", p 0)'
  Goto verify_done
verify_failed:
  StrCpy $R0 1
verify_done:
  Call ReadWebView2Version
  ${If} $R0 == "0"
    StrCpy $R1 0
    ${While} $0 == ""
      ${If} $R1 >= 20
        ${ExitWhile}
      ${EndIf}
      Sleep 500
      IntOp $R1 $R1 + 1
      Call ReadWebView2Version
    ${EndWhile}
  ${EndIf}
  ${If} $0 != ""
    DetailPrint "$(WebViewInstalled)"
  ${Else}
    DetailPrint "WebView2: $R0"
    DetailPrint "$(WebViewInstallFailed)"
  ${EndIf}
FunctionEnd

; Sections run on NSIS's install thread. The dialog stays responsive while
; WebView2 is downloaded, extracted or installed.
Section -WebView2
  SectionIn RO
  ${If} $WebView2Selected != ${BST_CHECKED}
    Return
  ${EndIf}
  Call ReadWebView2Version
  ${If} $0 != ""
    Return
  ${EndIf}

  ; Create a fresh directory directly under protected Program Files.
  System::Call 'ole32::CoCreateGuid(g .r1) i.r0'
  StrCmp $0 0 0 stage_failed
  StrCpy $WebView2Dir "$PROGRAMFILES\JF-WebView2-$1"
  System::Call 'kernel32::CreateDirectoryW(w "$WebView2Dir", p 0) i.r0'
  StrCmp $0 0 stage_failed
  SetOutPath "$WebView2Dir"
!ifdef WEBVIEW2_OFFLINE_X64
  DetailPrint "$(WebViewPreparing)"
  File /oname=MicrosoftEdgeWebView2RuntimeInstallerX64.exe "${WEBVIEW2_OFFLINE_X64}"
  StrCpy $WebView2File "$WebView2Dir\MicrosoftEdgeWebView2RuntimeInstallerX64.exe"
!else
  Call DownloadWebView2
!endif
  ${If} $WebView2File != ""
    Call InstallWebView2
    Delete "$WebView2File"
  ${EndIf}
  SetOutPath "$SYSDIR"
  RMDir "$WebView2Dir"
  Return
stage_failed:
  DetailPrint "$(WebViewInstallFailed)"
SectionEnd

Var JFStage
Var JFFailed

; Never include settings, working databases, history, or backup directories.
!macro JFFiles action
  !insertmacro ${action} "_internal"
  !insertmacro ${action} "licenses"
  !insertmacro ${action} "README.md"
  !insertmacro ${action} "README-extensive.md"
  !insertmacro ${action} "README-extensivePL.md"
  !insertmacro ${action} "LICENSE"
  !insertmacro ${action} "Versions.md"
  !insertmacro ${action} "Wersje.md"
  !insertmacro ${action} "BUILD-INFO.txt"
  !insertmacro ${action} "RUN-ME.txt"
  !insertmacro ${action} "SHA256SUMS.txt"
  !insertmacro ${action} "Uninstall.exe"
  !insertmacro ${action} "${APP_EXE}"
!macroend

!macro JFSave item
  ${If} ${FileExists} "$INSTDIR\${item}"
    ClearErrors
    Rename "$INSTDIR\${item}" "$JFStage\old\${item}"
    IfErrors jf_saved_only
  ${EndIf}
!macroend
!macro JFDeploy item
  ${If} ${FileExists} "$JFStage\new\${item}"
    ClearErrors
    Rename "$JFStage\new\${item}" "$INSTDIR\${item}"
    IfErrors jf_undo
  ${EndIf}
!macroend
!macro JFWithdraw item
  ${If} ${FileExists} "$INSTDIR\${item}"
    ClearErrors
    Rename "$INSTDIR\${item}" "$JFStage\new\${item}"
    IfErrors 0 +2
    StrCpy $JFFailed 1
  ${EndIf}
!macroend
!macro JFRestore item
  ${If} ${FileExists} "$JFStage\old\${item}"
    ClearErrors
    Rename "$JFStage\old\${item}" "$INSTDIR\${item}"
    IfErrors 0 +2
    StrCpy $JFFailed 1
  ${EndIf}
!macroend

Section "Application" SEC_APP
  SectionIn RO
  SetShellVarContext all
  SetOutPath "$INSTDIR"

  ; Extract everything before touching the previous installation. The GUID
  ; belongs to this transaction and the moves stay on the same filesystem.
  System::Call 'ole32::CoCreateGuid(g .r1) i.r0'
  StrCmp $0 0 0 jf_init_failed
  StrCpy $JFStage "$INSTDIR\.jf-update-$1"
  System::Call 'kernel32::CreateDirectoryW(w "$JFStage", p 0) i.r0'
  StrCmp $0 0 jf_init_failed
  ClearErrors
  CreateDirectory "$JFStage\old"
  SetOutPath "$JFStage\new"
  IfErrors jf_invalid
  ${If} ${RunningX64}
    File /r "${PAYLOAD_X64}\*.*"
  ${Else}
    File /r "${PAYLOAD_X86}\*.*"
  ${EndIf}
  IfErrors jf_invalid
  WriteUninstaller "$JFStage\new\Uninstall.exe"
  IfErrors jf_invalid
  SetOutPath "$INSTDIR"
  IfFileExists "$JFStage\new\_internal\*.*" 0 jf_invalid
  GetDLLVersion "$EXEPATH" $2 $3
  IfErrors jf_invalid
  GetDLLVersion "$JFStage\new\${APP_EXE}" $4 $5
  IfErrors jf_invalid
  StrCmp $2 $4 0 jf_invalid
  StrCmp $3 $5 0 jf_invalid
  !insertmacro JFFiles JFSave
  !insertmacro JFFiles JFDeploy
  IfFileExists "$INSTDIR\_internal\*.*" 0 jf_undo
  IfFileExists "$INSTDIR\Uninstall.exe" 0 jf_undo
  GetDLLVersion "$INSTDIR\${APP_EXE}" $4 $5
  IfErrors jf_undo
  StrCmp $2 $4 0 jf_undo
  StrCmp $3 $5 0 jf_undo
  Goto jf_success

jf_undo:
  StrCpy $JFFailed 0
  !insertmacro JFFiles JFWithdraw
  Goto jf_restore
jf_saved_only:
  StrCpy $JFFailed 0
jf_restore:
  !insertmacro JFFiles JFRestore
  StrCmp $JFFailed 0 jf_reverted
  DetailPrint "Recovery incomplete. Preserve $JFStage"
  SetErrorLevel 42
  Abort
jf_reverted:
  RMDir /r "$JFStage"
  SetErrorLevel 41
  Abort
jf_invalid:
  SetOutPath "$INSTDIR"
  RMDir /r "$JFStage"
jf_init_failed:
  SetErrorLevel 40
  Abort
jf_success:
  RMDir /r "$JFStage"

  ; Remove shortcuts created by older builds with different casing.
  Delete "$SMPROGRAMS\Jellyfin DB editor\Jellyfin DB editor.lnk"
  Delete "$SMPROGRAMS\Jellyfin DB editor\Uninstall Jellyfin DB editor.lnk"
  RMDir "$SMPROGRAMS\Jellyfin DB editor"
  Delete "$DESKTOP\Jellyfin DB editor.lnk"

  CreateDirectory "$SMPROGRAMS\Jellyfin DB Editor"
  CreateShortCut "$SMPROGRAMS\Jellyfin DB Editor\Jellyfin DB Editor.lnk" "$INSTDIR\${APP_EXE}" "" "$INSTDIR\${APP_EXE}" 0 SW_SHOWNORMAL "" "Browse and edit the Jellyfin database."
  CreateShortCut "$SMPROGRAMS\Jellyfin DB Editor\Uninstall Jellyfin DB Editor.lnk" "$INSTDIR\Uninstall.exe"

  WriteRegStr HKLM "${UNINST_KEY}" "DisplayName" "${APP_NAME}"
  WriteRegStr HKLM "${UNINST_KEY}" "DisplayVersion" "${APP_VERSION}"
  WriteRegStr HKLM "${UNINST_KEY}" "Publisher" "${APP_PUBLISHER}"
  WriteRegStr HKLM "${UNINST_KEY}" "URLInfoAbout" "${APP_URL}"
  WriteRegStr HKLM "${UNINST_KEY}" "DisplayIcon" "$INSTDIR\${APP_EXE},0"
  WriteRegStr HKLM "${UNINST_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKLM "${UNINST_KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKLM "${UNINST_KEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
  WriteRegDWORD HKLM "${UNINST_KEY}" "NoModify" 1
  WriteRegDWORD HKLM "${UNINST_KEY}" "NoRepair" 1
  WriteRegDWORD HKLM "${UNINST_KEY}" "EstimatedSize" 33000

  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\App Paths\${APP_EXE}" "" "$INSTDIR\${APP_EXE}"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\App Paths\${APP_EXE}" "Path" "$INSTDIR"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\App Paths\Jellyfin DB Editor.exe" "" "$INSTDIR\${APP_EXE}"
  WriteRegStr HKLM "Software\Microsoft\Windows\CurrentVersion\App Paths\Jellyfin DB Editor.exe" "Path" "$INSTDIR"

  Call CheckWebView2
SectionEnd

Section /o "Desktop shortcut" SEC_DESKTOP
  SetShellVarContext all
  CreateShortCut "$DESKTOP\Jellyfin DB Editor.lnk" "$INSTDIR\${APP_EXE}" "" "$INSTDIR\${APP_EXE}" 0 SW_SHOWNORMAL "" "Browse and edit the Jellyfin database."
SectionEnd

!insertmacro MUI_FUNCTION_DESCRIPTION_BEGIN
  !insertmacro MUI_DESCRIPTION_TEXT ${SEC_APP} "$(SecAppDesc)"
  !insertmacro MUI_DESCRIPTION_TEXT ${SEC_DESKTOP} "$(SecDesktopDesc)"
!insertmacro MUI_FUNCTION_DESCRIPTION_END

Section "Uninstall"
  SetShellVarContext all

  Delete "$SMPROGRAMS\Jellyfin DB Editor\Jellyfin DB Editor.lnk"
  Delete "$SMPROGRAMS\Jellyfin DB Editor\Uninstall Jellyfin DB Editor.lnk"
  RMDir "$SMPROGRAMS\Jellyfin DB Editor"
  Delete "$DESKTOP\Jellyfin DB Editor.lnk"

  DeleteRegKey HKLM "Software\Microsoft\Windows\CurrentVersion\App Paths\${APP_EXE}"
  DeleteRegKey HKLM "Software\Microsoft\Windows\CurrentVersion\App Paths\Jellyfin DB Editor.exe"
  DeleteRegKey HKLM "${UNINST_KEY}"

  ; Installed application files. User data (backups/, history/, tmp/,
  ; jf_browser.settings.json) is intentionally left in place.
  RMDir /r "$INSTDIR\_internal"
  RMDir /r "$INSTDIR\licenses"
  Delete "$INSTDIR\${APP_EXE}"
  Delete "$INSTDIR\README.md"
  Delete "$INSTDIR\README-extensive.md"
  Delete "$INSTDIR\README-extensivePL.md"
  Delete "$INSTDIR\LICENSE"
  Delete "$INSTDIR\Versions.md"
  Delete "$INSTDIR\Wersje.md"
  Delete "$INSTDIR\BUILD-INFO.txt"
  Delete "$INSTDIR\RUN-ME.txt"
  Delete "$INSTDIR\SHA256SUMS.txt"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd
