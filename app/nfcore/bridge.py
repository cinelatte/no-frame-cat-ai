"""AI로 연결 영상 만들기 (이음매를 새로 생성한 영상으로 잇기).

흐름:  이음매 고르기 → 준비물(SeamKit) → 프롬프트 → [확인] → 생성 → 후보로 넣기 → 비교해서 고르기

생성 방법은 셋이고 사용자가 고른다.
  web : 준비물과 프롬프트를 건네고 사용자가 웹에서 직접 생성. 내려받기 폴더를 지켜보다 새 영상을 후보로 넣는다. (비용 없음)
  cli : Higgsfield 공식 CLI로 생성. 구독 크레딧을 쓴다. 로그인은 사용자가 브라우저에서 직접 한다.
  api : 사용자가 설정에 넣은 API 키로 생성. (선택 기능)

지키는 것:
  - 비밀번호·로그인 정보는 저장하지도, 받지도 않는다.
  - 비용이 드는 생성은 사용자가 확인한 '확인표(Ticket)' 없이는 보낼 수 없다. 생성할 때마다 새로 확인한다.
  - 여기에는 언어 AI가 없다. 프롬프트는 측정값을 문장 틀에 채워 만들고,
    더 좋은 프롬프트가 필요하면 'AI에게 넘기기'로 사용자가 쓰는 AI 대화에 건넨다.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import time
from dataclasses import dataclass

from .time import secs


# ── 준비물 ────────────────────────────────────────────────

@dataclass(frozen=True)
class Motion:
    """이음매 앞뒤에서 잰 움직임 (재는 일은 nfc가 한다)."""
    camera: str = "static"     # static | push_in | pull_out | pan_left | pan_right | tilt_up | tilt_down
    speed: str = "slow"        # slow | medium | fast
    subject: str = "slight"    # still | slight | active
    bright: float = 0.0        # 뒤 장면이 얼마나 더 밝은가 (L 차이, 음수면 더 어두움)


@dataclass(frozen=True)
class SeamKit:
    left: str                  # 앞 클립 id
    right: str                 # 뒤 클립 id
    frame_a: str               # 앞 영상 마지막 프레임 파일  → @이미지 1
    frame_b: str               # 뒤 영상 첫 프레임 파일      → @이미지 2
    dur: int                   # 이어야 할 길이 (틱)
    motion: Motion = Motion()
    prompt_a: str = ""         # 앞 영상을 만들 때 쓴 프롬프트
    prompt_b: str = ""


# ── 기본 프롬프트 (측정값 → 문장 틀) ──────────────────────

_CAM = {
    "ko": {"static": "카메라는 움직이지 않고 고정되어 있다", "push_in": "카메라가 {s} 앞으로 다가간다",
           "pull_out": "카메라가 {s} 뒤로 물러난다", "pan_left": "카메라가 {s} 왼쪽으로 이동한다",
           "pan_right": "카메라가 {s} 오른쪽으로 이동한다", "tilt_up": "카메라가 {s} 위로 올라간다",
           "tilt_down": "카메라가 {s} 아래로 내려간다"},
    "en": {"static": "The camera stays locked off and does not move", "push_in": "The camera pushes in {s}",
           "pull_out": "The camera pulls back {s}", "pan_left": "The camera moves left {s}",
           "pan_right": "The camera moves right {s}", "tilt_up": "The camera rises {s}",
           "tilt_down": "The camera lowers {s}"},
}
_SPD = {"ko": {"slow": "천천히", "medium": "일정한 속도로", "fast": "빠르게"},
        "en": {"slow": "slowly", "medium": "at a steady pace", "fast": "quickly"}}
_SUB = {
    "ko": {"still": "인물은 거의 움직이지 않는다", "slight": "인물은 작은 움직임만 자연스럽게 이어 간다",
           "active": "인물의 움직임이 끊기지 않고 그대로 이어진다"},
    "en": {"still": "The subject stays almost still", "slight": "The subject continues with only small natural movement",
           "active": "The subject's movement continues without interruption"},
}
_BODY = {
    "ko": ("@이미지 1에서 시작해 @이미지 2로 끝나는, 컷 없이 한 번에 이어지는 {dur}초 숏. "
           "{cam}. {sub}. {light}"
           "장면 전환, 새로운 인물이나 물건의 등장 없음. "
           "얼굴·머리·옷·배경은 @이미지 1 그대로 사용하고 어떤 변화나 변형도 주지 않는다."),
    "en": ("One continuous {dur}-second shot with no cut, starting on @이미지 1 and ending on @이미지 2. "
           "{cam}. {sub}. {light}"
           "No scene change and no new people or objects. "
           "Use the face, hair, clothing and background exactly as in @이미지 1 with no change or alteration."),
}
_LIGHT = {
    "ko": {0: "빛과 색은 처음부터 끝까지 같게 유지한다. ", 1: "빛은 @이미지 2의 밝기까지 서서히 밝아진다. ",
           -1: "빛은 @이미지 2의 밝기까지 서서히 어두워진다. "},
    "en": {0: "Lighting and colour stay the same throughout. ", 1: "The light gradually brightens to match @이미지 2. ",
           -1: "The light gradually dims to match @이미지 2. "},
}
_SCENE = {"ko": "장면: {x}", "en": "Scene: {x}"}


def build_prompt(kit: SeamKit, lang="ko", scene=None):
    """측정값으로 기본 프롬프트를 만든다. scene을 안 주면 앞 영상의 원래 프롬프트를 장면 설명으로 쓴다."""
    m = kit.motion
    cam = _CAM[lang][m.camera].format(s=_SPD[lang][m.speed])
    light = _LIGHT[lang][0 if abs(m.bright) < 3 else (1 if m.bright > 0 else -1)]
    text = _BODY[lang].format(dur=f"{secs(kit.dur):.1f}".rstrip("0").rstrip("."), cam=cam,
                              sub=_SUB[lang][m.subject], light=light)
    scene = (scene if scene is not None else kit.prompt_a).strip()
    return text + ("\n" + _SCENE[lang].format(x=scene) if scene else "")


# ── AI에게 넘기기 ─────────────────────────────────────────

DESTS = {
    "claude": {"name": "Claude", "url": "https://claude.ai/new"},
    "chatgpt": {"name": "ChatGPT", "url": "https://chatgpt.com/"},
    "copy": {"name": "복사만 하기", "url": ""},
}   # 사용자가 설정에서 주소를 더하거나(다른 AI, 프로젝트 주소) 바꿀 수 있다

_CAM_KO = {"static": "고정", "push_in": "다가감", "pull_out": "물러남", "pan_left": "왼쪽 이동",
           "pan_right": "오른쪽 이동", "tilt_up": "위로", "tilt_down": "아래로"}


def handoff_text(kit: SeamKit, model, base_prompt, lang="ko"):
    """어느 AI 대화에 붙여 넣어도 같은 형식의 프롬프트가 돌아오도록, 규칙을 문장 안에 담는다."""
    m = kit.motion
    out_lang = {"ko": "한국어", "en": "영어"}[lang]
    lines = [
        "두 장면 사이를 잇는 짧은 연결 영상의 생성 프롬프트를 써 주세요.",
        "",
        "첨부한 이미지",
        "- 첫 번째 이미지: 앞 영상의 마지막 프레임 (@이미지 1, 시작 화면)",
        "- 두 번째 이미지: 뒤 영상의 첫 프레임 (@이미지 2, 끝 화면)",
        "",
        "조건",
        f"- 영상 생성 모델: {model}",
        f"- 길이: {secs(kit.dur):.1f}초",
        f"- 카메라 움직임(측정): {_CAM_KO[m.camera]}, 속도 {_SPD['ko'][m.speed]}",
        f"- 인물 움직임(측정): {_SUB['ko'][m.subject]}",
        f"- 밝기 차이(측정): 뒤 장면이 {abs(m.bright):.0f}만큼 {'밝음' if m.bright > 0 else '어두움'}"
        if abs(m.bright) >= 3 else "- 밝기 차이(측정): 거의 없음",
    ]
    if kit.prompt_a:
        lines += ["", "앞 영상을 만들 때 쓴 프롬프트", kit.prompt_a]
    if kit.prompt_b:
        lines += ["", "뒤 영상을 만들 때 쓴 프롬프트", kit.prompt_b]
    lines += [
        "", "프로그램이 만든 기본 프롬프트 (고쳐 쓸 바탕)", base_prompt, "",
        "지켜야 할 규칙",
        "1. 입력 이미지는 @이미지 1, @이미지 2로 부를 것. 입력 영상이 있으면 @동영상 1처럼 부를 것.",
        "2. 얼굴·머리·옷·배경은 다시 묘사하지 말고, 첨부 이미지 그대로 어떤 변화도 주지 말라고 지시할 것.",
        "3. 컷 전환 없이 @이미지 1에서 @이미지 2까지 한 번에 이어지는 한 숏으로 쓸 것.",
        "4. 생성이 거부될 수 있는 과격한 표현은 처음부터 중립적인 표현으로 쓸 것.",
        f"5. 설명 없이 프롬프트 본문만, {out_lang}로 답할 것.",
    ]
    return "\n".join(lines)


# ── 생성 ──────────────────────────────────────────────────

@dataclass(frozen=True)
class GenRequest:
    model: str                 # 매번 사용자가 고른다
    prompt: str
    frame_a: str
    frame_b: str
    dur_s: float
    out_dir: str


@dataclass(frozen=True)
class Cost:
    credits: float | None = None    # 모르면 None → 화면에 '예상 비용을 알 수 없음'으로 보여 준다
    unit: str = "크레딧"
    note: str = ""


class Ticket:
    """사용자가 '이 내용, 이 비용으로 생성'을 확인했다는 표. 화면의 확인 버튼만 만든다. 한 번 쓰면 끝."""

    def __init__(self, req: GenRequest, cost: Cost):
        self.req, self.cost, self.at, self.used = req, cost, time.time(), False

    def spend(self, req):
        if self.used or req != self.req:
            raise PermissionError("확인하지 않은 생성 요청입니다")
        self.used = True


class Provider:
    """생성 방법 하나. cli·api가 이것을 구현한다."""
    name = ""
    paid = True

    def available(self):
        """(쓸 수 있는가, 안 되면 사용자에게 보여 줄 이유)"""
        raise NotImplementedError

    def models(self):
        raise NotImplementedError

    def estimate(self, req: GenRequest) -> Cost:
        raise NotImplementedError

    def submit(self, ticket: Ticket):
        """생성을 요청하고 작업 번호를 돌려준다. 반드시 ticket.spend(req)부터 부른다."""
        raise NotImplementedError

    def poll(self, handle):
        """('wait' | 'done' | 'error', 진행률 또는 메시지)"""
        raise NotImplementedError

    def fetch(self, handle, out_dir):
        """끝난 영상을 내려받아 파일 경로를 돌려준다."""
        raise NotImplementedError


def tool_status():
    """CLI 방식에 필요한 것이 PC에 있는지. 설치하지는 않고 알려만 준다."""
    def ver(cmd):
        exe = shutil.which(cmd)
        if not exe:
            return None
        try:
            return subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=10).stdout.strip() or "?"
        except Exception:
            return "?"
    return {"node": ver("node"), "higgsfield": ver("higgsfield")}


class CliProvider(Provider):
    """Higgsfield 공식 CLI. 명령 형식은 5단계에서 공식 문서를 보고 채운다 (여기는 자리만)."""
    name = "cli"

    def available(self):
        st = tool_status()
        if not st["node"]:
            return False, "Node.js가 설치되어 있지 않습니다."
        if not st["higgsfield"]:
            return False, "Higgsfield CLI가 설치되어 있지 않습니다."
        return True, ""


class WebWatch:
    """웹에서 직접 생성할 때: 내려받기 폴더에 새로 생긴 영상을 찾아 준다."""
    paid = False
    EXTS = (".mp4", ".mov", ".webm")

    def __init__(self, folder):
        self.folder = folder
        self.since = time.time()
        self._seen = self._scan()
        self._last = {}

    def _scan(self):
        out = {}
        try:
            for e in os.scandir(self.folder):
                if e.is_file() and e.name.lower().endswith(self.EXTS):
                    st = e.stat()
                    out[e.path] = (st.st_size, st.st_mtime)
        except OSError:
            pass
        return out

    def poll(self):
        """새로 생겼고 크기가 더는 변하지 않는(내려받기가 끝난) 영상들."""
        now, done = self._scan(), []
        for path, sig in now.items():
            if path not in self._seen and sig[1] >= self.since - 1:
                if self._last.get(path) == sig:
                    done.append(path)
        self._last = now
        for p in done:
            self._seen[p] = now[p]
        return done
