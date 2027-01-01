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
!include "FileFunc.nsh"
!include "LogicLib.nsh"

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

LangString MSG_STILL_RUNNING ${LANG_ENGLISH} "Alchemix is currently running. Please close Alchemix and run the uninstaller again."
LangString MSG_STILL_RUNNING ${LANG_SPANISH} "Alchemix se está ejecutando actualmente. Ciérralo y vuelve a ejecutar el desinstalador."
LangString MSG_OUTPUT_PRESERVED ${LANG_ENGLISH} "Your exported audio folder was preserved:"
LangString MSG_OUTPUT_PRESERVED ${LANG_SPANISH} "Tu carpeta de audios exportados se ha conservado:"

Var un_LocalDataDir
Var un_ConfigDataDir
Var un_ConfigFile
Var un_OutputDir
Var un_OutputDirSafe
Var un_OutputInLocal
Var un_OutputInConfig
Var un_PreservedOutput

Section "Alchemix" SecMain
  SectionIn RO
  SetOutPath "$INSTDIR"

  ; Install frozen bootstrapper + bundled uv + payload into $LOCALAPPDATA\Alchemix\app.
  ; User data under $LOCALAPPDATA\Alchemix\{models,.venv,uv,logs}, $APPDATA\Alchemix\config.json,
  ; and output_dir are preserved on install/upgrade.
  File /r "${PAYLOAD_DIR}\*.*"

  WriteRegStr HKCU "Software\Alchemix" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Alchemix" "DisplayName" "Alchemix"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Alchemix" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Alchemix" "Publisher" "Alchemix Contributors"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Alchemix" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Alchemix" "UninstallString" "$\"$INSTDIR\Uninstall.exe$\""
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Alchemix" "DisplayIcon" "$INSTDIR\Alchemix.exe"
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Alchemix" "NoModify" 1
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Alchemix" "NoRepair" 1

  CreateDirectory "$SMPROGRAMS\Alchemix"
  CreateShortcut "$SMPROGRAMS\Alchemix\Alchemix.lnk" "$INSTDIR\Alchemix.exe" "" "$INSTDIR\Alchemix.exe" 0
  CreateShortcut "$SMPROGRAMS\Alchemix\Uninstall Alchemix.lnk" "$INSTDIR\Uninstall.exe"

  WriteUninstaller "$INSTDIR\Uninstall.exe"

  ; Compute installed size in KiB after writing Uninstall.exe for Apps & Features.
  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  IntFmt $0 "0x%08X" $0
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Alchemix" "EstimatedSize" "$0"
SectionEnd

Section "Desktop Shortcut" SecDesktop
  CreateShortcut "$DESKTOP\Alchemix.lnk" "$INSTDIR\Alchemix.exe" "" "$INSTDIR\Alchemix.exe" 0
SectionEnd

; Normalize a Windows path on the stack:
;   - Converts "/" to "\".
;   - Collapses duplicate interior backslashes while preserving leading UNC "\\".
;   - Strips trailing backslashes.
Function un.NormalizePath
  Exch $0 ; input path
  Push $1
  Push $2
  Push $3
  Push $4
  Push $5

  StrLen $1 $0
  StrCpy $2 0
  StrCpy $4 ""
  ${DoWhile} $2 < $1
    StrCpy $3 $0 1 $2
    ${If} $3 == "/"
      StrCpy $3 "\"
    ${EndIf}
    ${If} $3 == "\"
    ${AndIf} $4 != ""
    ${AndIf} $4 != "\"
      StrCpy $5 $4 "" -1
      ${If} $5 == "\"
        IntOp $2 $2 + 1
        ${Continue}
      ${EndIf}
    ${EndIf}
    StrCpy $4 "$4$3"
    IntOp $2 $2 + 1
  ${Loop}

  ${Do}
    StrLen $1 $4
    ${If} $1 = 0
      ${ExitDo}
    ${EndIf}
    StrCpy $5 $4 "" -1
    ${If} $5 != "\"
      ${ExitDo}
    ${EndIf}
    StrCpy $4 $4 -1
  ${Loop}

  Pop $5
  StrCpy $0 $4
  Pop $4
  Pop $3
  Pop $2
  Pop $1
  Exch $0
FunctionEnd

; Return "1" if a normalized path contains "." or ".." path segments, else "0".
Function un.HasDotSegment
  Exch $0 ; normalized path
  Push $1
  Push $2
  Push $3
  Push $4

  StrCpy $4 "0"
  StrCpy $3 $0 "" -2
  ${If} $3 == "\."
    StrCpy $4 "1"
  ${Else}
    StrCpy $3 $0 "" -3
    ${If} $3 == "\.."
      StrCpy $4 "1"
    ${Else}
      StrLen $1 $0
      StrCpy $2 0
      ${DoWhile} $2 < $1
        StrCpy $3 $0 3 $2
        ${If} $3 == "\.\"
          StrCpy $4 "1"
          ${ExitDo}
        ${EndIf}
        StrCpy $3 $0 4 $2
        ${If} $3 == "\..\"
          StrCpy $4 "1"
          ${ExitDo}
        ${EndIf}
        IntOp $2 $2 + 1
      ${Loop}
    ${EndIf}
  ${EndIf}

  StrCpy $0 $4
  Pop $4
  Pop $3
  Pop $2
  Pop $1
  Exch $0
FunctionEnd

; Case-insensitive containment check (Windows paths).
; Stack inputs (top -> bottom): candidate, base.
; Stack output: "1" if candidate == base or candidate is inside base, else "0".
Function un.IsSameOrSubPath
  Exch $0 ; candidate
  Exch
  Exch $1 ; base
  Push $2
  Push $3
  Push $4
  Push $5

  Push $0
  Call un.NormalizePath
  Pop $0

  Push $1
  Call un.NormalizePath
  Pop $1

  StrCpy $2 "0"
  ${If} $0 != ""
  ${AndIf} $1 != ""
    ${If} $0 == $1
      StrCpy $2 "1"
    ${Else}
      StrCpy $3 "$1\"
      StrLen $4 $3
      StrCpy $5 $0 $4
      ${If} $5 == $3
        StrCpy $2 "1"
      ${EndIf}
    ${EndIf}
  ${EndIf}

  Pop $5
  Pop $4
  Pop $3
  Exch $2
  Exch 2
  Pop $0
  Pop $1
FunctionEnd

; Pure-NSIS JSON reader for top-level "output_dir" in %APPDATA%\Alchemix\config.json.
; Sets:
;   $un_OutputDir     = parsed path (or "$PROFILE\Music\Alchemix" fallback)
;   $un_OutputDirSafe = "1" when verified safe ASCII absolute path without dot segments
;                       (or valid JSON with absent/null "output_dir"),
;                       "0" when missing/unparseable/non-ASCII/relative (triggers conservative cleanup).
Function un.ReadOutputDir
  Push $0
  Push $1
  Push $2
  Push $R0
  Push $R1
  Push $R2
  Push $R3
  Push $R4
  Push $R5
  Push $R6
  Push $R7
  Push $R8
  Push $R9

  StrCpy $un_OutputDir "$PROFILE\Music\Alchemix"
  StrCpy $un_OutputDirSafe "0"

  ${IfNot} ${FileExists} "$un_ConfigFile"
    Goto read_output_done
  ${EndIf}

  ClearErrors
  FileOpen $R0 "$un_ConfigFile" r
  ${If} ${Errors}
    Goto read_output_done
  ${EndIf}

  StrCpy $R2 0   ; object brace depth { }
  StrCpy $R3 0   ; state: 0=scan, 1=string, 2=wait ':', 3=wait value, 4=output_dir value
  StrCpy $R4 "0" ; expecting top-level key
  StrCpy $R5 "0" ; in escape sequence
  StrCpy $R6 ""  ; key/value buffer
  StrCpy $R8 0   ; array bracket depth [ ]
  StrCpy $R9 0   ; byte counter (cap 65536)
  StrCpy $0 "0"  ; saw root '{'
  StrCpy $1 "0"  ; reading top-level key string

  ${Do}
    IntOp $R9 $R9 + 1
    ${If} $R9 > 65536
      Goto read_output_close
    ${EndIf}

    ClearErrors
    FileReadByte $R0 $R1
    ${If} ${Errors}
      ; EOF: treat absent "output_dir" as safe default only if root JSON object closed cleanly.
      ${If} $0 == "1"
      ${AndIf} $R2 = 0
      ${AndIf} $R8 = 0
      ${AndIf} $R3 = 0
        StrCpy $un_OutputDirSafe "1"
      ${EndIf}
      Goto read_output_close
    ${EndIf}

    ${If} $R3 = 0
      ${If} $R1 = 123 ; '{'
        IntOp $R2 $R2 + 1
        ${If} $R2 = 1
          StrCpy $0 "1"
          StrCpy $R4 "1"
        ${Else}
          StrCpy $R4 "0"
        ${EndIf}
      ${ElseIf} $R1 = 125 ; '}'
        ${If} $R2 = 0
          Goto read_output_close
        ${EndIf}
        IntOp $R2 $R2 - 1
        StrCpy $R4 "0"
      ${ElseIf} $R1 = 91 ; '['
        IntOp $R8 $R8 + 1
        StrCpy $R4 "0"
      ${ElseIf} $R1 = 93 ; ']'
        ${If} $R8 = 0
          Goto read_output_close
        ${EndIf}
        IntOp $R8 $R8 - 1
      ${ElseIf} $R1 = 44 ; ','
        ${If} $R2 = 1
        ${AndIf} $R8 = 0
          StrCpy $R4 "1"
        ${EndIf}
      ${ElseIf} $R1 = 58 ; ':'
        StrCpy $R4 "0"
      ${ElseIf} $R1 = 34 ; '"'
        ${If} $R2 = 1
        ${AndIf} $R8 = 0
        ${AndIf} $R4 == "1"
          StrCpy $1 "1"
          StrCpy $R6 ""
        ${Else}
          StrCpy $1 "0"
        ${EndIf}
        StrCpy $R3 1
        StrCpy $R5 "0"
      ${EndIf}

    ${ElseIf} $R3 = 1
      ; Inside a non-target JSON string (or a candidate top-level key).
      ${If} $R5 == "1"
        StrCpy $R5 "0"
        ${If} $1 == "1"
          StrCpy $R6 "__escaped__"
        ${EndIf}
      ${ElseIf} $R1 = 92 ; '\'
        StrCpy $R5 "1"
      ${ElseIf} $R1 = 34 ; '"'
        ${If} $1 == "1"
        ${AndIf} $R6 == "output_dir"
          StrCpy $R3 2
          StrCpy $R4 "0"
          StrCpy $1 "0"
        ${Else}
          StrCpy $R3 0
          StrCpy $R4 "0"
          StrCpy $1 "0"
        ${EndIf}
      ${ElseIf} $1 == "1"
        ${If} $R1 >= 32
        ${AndIf} $R1 < 127
          StrLen $2 $R6
          ${If} $2 < 32
            IntFmt $R7 "%c" $R1
            StrCpy $R6 "$R6$R7"
          ${Else}
            StrCpy $R6 "__too_long__"
          ${EndIf}
        ${Else}
          StrCpy $R6 "__non_ascii__"
        ${EndIf}
      ${EndIf}

    ${ElseIf} $R3 = 2
      ; Waiting for ':' after "output_dir".
      ${If} $R1 = 58 ; ':'
        StrCpy $R3 3
      ${ElseIf} $R1 <> 32
      ${AndIf} $R1 <> 9
      ${AndIf} $R1 <> 10
      ${AndIf} $R1 <> 13
        Goto read_output_close
      ${EndIf}

    ${ElseIf} $R3 = 3
      ; Skipping whitespace before value of "output_dir".
      ${If} $R1 = 34 ; '"'
        StrCpy $R3 4
        StrCpy $R5 "0"
        StrCpy $R6 ""
      ${ElseIf} $R1 = 110 ; 'n' -> check literal "null"
        ClearErrors
        FileReadByte $R0 $R1
        ${If} ${Errors}
        ${OrIf} $R1 <> 117 ; 'u'
          Goto read_output_close
        ${EndIf}
        ClearErrors
        FileReadByte $R0 $R1
        ${If} ${Errors}
        ${OrIf} $R1 <> 108 ; 'l'
          Goto read_output_close
        ${EndIf}
        ClearErrors
        FileReadByte $R0 $R1
        ${If} ${Errors}
        ${OrIf} $R1 <> 108 ; 'l'
          Goto read_output_close
        ${EndIf}
        StrCpy $un_OutputDir "$PROFILE\Music\Alchemix"
        StrCpy $un_OutputDirSafe "1"
        Goto read_output_close
      ${ElseIf} $R1 <> 32
      ${AndIf} $R1 <> 9
      ${AndIf} $R1 <> 10
      ${AndIf} $R1 <> 13
        Goto read_output_close
      ${EndIf}

    ${ElseIf} $R3 = 4
      ; Reading ASCII string value of "output_dir".
      ; Only "\\" and "\/" escapes are decoded; other escapes or non-ASCII trigger conservative mode.
      ${If} $R5 == "1"
        StrCpy $R5 "0"
        ${If} $R1 = 92 ; '\\'
          StrLen $2 $R6
          ${If} $2 >= 512
            Goto read_output_close
          ${EndIf}
          StrCpy $R6 "$R6\"
        ${ElseIf} $R1 = 47 ; '\/'
          StrLen $2 $R6
          ${If} $2 >= 512
            Goto read_output_close
          ${EndIf}
          StrCpy $R6 "$R6/"
        ${Else}
          Goto read_output_close
        ${EndIf}
      ${ElseIf} $R1 = 92 ; '\'
        StrCpy $R5 "1"
      ${ElseIf} $R1 = 34 ; '"' -> end of string
        ; Convert '/' to '\' before checking drive-letter or UNC root prefix.
        StrLen $2 $R6
        ${If} $2 < 3
        ${OrIf} $2 > 512
          Goto read_output_close
        ${EndIf}

        StrCpy $R7 ""
        StrCpy $1 0
        ${DoWhile} $1 < $2
          StrCpy $R4 $R6 1 $1
          ${If} $R4 == "/"
            StrCpy $R4 "\"
          ${EndIf}
          StrCpy $R7 "$R7$R4"
          IntOp $1 $1 + 1
        ${Loop}

        ; Validate absolute path ("X:\..." or "\\server\...").
        StrCpy $1 "0"
        StrCpy $R4 $R7 2 1
        ${If} $R4 == ":\"
          StrCpy $R4 $R7 1
          ${If} $R4 != "\"
          ${AndIf} $R4 != ":"
            StrCpy $1 "1"
          ${EndIf}
        ${Else}
          StrCpy $R4 $R7 2 0
          ${If} $R4 == "\\"
          ${AndIf} $2 >= 4
            StrCpy $1 "1"
          ${EndIf}
        ${EndIf}

        ${If} $1 == "1"
          Push $R7
          Call un.NormalizePath
          Pop $R7
          ${If} $R7 != ""
            Push $R7
            Call un.HasDotSegment
            Pop $2
            ${If} $2 == "0"
              StrCpy $un_OutputDir $R7
              StrCpy $un_OutputDirSafe "1"
            ${EndIf}
          ${EndIf}
        ${EndIf}
        Goto read_output_close
      ${ElseIf} $R1 >= 32
      ${AndIf} $R1 < 127
        StrLen $2 $R6
        ${If} $2 >= 512
          Goto read_output_close
        ${EndIf}
        IntFmt $R7 "%c" $R1
        StrCpy $R6 "$R6$R7"
      ${Else}
        ; Control character or UTF-8 non-ASCII byte: fall back to conservative cleanup.
        Goto read_output_close
      ${EndIf}
    ${EndIf}
  ${Loop}

read_output_close:
  FileClose $R0

read_output_done:
  Pop $R9
  Pop $R8
  Pop $R7
  Pop $R6
  Pop $R5
  Pop $R4
  Pop $R3
  Pop $R2
  Pop $R1
  Pop $R0
  Pop $2
  Pop $1
  Pop $0
FunctionEnd

; Remove a managed subdirectory recursively unless verified output_dir resides inside or equals it.
Function un.RemoveManagedDir
  Exch $0 ; target directory path
  Push $1

  ${If} $un_OutputDirSafe == "1"
    Push $0
    Push $un_OutputDir
    Call un.IsSameOrSubPath
    Pop $1
    ${If} $1 == "1"
      DetailPrint "Preserving user output_dir inside $0: $un_OutputDir"
      StrCpy $un_PreservedOutput "1"
      Pop $1
      Pop $0
      Return
    ${EndIf}
  ${EndIf}

  RMDir /r "$0"
  Pop $1
  Pop $0
FunctionEnd

; Remove Alchemix application binaries/payload from an app dir while protecting output_dir.
Function un.RemoveAppDir
  Exch $0 ; app directory path
  Push $1
  Push $2

  Delete "$0\Alchemix.exe"
  Delete "$0\Uninstall.exe"
  Push "$0\_internal"
  Call un.RemoveManagedDir

  StrCpy $1 "1"
  ${If} $un_OutputDirSafe == "1"
    Push $0
    Push $un_OutputDir
    Call un.IsSameOrSubPath
    Pop $1
  ${EndIf}

  ; Recurse only on verified default $LOCALAPPDATA\Alchemix\app when output_dir is outside it.
  ${If} $un_OutputDirSafe == "1"
  ${AndIf} $1 == "0"
    Push $0
    Push "$un_LocalDataDir\app"
    Call un.IsSameOrSubPath
    Pop $2
    ${If} $2 == "1"
      Push "$un_LocalDataDir\app"
      Push $0
      Call un.IsSameOrSubPath
      Pop $2
      ${If} $2 == "1"
        RMDir /r "$0"
        Pop $2
        Pop $1
        Pop $0
        Return
      ${EndIf}
    ${EndIf}
  ${EndIf}

  ${If} $un_OutputDirSafe == "1"
  ${AndIf} $1 == "1"
    DetailPrint "Preserving user output_dir inside $0: $un_OutputDir"
    StrCpy $un_PreservedOutput "1"
  ${EndIf}

  Push "$0\src"
  Call un.RemoveManagedDir
  Push "$0\frontend"
  Call un.RemoveManagedDir
  Push "$0\launcher"
  Call un.RemoveManagedDir
  Push "$0\manifests"
  Call un.RemoveManagedDir
  Push "$0\scripts"
  Call un.RemoveManagedDir
  Delete "$0\pyproject.toml"
  Delete "$0\uv.lock"
  Delete "$0\README.md"
  Delete "$0\LICENSE"
  Delete "$0\THIRD_PARTY_LICENSES.md"
  Delete "$0\uv.exe"
  RMDir "$0"

  Pop $2
  Pop $1
  Pop $0
FunctionEnd

Section "Uninstall"
  ; Leave $INSTDIR before deleting so Windows does not lock the directory.
  SetOutPath "$TEMP"

  ; Abort cleanly if Alchemix.exe is still running (pure NSIS write-lock check, no external plugins).
  ${If} ${FileExists} "$INSTDIR\Alchemix.exe"
    ClearErrors
    FileOpen $0 "$INSTDIR\Alchemix.exe" a
    ${If} ${Errors}
      MessageBox MB_ICONEXCLAMATION|MB_OK "$(MSG_STILL_RUNNING)"
      Abort
    ${EndIf}
    FileClose $0
  ${EndIf}

  StrCpy $un_LocalDataDir "$LOCALAPPDATA\Alchemix"
  StrCpy $un_ConfigDataDir "$APPDATA\Alchemix"
  StrCpy $un_ConfigFile "$un_ConfigDataDir\config.json"

  ; Read output_dir from %APPDATA%\Alchemix\config.json (fallback %USERPROFILE%\Music\Alchemix).
  Call un.ReadOutputDir

  StrCpy $un_PreservedOutput "0"
  StrCpy $un_OutputInLocal "0"
  StrCpy $un_OutputInConfig "0"
  ${If} $un_OutputDirSafe == "1"
    Push $un_LocalDataDir
    Push $un_OutputDir
    Call un.IsSameOrSubPath
    Pop $un_OutputInLocal

    Push $un_ConfigDataDir
    Push $un_OutputDir
    Call un.IsSameOrSubPath
    Pop $un_OutputInConfig
  ${EndIf}

  ; Remove shortcuts and registry entries.
  Delete "$SMPROGRAMS\Alchemix\Alchemix.lnk"
  Delete "$SMPROGRAMS\Alchemix\Uninstall Alchemix.lnk"
  RMDir "$SMPROGRAMS\Alchemix"
  Delete "$DESKTOP\Alchemix.lnk"

  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Alchemix"
  DeleteRegKey HKCU "Software\Alchemix"

  ; Remove installed application binaries inside $INSTDIR (protecting output_dir).
  Push $INSTDIR
  Call un.RemoveAppDir

  ; Remove %LOCALAPPDATA%\Alchemix (.venv, models, logs, uv, app, and leftovers),
  ; protecting output_dir at all times.
  ${If} $un_OutputDirSafe == "1"
  ${AndIf} $un_OutputInLocal == "0"
    RMDir /r "$un_LocalDataDir"
    RMDir "$un_LocalDataDir"
  ${Else}
    ${If} $un_OutputInLocal == "1"
      DetailPrint "Preserving user output_dir: $un_OutputDir"
      StrCpy $un_PreservedOutput "1"
    ${Else}
      DetailPrint "Conservative cleanup: output_dir could not be verified from config.json."
    ${EndIf}

    Push "$un_LocalDataDir\.venv"
    Call un.RemoveManagedDir
    Push "$un_LocalDataDir\models"
    Call un.RemoveManagedDir
    Push "$un_LocalDataDir\logs"
    Call un.RemoveManagedDir
    Push "$un_LocalDataDir\uv"
    Call un.RemoveManagedDir
    Push "$un_LocalDataDir\app"
    Call un.RemoveAppDir
    RMDir "$un_LocalDataDir"
  ${EndIf}

  ; Remove %APPDATA%\Alchemix (config.json), protecting output_dir at all times.
  ${If} $un_OutputDirSafe == "1"
  ${AndIf} $un_OutputInConfig == "0"
    Delete "$un_ConfigFile"
    RMDir /r "$un_ConfigDataDir"
    RMDir "$un_ConfigDataDir"
  ${Else}
    ${If} $un_OutputInConfig == "1"
      DetailPrint "Preserving user output_dir: $un_OutputDir"
      StrCpy $un_PreservedOutput "1"
    ${EndIf}
    Delete "$un_ConfigFile"
    RMDir "$un_ConfigDataDir"
  ${EndIf}

  ${If} $un_PreservedOutput == "1"
    MessageBox MB_ICONINFORMATION|MB_OK "$(MSG_OUTPUT_PRESERVED)$\r$\n$un_OutputDir"
  ${EndIf}
SectionEnd
