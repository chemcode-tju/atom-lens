Unicode true
!include "MUI2.nsh"
!include "x64.nsh"
!include "WinVer.nsh"
!include "FileFunc.nsh"

Name "Atom Lens"
OutFile "${OUTPUT_FILE}"
InstallDir "$LOCALAPPDATA\Programs\Atom Lens"
!define APP_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\AtomLens"
InstallDirRegKey HKCU "${APP_KEY}" "InstallLocation"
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

!define MUI_ICON "${APP_ICON}"
!define MUI_UNICON "${APP_ICON}"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "$(WelcomeTitle)"
!define MUI_WELCOMEPAGE_TEXT "$(WelcomeText)"
!define MUI_FINISHPAGE_RUN "$INSTDIR\app\AtomLens.exe"

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"
!insertmacro MUI_LANGUAGE "SimpChinese"

LangString WelcomeTitle ${LANG_ENGLISH} "Welcome to Atom Lens Setup"
LangString WelcomeTitle ${LANG_SIMPCHINESE} "欢迎安装 Atom Lens"
LangString WelcomeText ${LANG_ENGLISH} "This wizard will install Atom Lens ${RELEASE_VERSION} on your computer.$\r$\n$\r$\nAtom Lens includes the built-in runtime for viewing local structures and trajectories. Click Next to choose an installation folder and shortcuts."
LangString WelcomeText ${LANG_SIMPCHINESE} "此向导将在你的电脑上安装 Atom Lens ${RELEASE_VERSION}。$\r$\n$\r$\nAtom Lens 已内置基础运行环境，可直接打开本地结构与轨迹文件。点击「下一步」选择安装目录与快捷方式。"
LangString AppSectionName ${LANG_ENGLISH} "Atom Lens (Required)"
LangString AppSectionName ${LANG_SIMPCHINESE} "Atom Lens 主程序（必选）"
LangString AppSectionDesc ${LANG_ENGLISH} "Install Atom Lens, the built-in Python runtime, Start Menu shortcut, and Open With file associations."
LangString AppSectionDesc ${LANG_SIMPCHINESE} "安装 Atom Lens 主程序、内置 Python 运行环境、开始菜单快捷方式与「打开方式」文件关联。"
LangString DesktopShortcutName ${LANG_ENGLISH} "Desktop Shortcut"
LangString DesktopShortcutName ${LANG_SIMPCHINESE} "创建桌面快捷方式"
LangString DesktopShortcutDesc ${LANG_ENGLISH} "Create an Atom Lens shortcut on your desktop."
LangString DesktopShortcutDesc ${LANG_SIMPCHINESE} "在桌面上创建 Atom Lens 快捷方式。"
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

!macro RegisterExtension EXT
  WriteRegStr HKCU "Software\Classes\Applications\AtomLens.exe\SupportedTypes" "${EXT}" ""
  WriteRegStr HKCU "Software\Classes\${EXT}\OpenWithList\AtomLens.exe" "" ""
!macroend

!macro UnregisterExtension EXT
  DeleteRegKey HKCU "Software\Classes\${EXT}\OpenWithList\AtomLens.exe"
!macroend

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

Section "$(AppSectionName)" SecApp
  SectionIn RO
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
  StrCpy $R0 0
retryRename:
  ClearErrors
  Rename "$INSTDIR\app" "$INSTDIR\app-previous"
  IfErrors 0 publish
  IntOp $R0 $R0 + 1
  IntCmp $R0 25 inUse
  Sleep 300
  Goto retryRename
publish:
  ClearErrors
  Rename "$0" "$INSTDIR\app"
  IfErrors restore
  SetOutPath "$INSTDIR\app"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  SetOutPath "$PROFILE"
  CreateShortcut "$SMPROGRAMS\Atom Lens.lnk" "$INSTDIR\app\AtomLens.exe" "" "$INSTDIR\app\resources\atom-lens\AtomLens.ico"
  WriteRegStr HKCU "${APP_KEY}" "DisplayName" "Atom Lens"
  WriteRegStr HKCU "${APP_KEY}" "DisplayVersion" "${RELEASE_VERSION}"
  WriteRegStr HKCU "${APP_KEY}" "DisplayIcon" "$INSTDIR\app\resources\atom-lens\AtomLens.ico"
  WriteRegStr HKCU "${APP_KEY}" "Publisher" "Atom Lens"
  WriteRegStr HKCU "${APP_KEY}" "URLInfoAbout" "https://github.com/chemcode-tju/atom-lens"
  WriteRegStr HKCU "${APP_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${APP_KEY}" "UninstallString" '$\"$INSTDIR\Uninstall.exe$\"'
  WriteRegDWORD HKCU "${APP_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${APP_KEY}" "NoRepair" 1
  ${GetSize} "$INSTDIR" "/S=0K" $1 $2 $3
  IntFmt $1 "0x%08X" $1
  WriteRegDWORD HKCU "${APP_KEY}" "EstimatedSize" $1
  WriteRegStr HKCU "Software\Classes\Applications\AtomLens.exe" "FriendlyAppName" "Atom Lens"
  WriteRegStr HKCU "Software\Classes\Applications\AtomLens.exe\DefaultIcon" "" "$INSTDIR\app\resources\atom-lens\AtomLens.ico"
  WriteRegStr HKCU "Software\Classes\Applications\AtomLens.exe\shell\open\command" "" '$\"$INSTDIR\app\AtomLens.exe$\" $\"%1$\"'
  !insertmacro RegisterExtension ".xyz"
  !insertmacro RegisterExtension ".extxyz"
  !insertmacro RegisterExtension ".traj"
  !insertmacro RegisterExtension ".vasp"
  !insertmacro RegisterExtension ".gro"
  !insertmacro RegisterExtension ".lammpstrj"
  !insertmacro RegisterExtension ".dump"
  !insertmacro RegisterExtension ".trr"
  !insertmacro RegisterExtension ".xtc"
  !insertmacro RegisterExtension ".cif"
  !insertmacro RegisterExtension ".mmcif"
  !insertmacro RegisterExtension ".pdb"
  !insertmacro RegisterExtension ".svtraj"
  !insertmacro RegisterExtension ".chg"
  !insertmacro RegisterExtension ".chgcar"
  !insertmacro RegisterExtension ".chgdiff"
  !insertmacro RegisterExtension ".parchg"
  !insertmacro RegisterExtension ".locpot"
  !insertmacro RegisterExtension ".elfcar"
  !insertmacro RegisterExtension ".gz"
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'
  RMDir /r "$INSTDIR\app-previous"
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

Section "$(DesktopShortcutName)" SecDesktop
  SetShellVarContext current
  IfSilent 0 createDesktop
  StrCmp $UpdateParent "" doneDesktop
  IfFileExists "$DESKTOP\Atom Lens.lnk" createDesktop doneDesktop
createDesktop:
  SetOutPath "$PROFILE"
  CreateShortcut "$DESKTOP\Atom Lens.lnk" "$INSTDIR\app\AtomLens.exe" "" "$INSTDIR\app\resources\atom-lens\AtomLens.ico"
doneDesktop:
SectionEnd

Section -Post
  Call ReopenAfterUpdate
SectionEnd

!insertmacro MUI_FUNCTION_DESCRIPTION_BEGIN
  !insertmacro MUI_DESCRIPTION_TEXT ${SecApp} "$(AppSectionDesc)"
  !insertmacro MUI_DESCRIPTION_TEXT ${SecDesktop} "$(DesktopShortcutDesc)"
!insertmacro MUI_FUNCTION_DESCRIPTION_END

Section "Uninstall"
  SetShellVarContext current
  StrCpy $R0 0
retryDeleteExe:
  ClearErrors
  Delete "$INSTDIR\app\AtomLens.exe"
  IfErrors 0 remove
  IntOp $R0 $R0 + 1
  IntCmp $R0 10 uninstallInUse
  Sleep 200
  Goto retryDeleteExe
uninstallInUse:
  MessageBox MB_ICONSTOP "$(AppInUse)"
  Abort
remove:
  Delete "$SMPROGRAMS\Atom Lens.lnk"
  Delete "$DESKTOP\Atom Lens.lnk"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir /r "$INSTDIR\app"
  RMDir /r "$INSTDIR\app-previous"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "${APP_KEY}"
  DeleteRegKey HKCU "Software\Classes\Applications\AtomLens.exe"
  !insertmacro UnregisterExtension ".xyz"
  !insertmacro UnregisterExtension ".extxyz"
  !insertmacro UnregisterExtension ".traj"
  !insertmacro UnregisterExtension ".vasp"
  !insertmacro UnregisterExtension ".gro"
  !insertmacro UnregisterExtension ".lammpstrj"
  !insertmacro UnregisterExtension ".dump"
  !insertmacro UnregisterExtension ".trr"
  !insertmacro UnregisterExtension ".xtc"
  !insertmacro UnregisterExtension ".cif"
  !insertmacro UnregisterExtension ".mmcif"
  !insertmacro UnregisterExtension ".pdb"
  !insertmacro UnregisterExtension ".svtraj"
  !insertmacro UnregisterExtension ".chg"
  !insertmacro UnregisterExtension ".chgcar"
  !insertmacro UnregisterExtension ".chgdiff"
  !insertmacro UnregisterExtension ".parchg"
  !insertmacro UnregisterExtension ".locpot"
  !insertmacro UnregisterExtension ".elfcar"
  !insertmacro UnregisterExtension ".gz"
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'
SectionEnd
