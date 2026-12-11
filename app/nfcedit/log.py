"""편집 프로그램 기록 (자료 폴더의 editor.log). 문제가 생겼을 때 사용자가 보내 줄 수 있게 남긴다."""
import logging
import os
from logging.handlers import RotatingFileHandler

_log = None


def get(data_dir=None):
    global _log
    if _log is None:
        _log = logging.getLogger("nfcedit")
        _log.setLevel(logging.INFO)
        if data_dir:
            os.makedirs(data_dir, exist_ok=True)
            h = RotatingFileHandler(os.path.join(data_dir, "editor.log"), maxBytes=1_000_000, backupCount=2,
                                    encoding="utf-8")
            h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(threadName)s %(message)s"))
            _log.addHandler(h)
    return _log
