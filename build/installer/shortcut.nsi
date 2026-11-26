; "바로가기 다시 만들기.exe" — 바탕화면 바로가기를 지웠을 때 다시 만든다.
Target amd64-unicode
ManifestDPIAware true
RequestExecutionLevel user
SetCompressor /SOLID lzma
SilentInstall silent
!ifndef STAGE
  !define STAGE "stage"
!endif
Name "NO BGM CAT 바로가기 다시 만들기"
OutFile "${STAGE}\바로가기 다시 만들기.exe"
Icon "${STAGE}\assets\icon\NoBgmCat.ico"
!ifndef VERSION
  !define VERSION "0.0.0"
!endif
VIProductVersion "${VERSION}.0"
VIAddVersionKey /LANG=1042 "ProductName" "NO BGM CAT"
VIAddVersionKey /LANG=1042 "FileDescription" "NO BGM CAT 바로가기 다시 만들기"
VIAddVersionKey /LANG=1042 "CompanyName" "Cinelatte studio"
VIAddVersionKey /LANG=1042 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=1042 "LegalCopyright" "Cinelatte studio / NOCAT production"
!include "LogicLib.nsh"

Section
  ${IfNot} ${FileExists} "$EXEDIR\runtime\python\pythonw.exe"
    MessageBox MB_OK|MB_ICONEXCLAMATION "NO BGM CAT 프로그램 파일을 찾지 못했어요. 설치 파일로 다시 설치해 주세요."
    Quit
  ${EndIf}
  SetOutPath "$EXEDIR"
  CreateShortcut "$DESKTOP\NO BGM CAT.lnk" "$EXEDIR\runtime\python\pythonw.exe" "-m nobgmcat.app" "$EXEDIR\assets\icon\NoBgmCat.ico" 0 SW_SHOWNORMAL "" "영상의 배경음악을 지워요"
  MessageBox MB_OK|MB_ICONINFORMATION "바탕화면에 NO BGM CAT 바로가기를 다시 만들었어요."
SectionEnd
