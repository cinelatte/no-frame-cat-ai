"""기록 파일. 문제가 생기면 logs/NoFrameCat.log 를 보내 주시면 원인을 찾을 수 있다."""
import logging
import logging.handlers

from . import config

_configured = False


def get_logger() -> logging.Logger:
    global _configured
    logger = logging.getLogger("noframecat")
    if not _configured:
        logger.setLevel(logging.INFO)
        fmt = logging.Formatter("%(asctime)s %(levelname)s %(threadName)s %(message)s")
        try:
            config.logs_dir().mkdir(parents=True, exist_ok=True)
            fh = logging.handlers.RotatingFileHandler(
                config.logs_dir() / "NoFrameCat.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
            fh.setFormatter(fmt)
            logger.addHandler(fh)
        except OSError:
            pass
        _configured = True
    return logger
