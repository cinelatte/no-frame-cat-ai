"""편집 프로그램 시작 (미리보기 묶음·개발용). 같은 폴더의 lib(추가 부품)를 먼저 찾게 한다."""
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
for p in (HERE, os.path.join(HERE, "lib")):
    if p not in sys.path:
        sys.path.insert(0, p)

if __name__ == "__main__":
    try:
        from nfcedit.main import data_dir, main
        main()
    except Exception:       # noqa: BLE001
        text = traceback.format_exc()
        try:
            from nfcedit.main import data_dir
            os.makedirs(data_dir(), exist_ok=True)
            log = os.path.join(data_dir(), "시작_오류.txt")
            with open(log, "w", encoding="utf-8") as f:
                f.write(text)
        except Exception:       # noqa: BLE001
            log = "(기록 실패)"
        if os.name == "nt":
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, f"NO FRAME CAT을 시작하지 못했습니다.\n기록: {log}", "NO FRAME CAT", 0x10)
        raise
