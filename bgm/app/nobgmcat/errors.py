"""사용자에게 보여 줄 오류. message 는 창에 그대로 표시한다."""


class NoBgmCatError(Exception):
    code = "E000"

    def __init__(self, message: str, detail: str = ""):
        super().__init__(message)
        self.message = message
        self.detail = detail


class Cancelled(NoBgmCatError):
    code = "C000"

    def __init__(self):
        super().__init__("중지했어요.")


class UnsupportedFile(NoBgmCatError):
    code = "E101"


class NoAudio(NoBgmCatError):
    code = "E102"


class MediaError(NoBgmCatError):
    code = "E103"


class OutputError(NoBgmCatError):
    code = "E104"


class ModelMissing(NoBgmCatError):
    code = "E201"


class GpuMemoryError(NoBgmCatError):
    code = "E202"


class GpuUnavailable(NoBgmCatError):
    code = "E203"
