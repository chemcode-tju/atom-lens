; OpenSSH invokes this GUI helper for one prompt. No credentials in JS or on disk.
Unicode true
RequestExecutionLevel user
Name "Atom Lens"
Caption "Atom Lens · SSH"
OutFile "${OUTPUT_FILE}"
!include "FileFunc.nsh"
!include "LogicLib.nsh"
!include "nsDialogs.nsh"
!include "StrFunc.nsh"
${StrStr}

Var Prompt
Var Answer
Var Edit
Var Kind
Var Pipe
Page custom PromptPage SubmitAnswer
Page instfiles
AutoCloseWindow true
ShowInstDetails nevershow
InstallButtonText "Continue"
BrandingText "Atom Lens"

Function .onInit
  SetErrorLevel 1
  System::Call 'kernel32::GetStdHandle(i -11) p.r0'
  StrCpy $Pipe $0
  ${If} $Pipe == 0
  ${OrIf} $Pipe == -1
    Quit
  ${EndIf}
  System::Call 'kernel32::GetFileType(p r0) i.r1'
  ${If} $1 != 3
    Quit
  ${EndIf}
  ${GetParameters} $Prompt
  StrCpy $0 $Prompt 1
  ${If} $0 == '"'
    StrCpy $Prompt $Prompt -1 1
  ${EndIf}
  ReadEnvStr $Kind SSH_ASKPASS_PROMPT
  ${StrStr} $1 $Prompt "(yes/no"
  ${If} $Kind == "confirm"
  ${OrIf} $1 != ""
    MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2|MB_SETFOREGROUND "$Prompt" IDYES trust
    Quit
    trust:
    StrCpy $Answer "yes"
    Call WriteAnswer
    Quit
  ${EndIf}
  ${If} $Kind == "none"
    MessageBox MB_OK|MB_SETFOREGROUND "$Prompt"
    SetErrorLevel 0
    Quit
  ${EndIf}
FunctionEnd

Function PromptPage
  nsDialogs::Create 1018
  Pop $0
  ${If} $0 == error
    Quit
  ${EndIf}
  ${NSD_CreateLabel} 0 0 100% 70u "$Prompt"
  Pop $0
  ${NSD_CreatePassword} 0 74u 100% 15u ""
  Pop $Edit
  ${NSD_SetFocus} $Edit
  nsDialogs::Show
FunctionEnd

Function SubmitAnswer
  ${NSD_GetText} $Edit $Answer
  ${NSD_SetText} $Edit ""
  Call WriteAnswer
  Quit
FunctionEnd

Function WriteAnswer
  StrCpy $0 "$Answer$\n"
  StrCpy $Answer ""
  StrCpy $1 $Pipe
  System::Alloc 4096
  Pop $2
  System::Call 'kernel32::WideCharToMultiByte(i 65001, i 0, w r0, i -1, p r2, i 4096, p 0, p 0) i.r3'
  StrCpy $0 ""
  ${If} $3 > 1
    IntOp $3 $3 - 1
    System::Call 'kernel32::WriteFile(p r1, p r2, i r3, *i .r4, p 0) i.r5'
    ${If} $5 != 0
    ${AndIf} $4 == $3
      SetErrorLevel 0
    ${EndIf}
  ${EndIf}
  System::Free $2
FunctionEnd

Section
SectionEnd
