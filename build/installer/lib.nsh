; NO BGM CAT 설치 파일 도움 함수 (installer.nsi 와 test_lib.nsi 가 함께 쓴다)
; ------------------------------------------------------------------ 도움 함수
; 문자열에서 공백과 줄바꿈을 앞뒤로 지운다.  Push str / Call Trim / Pop out
Function Trim
  Exch $R0
  Push $R1
  loop_l:
    StrCpy $R1 $R0 1
    ${If} $R1 == " "
    ${OrIf} $R1 == "$\r"
    ${OrIf} $R1 == "$\n"
    ${OrIf} $R1 == "$\t"
      StrCpy $R0 $R0 "" 1
      Goto loop_l
    ${EndIf}
  loop_r:
    StrCpy $R1 $R0 1 -1
    ${If} $R1 == " "
    ${OrIf} $R1 == "$\r"
    ${OrIf} $R1 == "$\n"
    ${OrIf} $R1 == "$\t"
      StrCpy $R0 $R0 -1
      Goto loop_r
    ${EndIf}
  Pop $R1
  Exch $R0
FunctionEnd

; 여러 줄 출력의 첫 줄.  Push str / Call FirstLine / Pop out
Function FirstLine
  Exch $R0
  Push $R1
  Push $R2
  StrCpy $R2 0
  loop:
    StrCpy $R1 $R0 1 $R2
    ${If} $R1 == ""
      Goto done
    ${EndIf}
    ${If} $R1 == "$\r"
    ${OrIf} $R1 == "$\n"
      StrCpy $R0 $R0 $R2
      Goto done
    ${EndIf}
    IntOp $R2 $R2 + 1
    Goto loop
  done:
  Pop $R2
  Pop $R1
  Exch $R0
FunctionEnd

; "581.57" → 58157,  "7.5" → 75 (scale 10),  잘못된 값 → 0
; Push value / Push scale(100|10) / Call VerToInt / Pop out
Function VerToInt
  Exch $R1        ; scale
  Exch
  Exch $R0        ; value
  Push $R2
  Push $R3
  ClearErrors
  ${WordFind} "$R0" "." "E+1" $R2
  ${If} ${Errors}
    StrCpy $R2 $R0
    StrCpy $R3 "0"
  ${Else}
    ${WordFind} "$R0" "." "+2" $R3
  ${EndIf}
  ; 숫자가 아니면 0
  IntOp $R2 $R2 + 0
  ${If} $R1 == 100
    StrLen $Tool $R3
    ${If} $Tool == 1
      StrCpy $R3 "$R30"
    ${EndIf}
    StrCpy $R3 $R3 2
  ${Else}
    StrCpy $R3 $R3 1
  ${EndIf}
  IntOp $R3 $R3 + 0
  IntOp $R0 $R2 * $R1
  IntOp $R0 $R0 + $R3
  Pop $R3
  Pop $R2
  ; 스택: (원래 R1) (원래 R0)  →  결과만 남기고 R0, R1 복원
  Exch $R0
  Exch
  Pop $R1
FunctionEnd

; System32 도구 경로 (64-bit 설치 파일이라 그대로 System32)
; Push name / Call SysTool / Pop path
Function SysTool
  Exch $R0
  ${If} ${FileExists} "$WINDIR\Sysnative\$R0"
    StrCpy $R0 "$WINDIR\Sysnative\$R0"
  ${Else}
    StrCpy $R0 "$SYSDIR\$R0"
  ${EndIf}
  Exch $R0
FunctionEnd



; 모든 글자가 0~9, a~f(대소문자 무관)인지.  Push str / Call IsHex / Pop 1|0
; (StrCmp 는 대소문자를 구분하지 않으므로 A~F 도 맞는 것으로 본다)
Function IsHex
  Exch $R0
  Push $R1
  Push $R2
  Push $R3
  Push $R4
  Push $R5
  StrCpy $R2 0
  StrCpy $R3 1
  StrCmp $R0 "" 0 hex_loop
    StrCpy $R3 0
  hex_loop:
    StrCpy $R1 $R0 1 $R2
    StrCmp $R1 "" hex_done
    StrCpy $R4 0
    hex_scan:
      StrCpy $R5 "0123456789abcdef" 1 $R4
      StrCmp $R5 "" hex_bad
      StrCmp $R1 $R5 hex_next
      IntOp $R4 $R4 + 1
      Goto hex_scan
    hex_bad:
      StrCpy $R3 0
      Goto hex_done
    hex_next:
    IntOp $R2 $R2 + 1
    Goto hex_loop
  hex_done:
  StrCpy $R0 $R3
  Pop $R5
  Pop $R4
  Pop $R3
  Pop $R2
  Pop $R1
  Exch $R0
FunctionEnd

; certutil -hashfile 출력에서 64자리 지문값을 찾는다.  Push output / Call HashFromCertutil / Pop hash ("" = 못 찾음)
Function HashFromCertutil
  Exch $R0
  Push $R1
  Push $R2
  Push $R3
  StrCpy $R1 ""
  StrCpy $R2 1
  loop:
    ClearErrors
    ${WordFind} "$R0" "$\n" "E+$R2" $R3
    ${If} ${Errors}
      ${If} $R2 == 1
        StrCpy $R3 $R0
      ${Else}
        Goto done
      ${EndIf}
    ${EndIf}
    ${WordReplace} "$R3" " " "" "+" $R3
    Push $R3
    Call Trim
    Pop $R3
    StrLen $Tool $R3
    ${If} $Tool == 64
      ; 길이만 보면 "SHA256의 <경로> 해시:" 줄이 우연히 64글자일 때 잘못 고른다. 모든 글자가 16진수일 때만 지문값.
      Push $R3
      Call IsHex
      Pop $Tool
      ${If} $Tool == 1
        StrCpy $R1 $R3
        Goto done
      ${EndIf}
    ${EndIf}
    IntOp $R2 $R2 + 1
    ${If} $R2 > 10
      Goto done
    ${EndIf}
    Goto loop
  done:
  StrCpy $R0 $R1
  Pop $R3
  Pop $R2
  Pop $R1
  Exch $R0
FunctionEnd

; 그래픽카드 정보 한 줄("이름, 드라이버, 계산능력")로 설치 종류를 정한다.
; Push line / Call DecideVariant  →  $GpuName, $GpuDriver, $Variant, $GpuError
;   $GpuError: "" 정상, nogpu, oldgpu(GTX 16 미만), olddriver(580 미만)
Function DecideVariant
  Exch $R5
  Push $R6
  Push $R7
  Push $R8
  Push $0
  StrCpy $GpuError ""
  StrCpy $Variant ""
  StrCpy $GpuName ""
  StrCpy $GpuDriver ""
  Push $R5
  Call FirstLine
  Call Trim
  Pop $R5
  ${If} $R5 == ""
    StrCpy $GpuError "nogpu"
    Goto out
  ${EndIf}
  ClearErrors
  ${WordFind} "$R5" ", " "E+1" $GpuName
  ${If} ${Errors}
    StrCpy $GpuName $R5
  ${EndIf}
  ClearErrors
  ${WordFind} "$R5" ", " "E+2" $GpuDriver
  ${If} ${Errors}
    StrCpy $GpuDriver "0"
  ${EndIf}
  ClearErrors
  ${WordFind} "$R5" ", " "E+3" $R6
  ${If} ${Errors}
    StrCpy $R6 ""
  ${EndIf}
  Push $GpuDriver
  Call Trim
  Pop $GpuDriver
  Push $R6
  Call Trim
  Pop $R6

  Push $GpuDriver
  Push 100
  Call VerToInt
  Pop $R7            ; 드라이버 x100
  Push $R6
  Push 10
  Call VerToInt
  Pop $R8            ; 계산 능력 x10 (모르면 0)

  ; 계산 능력을 모를 때(nvidia-smi 가 없을 때): 이름으로 판단 (GTX 16, RTX 계열만 지원)
  ${If} $R8 == 0
    StrCpy $R8 50
    ClearErrors
    ${WordFind} "$GpuName" "GTX 16" "E+1{" $0
    ${IfNot} ${Errors}
      StrCpy $R8 75
    ${EndIf}
    ClearErrors
    ${WordFind} "$GpuName" "RTX" "E+1{" $0
    ${IfNot} ${Errors}
      StrCpy $R8 75
    ${EndIf}
    ClearErrors
  ${EndIf}

  ; GTX 16 시리즈, RTX 20 시리즈 이상 (계산 능력 7.5 이상)
  ${If} $R8 < 75
    StrCpy $GpuError "oldgpu"
    Goto out
  ${EndIf}
  ; PyTorch CUDA 13.0 빌드: 드라이버 580 이상
  ${If} $R7 < 58000
    StrCpy $GpuError "olddriver"
    Goto out
  ${EndIf}
  StrCpy $Variant "cu130"
  out:
  Pop $0
  Pop $R8
  Pop $R7
  Pop $R6
  Pop $R5
FunctionEnd
