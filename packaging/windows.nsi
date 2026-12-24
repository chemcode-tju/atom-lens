Unicode true
!include "MUI2.nsh"
!include "x64.nsh"
!include "WinVer.nsh"
!include "FileFunc.nsh"

Name "Atom Lens"
OutFile "${OUTPUT_FILE}"
InstallDir "$LOCALAPPDATA\Programs\Atom Lens"
RequestExecutionLevel user
SetCompressor /SOLID lzma
!ifndef TARGET_ARCH
!define TARGET_ARCH "x64"
!endif

VIProductVersion "${RELEASE_VERSION}.0"
VIAddVersionKey "ProductVersion" "${RELEASE_VERSION}"
VIAddVersionKey "ProductName" "Atom Lens"
!if "${TARGET_ARCH}" == "arm64"
VIAddVersionKey "FileDescription" "Atom Lens Windows ARM64 Setup"
!else
VIAddVersionKey "FileDescription" "Atom Lens Windows Setup"
!endif
VIAddVersionKey "FileVersion" "${RELEASE_VERSION}"
VIAddVersionKey "LegalCopyright" "Atom Lens contributors (MIT)"

!define APP_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\AtomLens"
!define MUI_ICON "${APP_ICON}"
!define MUI_UNICON "${APP_ICON}"
!define MUI_FINISHPAGE_RUN "$INSTDIR\app\AtomLens.exe"

!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"
!insertmacro MUI_LANGUAGE "SimpChinese"

LangString WrongSystem ${LANG_ENGLISH} "Atom Lens requires Windows 10 or 11 (64-bit)."
LangString WrongSystem ${LANG_SIMPCHINESE} "Atom Lens 需要 64 位 Windows 10 或 Windows 11。"
LangString WrongSystemArm64 ${LANG_ENGLISH} "Atom Lens (ARM64) requires ARM64 Windows 10 or 11. On standard Intel/AMD PCs, use the Windows-x64 installer."
LangString WrongSystemArm64 ${LANG_SIMPCHINESE} "Atom Lens（ARM64 版）需要 ARM64 架构的 Windows 10 或 Windows 11。普通 Intel/AMD 电脑请改用 Windows-x64 安装包。"
LangString AppInUse ${LANG_ENGLISH} "Close Atom Lens and try again."
LangString AppInUse ${LANG_SIMPCHINESE} "请关闭 Atom Lens 后重试。"
LangString ExistingFolder ${LANG_ENGLISH} "The Atom Lens directory is already in use by another application."
LangString ExistingFolder ${LANG_SIMPCHINESE} "Atom Lens 安装目录已被其他应用占用。"
LangString CopyFailed ${LANG_ENGLISH} "Atom Lens could not be installed. Check the available space and try again."
LangString CopyFailed ${LANG_SIMPCHINESE} "Atom Lens 安装失败。请检查磁盘空间后重试。"

Var UpdateParent

Function .onInit
!if "${TARGET_ARCH}" == "arm64"
  ${IfNot} ${IsNativeARM64}
  ${OrIfNot} ${AtLeastWin10}
    MessageBox MB_ICONSTOP "$(WrongSystemArm64)"
    Abort
  ${EndIf}
!else
  ${IfNot} ${RunningX64}
  ${OrIfNot} ${AtLeastWin10}
    MessageBox MB_ICONSTOP "$(WrongSystem)"
    Abort
  ${EndIf}
!endif
  System::Call 'kernel32::CreateMutexW(p 0, i 0, w "Local\AtomLensSetup") p.r2 ?e'
  Pop $3
  ${If} $2 == 0
  ${OrIf} $3 == 183
    MessageBox MB_ICONSTOP "$(AppInUse)"
    SetErrorLevel 2
    Abort
  ${EndIf}
  ${GetParameters} $0
  ${GetOptions} $0 "/UPDATE=" $UpdateParent
  StrCmp $UpdateParent "" ready
  IntFmt $1 "%u" $UpdateParent
  StrCmp $1 $UpdateParent 0 blocked
  IntCmp $1 1 blocked blocked
  System::Call 'kernel32::OpenProcess(i 0x00100000, i 0, i r1) p.r2 ?e'
  Pop $3
  StrCmp $2 0 processGone
  System::Call 'kernel32::WaitForSingleObject(p r2, i 45000) i.r3'
  System::Call 'kernel32::CloseHandle(p r2)'
  StrCmp $3 0 ready blocked
processGone:
  StrCmp $3 87 ready
blocked:
  MessageBox MB_ICONSTOP "$(AppInUse)"
  SetErrorLevel 2
  Abort
ready:
  StrCpy $0 ""
FunctionEnd

Function ReopenAfterUpdate
  StrCmp $UpdateParent "" done
  IfFileExists "$INSTDIR\app\AtomLens.exe" 0 done
  Exec '"$INSTDIR\app\AtomLens.exe" --atom-lens-cleanup "$EXEPATH"'
done:
FunctionEnd

Section "Atom Lens"
  SetShellVarContext current
  IfFileExists "$INSTDIR\Uninstall.exe" recover
  IfFileExists "$INSTDIR\app\*.*" 0 extract
  MessageBox MB_ICONSTOP "$(ExistingFolder)"
  SetErrorLevel 2
  Abort
recover:
  IfFileExists "$INSTDIR\app-previous\*.*" 0 extract
  IfFileExists "$INSTDIR\app\*.*" discardBackup
  ClearErrors
  Rename "$INSTDIR\app-previous" "$INSTDIR\app"
  IfErrors installError extract
discardBackup:
  RMDir /r "$INSTDIR\app-previous"
extract:
  SetOutPath "$INSTDIR"
  ClearErrors
  GetTempFileName $0 "$INSTDIR"
  IfErrors installError
  Delete "$0"
  ClearErrors
  SetOutPath "$0"
  IfErrors installError
  File /r "${APP_FILES}"
  IfErrors installError
  SetOutPath "$INSTDIR"
  IfFileExists "$INSTDIR\app\*.*" 0 publish
  ClearErrors
  Rename "$INSTDIR\app" "$INSTDIR\app-previous"
  IfErrors inUse
publish:
  ClearErrors
  Rename "$0" "$INSTDIR\app"
  IfErrors restore
  SetOutPath "$INSTDIR\app"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateShortcut "$SMPROGRAMS\Atom Lens.lnk" "$INSTDIR\app\AtomLens.exe" "" "$INSTDIR\app\resources\atom-lens\AtomLens.ico"
  WriteRegStr HKCU "${APP_KEY}" "DisplayName" "Atom Lens"
  WriteRegStr HKCU "${APP_KEY}" "DisplayVersion" "${RELEASE_VERSION}"
  WriteRegStr HKCU "${APP_KEY}" "DisplayIcon" "$INSTDIR\app\resources\atom-lens\AtomLens.ico"
  WriteRegStr HKCU "${APP_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${APP_KEY}" "UninstallString" '$\"$INSTDIR\Uninstall.exe$\"'
  WriteRegDWORD HKCU "${APP_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${APP_KEY}" "NoRepair" 1
  RMDir /r "$INSTDIR\app-previous"
  Call ReopenAfterUpdate
  Goto done
restore:
  IfFileExists "$INSTDIR\app-previous\*.*" 0 installError
  Rename "$INSTDIR\app-previous" "$INSTDIR\app"
installError:
  SetOutPath "$INSTDIR"
  StrCmp $0 "" +2
  RMDir /r "$0"
  MessageBox MB_ICONSTOP "$(CopyFailed)"
  Call ReopenAfterUpdate
  SetErrorLevel 2
  Abort
inUse:
  RMDir /r "$0"
  MessageBox MB_ICONSTOP "$(AppInUse)"
  Call ReopenAfterUpdate
  SetErrorLevel 2
  Abort
done:
SectionEnd

Section "Uninstall"
  SetShellVarContext current
  ClearErrors
  Delete "$INSTDIR\app\AtomLens.exe"
  IfErrors 0 remove
  MessageBox MB_ICONSTOP "$(AppInUse)"
  Abort
remove:
  Delete "$SMPROGRAMS\Atom Lens.lnk"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir /r "$INSTDIR\app"
  RMDir /r "$INSTDIR\app-previous"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "${APP_KEY}"
SectionEnd
