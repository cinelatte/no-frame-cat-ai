; "바로가기 다시 만들기.exe" — 바탕화면 바로가기를 지웠을 때 다시 만든다.
Target amd64-unicode
ManifestDPIAware true
RequestExecutionLevel user
SetCompressor /SOLID lzma
SilentInstall silent
!ifndef STAGE
  !define STAGE "stage"
!endif
Name "NO FRAME CAT 바로가기 다시 만들기"
OutFile "${STAGE}\바로가기 다시 만들기.exe"
Icon "${STAGE}\assets\icon\NoFrameCat.ico"
!ifndef VERSION
  !define VERSION "0.0.0"
!endif
VIProductVersion "${VERSION}.0"
VIAddVersionKey /LANG=1042 "ProductName" "NO FRAME CAT"
VIAddVersionKey /LANG=1042 "FileDescription" "NO FRAME CAT 바로가기 다시 만들기"
VIAddVersionKey /LANG=1042 "CompanyName" "Cinelatte studio"
VIAddVersionKey /LANG=1042 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=1042 "LegalCopyright" "Cinelatte studio / NOCAT production"
!include "LogicLib.nsh"

Section
  ${IfNot} ${FileExists} "$EXEDIR\runtime\python\pythonw.exe"
    MessageBox MB_OK|MB_ICONEXCLAMATION "NO FRAME CAT 프로그램 파일을 찾지 못했어요. 설치 파일로 다시 설치해 주세요."
    Quit
  ${EndIf}
  SetOutPath "$EXEDIR"
  CreateShortcut "$DESKTOP\NO FRAME CAT.lnk" "$EXEDIR\runtime\python\pythonw.exe" "-m nfcapp.app" "$EXEDIR\assets\icon\NoFrameCat.ico" 0 SW_SHOWNORMAL "" "영상을 자연스럽게 이어 붙여요"
  MessageBox MB_OK|MB_ICONINFORMATION "바탕화면에 NO FRAME CAT 바로가기를 다시 만들었어요."
SectionEnd
