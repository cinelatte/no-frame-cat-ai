; NO BGM CAT 설치 파일 (NSIS 3)
; 빌드: build/build_installer.sh  (stage 폴더를 만든 뒤 makensis 로 이 파일을 컴파일)
;
; 흐름: 그래픽카드 확인 → 시작 화면 → 설치 폴더 선택(필요 공간 안내) → 설치
;       (Python 내장형 받기 → install.py 가 나머지를 받아 지문값 확인 후 설치) → 바탕화면 바로가기
; 관리자 권한 없이 사용자 계정에 설치한다. 시작 메뉴에는 넣지 않는다.

Target amd64-unicode
ManifestDPIAware true
RequestExecutionLevel user
SetCompressor /SOLID lzma

!define APPNAME "NO BGM CAT"
!ifndef VERSION
  !define VERSION "0.0.0"   ; build_installer.sh 가 config.py 의 APP_VERSION 을 넘겨 준다
!endif
!define PUBLISHER "Cinelatte studio"
!define UNINSTKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\NoBgmCat"
!define SHORTCUT "$DESKTOP\NO BGM CAT.lnk"
!ifndef STAGE
  !define STAGE "stage"
!endif
!ifndef OUTFILE
  !define OUTFILE "NoBgmCat_Setup_${VERSION}.exe"
!endif

; 설치 중 받는 Python (나머지 파일은 setup\manifest.json 에 있음)
!define PY_URL "https://www.python.org/ftp/python/3.14.10/python-3.14.10-embed-amd64.zip"
!define PY_SHA256 "90905e64a840557d8c1bc4f5b74db3d7ee85e3ffb217611cac1c7813acea4159"

; 필요한 공간 (KB, Windows 표시 단위). 설치 후 / 설치 중 최대(받은 파일이 잠시 함께 있을 때)
!define INSTALLED_KB 3740000   ; 약 3.6GB
!define PEAK_KB      5735000   ; 약 5.5GB

Name "${APPNAME}"
Caption "${APPNAME} 설치"
OutFile "${OUTFILE}"
InstallDir "$LOCALAPPDATA\NoBgmCat"
InstallDirRegKey HKCU "${UNINSTKEY}" "InstallLocation"
BrandingText "Cinelatte studio · NOCAT production"
ShowInstDetails show
ShowUninstDetails show

VIProductVersion "${VERSION}.0"
VIFileVersion "${VERSION}.0"
VIAddVersionKey /LANG=1042 "ProductName" "${APPNAME}"
VIAddVersionKey /LANG=1042 "FileDescription" "${APPNAME} 설치"
VIAddVersionKey /LANG=1042 "CompanyName" "${PUBLISHER}"
VIAddVersionKey /LANG=1042 "LegalCopyright" "Cinelatte studio / NOCAT production"
VIAddVersionKey /LANG=1042 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=1042 "ProductVersion" "${VERSION}"

!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"
!include "WinVer.nsh"
!include "FileFunc.nsh"
!include "WordFunc.nsh"

Var Variant        ; cu130 (PyTorch CUDA 13.0 빌드)
Var GpuName
Var GpuDriver      ; 예: 581.57
Var SpaceText
Var WelcomeText
Var InstalledKB
Var Tool           ; 임시
Var GpuError

; ------------------------------------------------------------------ 화면
!define MUI_ICON "${STAGE}\assets\icon\NoBgmCat.ico"
!define MUI_UNICON "${STAGE}\assets\icon\NoBgmCat.ico"
!define MUI_WELCOMEFINISHPAGE_BITMAP "art\welcome_280.bmp"
!define MUI_ABORTWARNING
!define MUI_ABORTWARNING_TEXT "설치를 그만둘까요? 지금까지 받은 파일은 남아 있어서, 다시 설치하면 이어서 받아요."

!define MUI_WELCOMEPAGE_TITLE "NO BGM CAT 설치"
!define MUI_WELCOMEPAGE_TEXT "$WelcomeText"
!define MUI_PAGE_CUSTOMFUNCTION_SHOW WelcomeShow
!insertmacro MUI_PAGE_WELCOME

!define MUI_DIRECTORYPAGE_TEXT_TOP "$SpaceText"
!define MUI_PAGE_CUSTOMFUNCTION_LEAVE DirLeave
!insertmacro MUI_PAGE_DIRECTORY

!insertmacro MUI_PAGE_INSTFILES

!define MUI_FINISHPAGE_TITLE "설치를 마쳤어요"
!define MUI_FINISHPAGE_TEXT "바탕화면의 NO BGM CAT 아이콘으로 실행할 수 있어요.$\r$\n$\r$\n지울 때는 Windows 설정의 '앱' 목록이나 설치 폴더의 '제거.exe'를 사용하세요."
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_TEXT "지금 NO BGM CAT 실행"
!define MUI_FINISHPAGE_RUN_FUNCTION LaunchApp
!define MUI_PAGE_CUSTOMFUNCTION_SHOW FinishShow
!insertmacro MUI_PAGE_FINISH

!define MUI_UNCONFIRMPAGE_TEXT_TOP "NO BGM CAT을 이 PC에서 지워요. 프로그램 파일, 분리 모델, 바탕화면 바로가기가 지워져요.$\r$\n만들어 둔 결과 영상과 소리 파일은 원본 영상 옆에 있으므로 지워지지 않아요."
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "Korean"
; 한국어 기본 글꼴(굴림 9pt) 대신 맑은 고딕 9pt
SetFont /LANG=${LANG_KOREAN} "Malgun Gothic" 9

; ------------------------------------------------------------------ 그래픽카드 확인
!include "lib.nsh"

Function DetectGpu
  ; 1) nvidia-smi (드라이버와 함께 설치됨)
  StrCpy $R5 ""
  StrCpy $R9 "$SYSDIR\nvidia-smi.exe"
  ${IfNot} ${FileExists} $R9
    StrCpy $R9 "$PROGRAMFILES64\NVIDIA Corporation\NVSMI\nvidia-smi.exe"
  ${EndIf}
  ${If} ${FileExists} $R9
    nsExec::ExecToStack '"$R9" --query-gpu=name,driver_version,compute_cap --format=csv,noheader'
    Pop $0
    Pop $1
    ${If} $0 == 0
      StrCpy $R5 $1
    ${EndIf}
  ${EndIf}
  ; 2) nvidia-smi 가 없으면 Windows 장치 정보 (계산 능력은 알 수 없음)
  ${If} $R5 == ""
    nsExec::ExecToStack `powershell.exe -NoProfile -NonInteractive -Command "$$v = Get-CimInstance Win32_VideoController | Where-Object { $$_.Name -like '*NVIDIA*' } | Select-Object -First 1; if ($$v) { $$d = $$v.DriverVersion -replace '\.',''; $$d = $$d.Substring($$d.Length - 5); $$v.Name + ', ' + $$d.Substring(0,3) + '.' + $$d.Substring(3) + ', ' }"`
    Pop $0
    Pop $1
    ${If} $0 == 0
      StrCpy $R5 $1
    ${EndIf}
  ${EndIf}

  Push $R5
  Call DecideVariant
  ${If} $GpuError == "nogpu"
    MessageBox MB_OK|MB_ICONSTOP "NVIDIA 그래픽카드를 찾지 못했어요.$\r$\n$\r$\nNO BGM CAT은 NVIDIA 그래픽카드가 있는 PC에서만 사용할 수 있어요. 그래픽카드가 있다면 NVIDIA 드라이버를 설치한 뒤 다시 실행해 주세요."
    Abort
  ${ElseIf} $GpuError == "oldgpu"
    MessageBox MB_OK|MB_ICONSTOP "이 그래픽카드에서는 NO BGM CAT을 사용할 수 없어요.$\r$\n$\r$\n그래픽카드: $GpuName$\r$\n필요한 그래픽카드: NVIDIA GTX 16 시리즈, RTX 20 시리즈 이상"
    Abort
  ${ElseIf} $GpuError == "olddriver"
    MessageBox MB_OK|MB_ICONSTOP "NVIDIA 드라이버를 업데이트해야 해요.$\r$\n$\r$\n그래픽카드: $GpuName$\r$\n현재 드라이버: $GpuDriver$\r$\n필요한 드라이버: 580 이상$\r$\n$\r$\nNVIDIA 앱이나 NVIDIA 홈페이지에서 드라이버를 업데이트한 뒤 다시 실행해 주세요."
    Abort
  ${EndIf}
  StrCpy $InstalledKB ${INSTALLED_KB}
  SectionSetSize 0 ${PEAK_KB}
FunctionEnd

; ------------------------------------------------------------------ 왼쪽 그림
; 그림 칸 크기는 글꼴(맑은 고딕 9pt)과 화면 배율에 따라 정해진다. 칸 높이보다 크거나 같은 그림 중 가장 작은 것을
; 골라, 늘리거나 줄이지 않고 원래 크기로 칸 가운데에 놓는다 (SS_CENTERIMAGE). 칸보다 크면 가장자리 빨간 여백만
; 잘리고, 작으면 남는 곳이 빨간색(그림 왼쪽 위 픽셀 색)으로 채워진다. 그래서 그림이 깨지지 않는다.
Function PickWizardImage   ; Push hwnd / Call / Pop 새 그림 핸들
  Exch $0
  Push $1
  Push $2
  Push $3
  System::Call '*(i,i,i,i)p.r1'
  System::Call 'user32::GetClientRect(p$0,p$1)'
  System::Call '*$1(i,i,i.r2,i.r3)'
  System::Free $1
  ${If} $3 <= 280
    StrCpy $1 "280"
  ${ElseIf} $3 <= 300
    StrCpy $1 "300"
  ${ElseIf} $3 <= 321
    StrCpy $1 "321"
  ${ElseIf} $3 <= 343
    StrCpy $1 "343"
  ${ElseIf} $3 <= 367
    StrCpy $1 "367"
  ${ElseIf} $3 <= 393
    StrCpy $1 "393"
  ${ElseIf} $3 <= 420
    StrCpy $1 "420"
  ${ElseIf} $3 <= 450
    StrCpy $1 "450"
  ${ElseIf} $3 <= 481
    StrCpy $1 "481"
  ${ElseIf} $3 <= 515
    StrCpy $1 "515"
  ${ElseIf} $3 <= 551
    StrCpy $1 "551"
  ${ElseIf} $3 <= 589
    StrCpy $1 "589"
  ${ElseIf} $3 <= 631
    StrCpy $1 "631"
  ${ElseIf} $3 <= 675
    StrCpy $1 "675"
  ${ElseIf} $3 <= 722
    StrCpy $1 "722"
  ${ElseIf} $3 <= 773
    StrCpy $1 "773"
  ${ElseIf} $3 <= 827
    StrCpy $1 "827"
  ${ElseIf} $3 <= 884
    StrCpy $1 "884"
  ${ElseIf} $3 <= 946
    StrCpy $1 "946"
  ${ElseIf} $3 <= 1013
    StrCpy $1 "1013"
  ${Else}
    StrCpy $1 "1084"
  ${EndIf}
  System::Call 'user32::GetWindowLongW(p$0,i-16)i.r2'
  IntOp $2 $2 | 0x200          ; SS_CENTERIMAGE
  System::Call 'user32::SetWindowLongW(p$0,i-16,ir2)'
  System::Call 'user32::LoadImageW(p0,w"$PLUGINSDIR\welcome_$1.bmp",i0,i0,i0,i0x10)p.r2'   ; IMAGE_BITMAP, LR_LOADFROMFILE, 원래 크기
  SendMessage $0 ${STM_SETIMAGE} 0 $2
  Pop $3
  Exch $2      ; $2 복원, 스택 맨 위 = 새 핸들
  Exch
  Pop $1
  Exch
  Pop $0       ; 스택에는 새 핸들만 남는다
FunctionEnd

Function WelcomeShow
  ${NSD_FreeImage} $mui.WelcomePage.Image.Bitmap
  Push $mui.WelcomePage.Image
  Call PickWizardImage
  Pop $mui.WelcomePage.Image.Bitmap
FunctionEnd

Function FinishShow
  ${NSD_FreeImage} $mui.FinishPage.Image.Bitmap
  Push $mui.FinishPage.Image
  Call PickWizardImage
  Pop $mui.FinishPage.Image.Bitmap
FunctionEnd

Function .onInit
  InitPluginsDir
  File "/oname=$PLUGINSDIR\welcome_280.bmp" "art\welcome_280.bmp"
  File "/oname=$PLUGINSDIR\welcome_300.bmp" "art\welcome_300.bmp"
  File "/oname=$PLUGINSDIR\welcome_321.bmp" "art\welcome_321.bmp"
  File "/oname=$PLUGINSDIR\welcome_343.bmp" "art\welcome_343.bmp"
  File "/oname=$PLUGINSDIR\welcome_367.bmp" "art\welcome_367.bmp"
  File "/oname=$PLUGINSDIR\welcome_393.bmp" "art\welcome_393.bmp"
  File "/oname=$PLUGINSDIR\welcome_420.bmp" "art\welcome_420.bmp"
  File "/oname=$PLUGINSDIR\welcome_450.bmp" "art\welcome_450.bmp"
  File "/oname=$PLUGINSDIR\welcome_481.bmp" "art\welcome_481.bmp"
  File "/oname=$PLUGINSDIR\welcome_515.bmp" "art\welcome_515.bmp"
  File "/oname=$PLUGINSDIR\welcome_551.bmp" "art\welcome_551.bmp"
  File "/oname=$PLUGINSDIR\welcome_589.bmp" "art\welcome_589.bmp"
  File "/oname=$PLUGINSDIR\welcome_631.bmp" "art\welcome_631.bmp"
  File "/oname=$PLUGINSDIR\welcome_675.bmp" "art\welcome_675.bmp"
  File "/oname=$PLUGINSDIR\welcome_722.bmp" "art\welcome_722.bmp"
  File "/oname=$PLUGINSDIR\welcome_773.bmp" "art\welcome_773.bmp"
  File "/oname=$PLUGINSDIR\welcome_827.bmp" "art\welcome_827.bmp"
  File "/oname=$PLUGINSDIR\welcome_884.bmp" "art\welcome_884.bmp"
  File "/oname=$PLUGINSDIR\welcome_946.bmp" "art\welcome_946.bmp"
  File "/oname=$PLUGINSDIR\welcome_1013.bmp" "art\welcome_1013.bmp"
  File "/oname=$PLUGINSDIR\welcome_1084.bmp" "art\welcome_1084.bmp"
  ${IfNot} ${RunningX64}
    MessageBox MB_OK|MB_ICONSTOP "NO BGM CAT은 64비트 Windows에서만 설치할 수 있어요."
    Abort
  ${EndIf}
  ${WinVerGetBuild} $0
  ${IfNot} ${AtLeastWin10}
  ${OrIf} $0 < 17134
    MessageBox MB_OK|MB_ICONSTOP "NO BGM CAT은 Windows 10 (2018년 4월 업데이트) 이상에서 설치할 수 있어요."
    Abort
  ${EndIf}

  Call DetectGpu

  StrCpy $SpaceText "설치에는 약 3.6GB가 필요해요. 설치하는 동안에는 받은 파일 때문에 잠시 약 5.5GB가 필요해요.$\r$\n$\r$\n설치할 폴더를 고른 뒤 '설치'를 눌러 주세요."

  StrCpy $WelcomeText "영상에서 배경음악만 지우는 프로그램을 설치해요.$\r$\n$\r$\n확인한 그래픽카드$\r$\n$GpuName (드라이버 $GpuDriver)$\r$\n$\r$\n설치하는 동안 PyTorch, FFmpeg, 분리 모델을 공식 주소에서 받아요. 받은 파일은 모두 지문값을 확인한 뒤 설치해요. 인터넷 속도에 따라 5~15분쯤 걸려요."
FunctionEnd

; ------------------------------------------------------------------ 폴더 확인
Function DirLeave
  ; 항상 NoBgmCat 폴더 안에 설치한다 (제거할 때 다른 파일을 건드리지 않도록)
  ${GetFileName} "$INSTDIR" $0
  ${If} $0 != "NoBgmCat"
    StrCpy $INSTDIR "$INSTDIR\NoBgmCat"
    ; "D:\\NoBgmCat" 처럼 역슬래시가 겹치지 않게
    ${WordReplace} "$INSTDIR" "\\" "\" "+" $INSTDIR
  ${EndIf}
  StrLen $0 $INSTDIR
  ${If} $0 > 90
    MessageBox MB_OK|MB_ICONEXCLAMATION "폴더 경로가 너무 길어요. 더 짧은 위치를 골라 주세요. (예: D:\NoBgmCat)"
    Abort
  ${EndIf}
  ; 이미 설치돼 있고 실행 중이면 덮어쓸 수 없다
  ${If} ${FileExists} "$INSTDIR\runtime\*.*"
    retry:
    ClearErrors
    Rename "$INSTDIR\runtime" "$INSTDIR\runtime.check"
    ${If} ${Errors}
      MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "NO BGM CAT이 실행 중이에요. 프로그램을 닫은 뒤 '다시 시도'를 눌러 주세요." IDRETRY retry
      Abort
    ${EndIf}
    Rename "$INSTDIR\runtime.check" "$INSTDIR\runtime"
  ${EndIf}
FunctionEnd

; ------------------------------------------------------------------ 설치
Function InstallPython
  ; 같은 Python 이 이미 설치돼 있으면 건너뛴다 (업데이트)
  ClearErrors
  FileOpen $2 "$INSTDIR\runtime\python\nbc-python.txt" r
  ${IfNot} ${Errors}
    FileRead $2 $3
    FileClose $2
    Push $3
    Call Trim
    Pop $3
    ${If} $3 == "${PY_SHA256}"
    ${AndIf} ${FileExists} "$INSTDIR\runtime\python\python.exe"
      DetailPrint "Python 실행 환경: 같은 버전이 있어서 건너뜀"
      Return
    ${EndIf}
  ${EndIf}
  ; 다른 버전이면 새로 설치 (부품도 다시 설치되도록 설치 기록을 지운다)
  RMDir /r "$INSTDIR\runtime"
  Delete "$INSTDIR\setup\installed.json"
  CreateDirectory "$INSTDIR\downloads"
  StrCpy $R0 "$INSTDIR\downloads\python-3.14.10-embed-amd64.zip"
  Push "curl.exe"
  Call SysTool
  Pop $R1
  ${IfNot} ${FileExists} $R1
    MessageBox MB_OK|MB_ICONSTOP "Windows 기본 도구(curl)를 찾지 못했어요. Windows 업데이트를 마친 뒤 다시 설치해 주세요."
    Abort
  ${EndIf}
  DetailPrint "받는 중: Python 실행 환경 (13MB)"
  nsExec::ExecToLog '"$R1" -sS -L --fail --retry 5 --retry-delay 3 --connect-timeout 30 -o "$R0" "${PY_URL}"'
  Pop $0
  ${If} $0 != 0
    MessageBox MB_OK|MB_ICONSTOP "Python 실행 환경을 받지 못했어요 (코드 $0).$\r$\n인터넷 연결을 확인한 뒤 설치 파일을 다시 실행해 주세요."
    Abort
  ${EndIf}

  ; 지문값 확인 (certutil 출력에서 64자리 값을 찾는다)
  Push "certutil.exe"
  Call SysTool
  Pop $R1
  nsExec::ExecToStack '"$R1" -hashfile "$R0" SHA256'
  Pop $0
  Call HashFromCertutil
  Pop $R2
  ${If} $R2 != "${PY_SHA256}"   ; StrCmp 는 대소문자를 구분하지 않음
    Delete $R0
    DetailPrint "지문값 불일치: $R2"
    MessageBox MB_OK|MB_ICONSTOP "받은 Python 실행 환경의 지문값이 맞지 않아서 설치를 멈췄어요.$\r$\n설치 파일을 다시 실행해 주세요."
    Abort
  ${EndIf}
  DetailPrint "  지문값 확인 완료"

  CreateDirectory "$INSTDIR\runtime\python"
  Push "tar.exe"
  Call SysTool
  Pop $R1
  nsExec::ExecToLog '"$R1" -xf "$R0" -C "$INSTDIR\runtime\python"'
  Pop $0
  ${IfNot} ${FileExists} "$INSTDIR\runtime\python\python.exe"
    MessageBox MB_OK|MB_ICONSTOP "Python 실행 환경을 풀지 못했어요 (코드 $0)."
    Abort
  ${EndIf}
  ; 부품 폴더와 프로그램 폴더를 찾도록 경로 설정
  FileOpen $2 "$INSTDIR\runtime\python\python314._pth" w
  FileWrite $2 "python314.zip$\r$\n.$\r$\nLib\site-packages$\r$\n..\..$\r$\nimport site$\r$\n"
  FileClose $2
  FileOpen $2 "$INSTDIR\runtime\python\nbc-python.txt" w
  FileWrite $2 "${PY_SHA256}"
  FileClose $2
  Delete $R0
FunctionEnd

Section "NO BGM CAT" SecMain
  SectionIn RO
  SetOutPath "$INSTDIR"
  DetailPrint "프로그램 파일 복사"
  RMDir /r "$INSTDIR\nobgmcat"
  RMDir /r "$INSTDIR\ui"
  RMDir /r "$INSTDIR\assets"
  RMDir /r "$INSTDIR\third_party_licenses"
  File /r /x __pycache__ "${STAGE}\nobgmcat"
  File /r "${STAGE}\ui"
  File /r "${STAGE}\assets"
  File /r "${STAGE}\third_party_licenses"
  File "${STAGE}\THIRD_PARTY_NOTICES.md"
  File "${STAGE}\바로가기 다시 만들기.exe"
  SetOutPath "$INSTDIR\setup"
  File "${STAGE}\setup\install.py"
  File "${STAGE}\setup\manifest.json"
  File /r "${STAGE}\setup\proxy_tools"
  SetOutPath "$INSTDIR"

  ; 제거 파일과 '앱' 목록 등록 (설치가 중간에 멈춰도 지울 수 있게 먼저 만든다)
  WriteUninstaller "$INSTDIR\제거.exe"
  WriteRegStr HKCU "${UNINSTKEY}" "DisplayName" "${APPNAME}"
  WriteRegStr HKCU "${UNINSTKEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINSTKEY}" "Publisher" "${PUBLISHER}"
  WriteRegStr HKCU "${UNINSTKEY}" "DisplayIcon" "$INSTDIR\assets\icon\NoBgmCat.ico"
  WriteRegStr HKCU "${UNINSTKEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINSTKEY}" "UninstallString" '"$INSTDIR\제거.exe"'
  WriteRegDWORD HKCU "${UNINSTKEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINSTKEY}" "NoRepair" 1
  WriteRegDWORD HKCU "${UNINSTKEY}" "EstimatedSize" $InstalledKB

  Call InstallPython

  DetailPrint "나머지 파일을 받아서 설치해요."
  Delete "$PLUGINSDIR\result.txt"
  nsExec::ExecToLog '"$INSTDIR\runtime\python\python.exe" -u "$INSTDIR\setup\install.py" --dir "$INSTDIR" --variant $Variant --result "$PLUGINSDIR\result.txt"'
  Pop $0
  StrCpy $1 ""
  StrCpy $2 ""
  ClearErrors
  FileOpen $3 "$PLUGINSDIR\result.txt" r
  ${IfNot} ${Errors}
    FileReadUTF16LE $3 $1
    FileReadUTF16LE $3 $2
    FileClose $3
  ${EndIf}
  Push $1
  Call Trim
  Pop $1
  Push $2
  Call Trim
  Pop $2
  ${If} $1 != "OK"
    ${If} $2 == ""
      StrCpy $2 "설치 도우미가 끝까지 실행되지 못했어요 (코드 $0). 자세한 내용은 설치 폴더의 logs\install.log 에 있어요."
    ${EndIf}
    MessageBox MB_OK|MB_ICONSTOP "설치를 마치지 못했어요.$\r$\n$\r$\n$2$\r$\n$\r$\n같은 설치 파일을 다시 실행하면 받은 부분부터 이어서 설치해요."
    DetailPrint "설치를 마치지 못했어요."
    Abort
  ${EndIf}

  ; 바탕화면 바로가기 (시작 메뉴에는 넣지 않음)
  SetOutPath "$INSTDIR"
  CreateShortcut "${SHORTCUT}" "$INSTDIR\runtime\python\pythonw.exe" "-m nobgmcat.app" "$INSTDIR\assets\icon\NoBgmCat.ico" 0 SW_SHOWNORMAL "" "영상의 배경음악을 지워요"
  DetailPrint "바탕화면에 바로가기를 만들었어요."

  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  WriteRegDWORD HKCU "${UNINSTKEY}" "EstimatedSize" $0
SectionEnd

Function LaunchApp
  SetOutPath "$INSTDIR"
  Exec '"$INSTDIR\runtime\python\pythonw.exe" -m nobgmcat.app'
FunctionEnd

; ------------------------------------------------------------------ 제거
Section "Uninstall"
  ; 실행 중이면 파일이 잠겨 있어서 지울 수 없다
  ${If} ${FileExists} "$INSTDIR\runtime\*.*"
    un_retry:
    ClearErrors
    Rename "$INSTDIR\runtime" "$INSTDIR\runtime.check"
    ${If} ${Errors}
      MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "NO BGM CAT이 실행 중이에요. 프로그램을 닫은 뒤 '다시 시도'를 눌러 주세요." IDRETRY un_retry
      Abort
    ${EndIf}
    Rename "$INSTDIR\runtime.check" "$INSTDIR\runtime"
  ${EndIf}

  Delete "${SHORTCUT}"
  ; 이 프로그램이 만든 것만 지운다
  RMDir /r "$INSTDIR\nobgmcat"
  RMDir /r "$INSTDIR\ui"
  RMDir /r "$INSTDIR\assets"
  RMDir /r "$INSTDIR\third_party_licenses"
  RMDir /r "$INSTDIR\runtime"
  RMDir /r "$INSTDIR\tools"
  RMDir /r "$INSTDIR\models"
  RMDir /r "$INSTDIR\setup"
  RMDir /r "$INSTDIR\downloads"
  RMDir /r "$INSTDIR\cache"
  RMDir /r "$INSTDIR\logs"
  Delete "$INSTDIR\THIRD_PARTY_NOTICES.md"
  Delete "$INSTDIR\바로가기 다시 만들기.exe"
  Delete "$INSTDIR\제거.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "${UNINSTKEY}"
SectionEnd
