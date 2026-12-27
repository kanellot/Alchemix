; Alchemix Windows NSIS Installer (ADR-003, zlib/libpng license)
; Invoke via:
;   makensis /DPAYLOAD_DIR=... /DOUTFILE=... /DICON_PATH=... /DVERSION=... scripts\packaging\windows\alchemix.nsi

!ifndef PAYLOAD_DIR
  !error "PAYLOAD_DIR must be defined"
!endif
!ifndef OUTFILE
  !define OUTFILE "Alchemix-x64-windows.exe"
!endif
!ifndef ICON_PATH
  !define ICON_PATH "..\..\..\src\alchemix\assets\alchemix.ico"
!endif
!ifndef VERSION
  !define VERSION "0.1.0"
!endif

!include "MUI2.nsh"

Name "Alchemix"
OutFile "${OUTFILE}"
InstallDir "$LOCALAPPDATA\Alchemix\app"
InstallDirRegKey HKCU "Software\Alchemix" "InstallDir"
RequestExecutionLevel user
SetCompressor /SOLID lzma
Unicode true

!define MUI_ICON "${ICON_PATH}"
!define MUI_UNICON "${ICON_PATH}"
!define MUI_ABORTWARNING

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\Alchemix.exe"
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "English"
!insertmacro MUI_LANGUAGE "Spanish"

Section "Alchemix" SecMain
  SectionIn RO
  SetOutPath "$INSTDIR"

  ; Install frozen bootstrapper + bundled uv + payload into $LOCALAPPDATA\Alchemix\app.
  ; User data under $LOCALAPPDATA\Alchemix\{models,config.json,.venv} and output_dir are preserved.
  File /r "${PAYLOAD_DIR}\*.*"

  WriteRegStr HKCU "Software\Alchemix" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Alchemix" "DisplayName" "Alchemix"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Alchemix" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Alchemix" "UninstallString" "$\"$INSTDIR\Uninstall.exe$\""
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Alchemix" "DisplayIcon" "$INSTDIR\Alchemix.exe"
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Alchemix" "NoModify" 1
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Alchemix" "NoRepair" 1

  CreateDirectory "$SMPROGRAMS\Alchemix"
  CreateShortcut "$SMPROGRAMS\Alchemix\Alchemix.lnk" "$INSTDIR\Alchemix.exe" "" "$INSTDIR\Alchemix.exe" 0
  CreateShortcut "$SMPROGRAMS\Alchemix\Uninstall Alchemix.lnk" "$INSTDIR\Uninstall.exe"

  WriteUninstaller "$INSTDIR\Uninstall.exe"
SectionEnd

Section "Desktop Shortcut" SecDesktop
  CreateShortcut "$DESKTOP\Alchemix.lnk" "$INSTDIR\Alchemix.exe" "" "$INSTDIR\Alchemix.exe" 0
SectionEnd

Section "Uninstall"
  ; Remove only application binaries and shortcuts; NEVER remove models/, config.json, .venv, or output_dir.
  Delete "$SMPROGRAMS\Alchemix\Alchemix.lnk"
  Delete "$SMPROGRAMS\Alchemix\Uninstall Alchemix.lnk"
  RMDir "$SMPROGRAMS\Alchemix"
  Delete "$DESKTOP\Alchemix.lnk"

  Delete "$INSTDIR\Alchemix.exe"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir /r "$INSTDIR\_internal"
  RMDir "$INSTDIR"

  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Alchemix"
  DeleteRegKey HKCU "Software\Alchemix"
SectionEnd
