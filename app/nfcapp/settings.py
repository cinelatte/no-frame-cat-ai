"""사용자 설정 (프로그램 폴더의 settings.json). 지금은 이어 붙이기 결과의 저장 폴더만 기억한다."""
import json
import os

from . import config
from .log import get_logger

log = get_logger()


def _path():
    return os.path.join(str(config.app_dir()), "settings.json")


def load():
    try:
        with open(_path(), encoding="utf-8") as f:
            d = json.load(f)
            return d if isinstance(d, dict) else {}
    except FileNotFoundError:
        return {}
    except Exception:
        log.warning("settings.json 을 읽지 못해 기본값으로 시작합니다.")
        return {}


def save(d):
    try:
        tmp = _path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
        os.replace(tmp, _path())
    except Exception:
        log.warning("settings.json 을 저장하지 못했습니다.")
