"""AI API 기반 (중간본 39) — Claude와 ChatGPT(OpenAI) 둘 다. 어느 쪽을 쓸지(또는 둘 다)는 사용자가 고른다.

지키는 것
- 키는 Windows 자격 증명 관리자에만 둔다 (Claude·ChatGPT 따로) ('이 PC에 기억하기'를 끄면 프로그램을 켜 둔 동안 메모리에만).
  프로젝트·설정·기록 파일에는 키를 절대 쓰지 않는다. 기록에는 상태 번호와 크기만 남긴다.
- 보내는 것은 작게 줄인 정지 화면과 측정 숫자·짧은 글뿐 (영상·소리·파일 이름·경로는 보내지 않는다).
- 'API 사용'을 끄면 그쪽으로는 아무것도 보내지 않는다. 한 달 한도에 닿으면 API 기능만 멈춘다.
- 연결 확인은 모델 목록만 받는다 (글·장면을 보내지 않음). 새 모델은 목록에서 저절로 더해진다 (중간본 41).
- 같은 요청(같은 장면·같은 글·같은 모델)은 결과를 기억해 다시 보내지 않는다.
- 추가 설치 없음: 인터넷 요청은 파이썬 기본 urllib, 키 보관은 Windows advapi32를 바로 부른다.

이 모듈은 API를 켜거나 실제로 부를 때만 불러온다 (꺼 두면 프로그램에 아무 영향 없음).
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import re
import threading
import time
import urllib.error
import urllib.request

TIMEOUT = 90                 # 초: 한 번 요청을 기다리는 시간
RETRY = (3, 8)               # 잠깐 실패(과부하·연결 끊김)일 때 다시 보내기 전 기다리는 시간 (초)
RETRY_AFTER_MAX = 20
LIMIT_MAX = 1000.0
IMG_EDGE = 1024              # 보내는 정지 화면의 긴 변 (px) — 작게 줄여 비용을 낮춘다

# 모델: API 이름 → (입력 $/백만 토큰, 출력 $/백만 토큰, 화면에 보일 이름)
# 가격·이름은 2026-12-22 공식 가격표 (platform.claude.com · developers.openai.com).
# 새 모델은 목록 받기(fetch_models)로 저절로 더해지고, 가격은 여기 넣기 전까지 가장 비싼 값으로 셈한다.
PROVIDERS = {
    "claude": {
        "name": "Claude", "url": "https://api.anthropic.com/v1/messages", "cred": "NoFrameCat/ClaudeAPI",
        "list": "https://api.anthropic.com/v1/models?limit=100",
        "usage": "claude_usage.json", "default": "claude-sonnet-5-6", "patch": 28, "where": "Anthropic",
        "models": {"claude-fable-5-2": (8.0, 40.0, "Fable 5.2"),
                   "claude-opus-5-6": (4.0, 20.0, "Opus 5.6"),
                   "claude-sonnet-5-6": (2.0, 10.0, "Sonnet 5.6"),
                   "claude-opus-5-5": (4.0, 20.0, "Opus 5.5"),
                   "claude-sonnet-5-5": (2.0, 10.0, "Sonnet 5.5"),
                   "claude-haiku-5-5": (0.10, 0.50, "Haiku 5.5")},
        "old": {"haiku": "claude-haiku-5-5", "sonnet": "claude-sonnet-5-5", "opus": "claude-opus-5-5"},
    },
    "openai": {
        "name": "ChatGPT", "url": "https://api.openai.com/v1/responses", "cred": "NoFrameCat/OpenAIAPI",
        "list": "https://api.openai.com/v1/models",
        "usage": "openai_usage.json", "default": "gpt-6.2-sol", "patch": 32, "where": "OpenAI",
        "models": {"gpt-6.3-astra": (8.0, 40.0, "GPT-6.3 Astra"),
                   "gpt-6.2-sol": (2.0, 10.0, "GPT-6.2 Sol"),
                   "gpt-6.1-terra": (1.0, 5.0, "GPT-6.1 Terra"),
                   "gpt-6-luna": (0.10, 0.50, "GPT-6 Luna")},
        "old": {"luna": "gpt-6-luna", "terra": "gpt-6.1-terra", "sol": "gpt-6.2-sol", "astra": "gpt-6.3-astra"},
    },
}
# AI 기능과 추천 모델 (2026-12-22 정확도 시험 79장면: ①은 약한 흔적까지 문제로 본 Opus 5.6, A·②는 점수가 같고 싼 Sonnet 5.6.
# ChatGPT는 아직 시험하지 않아 추천이 없다 → API 설정에서 고른 모델). size: 한 번에 드는 보통의 (입력, 출력) 토큰. ready: 만들어진 기능만 화면에.
FEATURES = {
    "seam": {"name": "컷 연결 검사 · 다시 고치기", "ready": True, "unit": "한 곳", "claude": "claude-opus-5-6", "size": (9500, 400),
             "tip": "컷 체크리스트로 처리한 자리를 AI가 눈으로 보고, 문제가 있으면 다른 방법으로 최대 2번 다시 고칩니다"},
    "outfit": {"name": "옷 색 추천 · 검사 · 미세 조정", "ready": True, "unit": "한 번", "claude": "claude-opus-5-6", "size": (4500, 450),
               "tip": "'옷 색만 맞추기' 미리보기의 AI 버튼들입니다. 버튼을 누를 때만 정지 화면을 보냅니다"},
    "gen": {"name": "생성 결함 찾기", "ready": True, "unit": "한 컷", "claude": "claude-sonnet-5-6", "size": (11500, 500),
            "tip": "고른 컷이나 전체 컷에서 손·얼굴·사물이 잘못 만들어진 곳을 찾아 때와 자리를 알려 줍니다. 버튼을 누를 때만 정지 화면을 보내고, 자동으로 고치지 않습니다"},
    "order": {"name": "연결 컷 프롬프트 쓰기", "ready": True, "unit": "한 번", "claude": "claude-opus-5-6", "size": (45000, 6000),
              "tip": "두 컷을 견주어 문제를 먼저 찾고, 사전에서 비슷한 예를 골라 프롬프트를 쓰고, 다시 읽어 고칩니다. 버튼을 누를 때만 작은 정지 화면 몇 장과 캐릭터 시트, 붙여 넣은 프롬프트, 적으신 답을 보냅니다"},
    "kind": {"name": "애매한 컷 판단", "ready": False, "unit": "한 곳", "claude": "claude-sonnet-5-6", "size": (3000, 150), "tip": ""},
}
LIST_FILE = "ai_models.json"           # 받은 모델 목록 (키·내용 없음)
LIST_DAY = 86400                       # 하루 지나면 켤 때 다시 받는다
WARN_AT = 0.8                          # 한도의 이만큼 쓰면 미리 알린다
THINK_ROOM = 3000                      # 생각하는 데 쓰는 토큰도 출력 한도에 들어간다 — 답이 잘리지 않게 더 두는 몫
THINK_USUAL = 250                      # 예상 비용에 넣는 보통의 몫
CLAUDE_VERSION = "2026-10-21"
HAIKU_LONG = (100_000, 0.50, 2.50)     # Haiku는 입력이 10만 토큰을 넘으면 값이 달라진다
DEFAULTS = {"on": False, "limit": 5.0, "notice": False}
USE = {"claude": "Claude", "openai": "ChatGPT", "both": "둘 다 (Claude와 ChatGPT)"}


def notice_text(pv):
    w = PROVIDERS[pv]["where"]
    n = PROVIDERS[pv]["name"]
    return (f"{n} API를 켜면 컷 연결을 검사할 때 처리된 구간의 작게 줄인 정지 화면 몇 장과 측정 숫자를 "
            f"{w}로 보냅니다. 옷 색의 AI 버튼과 '생성 결함 찾기'는 버튼을 누를 때만 그 컷의 정지 화면을, '연결 컷 생성'의 AI 버튼은 정지 화면 몇 장, 더 넣으신 장소·소품·동작의 작은 화면, 붙여 넣은 프롬프트와 답을 보냅니다(캐릭터 시트는 보내지 않습니다). 영상 파일·소리·파일 이름·경로는 보내지 않습니다. "
            f"사용한 만큼 {w} 계정에 비용이 들고, 한 달 한도에 닿으면 이 API 기능만 멈춥니다.")


class AIError(Exception):
    """화면에 그대로 보여 줄 쉬운 말."""


class AIOff(AIError):
    pass


class AILimit(AIError):
    pass


# ── 키 보관 (Windows 자격 증명 관리자) ─────────────────────────
class _WinCred:
    def __init__(self, target):
        self.TARGET = target
        import ctypes
        from ctypes import wintypes as wt
        self.ct, self.wt = ctypes, wt

        class FILETIME(ctypes.Structure):
            _fields_ = [("lo", wt.DWORD), ("hi", wt.DWORD)]

        class CREDENTIALW(ctypes.Structure):
            _fields_ = [("Flags", wt.DWORD), ("Type", wt.DWORD), ("TargetName", wt.LPWSTR),
                        ("Comment", wt.LPWSTR), ("LastWritten", FILETIME),
                        ("CredentialBlobSize", wt.DWORD), ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
                        ("Persist", wt.DWORD), ("AttributeCount", wt.DWORD), ("Attributes", ctypes.c_void_p),
                        ("TargetAlias", wt.LPWSTR), ("UserName", wt.LPWSTR)]
        self.CRED = CREDENTIALW
        a = ctypes.WinDLL("advapi32", use_last_error=True)
        self.read_ = a.CredReadW
        self.read_.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.POINTER(ctypes.POINTER(CREDENTIALW))]
        self.read_.restype = wt.BOOL
        self.write_ = a.CredWriteW
        self.write_.argtypes = [ctypes.POINTER(CREDENTIALW), wt.DWORD]
        self.write_.restype = wt.BOOL
        self.del_ = a.CredDeleteW
        self.del_.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD]
        self.del_.restype = wt.BOOL
        self.free_ = a.CredFree
        self.free_.argtypes = [ctypes.c_void_p]
        self.free_.restype = None

    def get(self):
        ct = self.ct
        p = ct.POINTER(self.CRED)()
        if not self.read_(self.TARGET, 1, 0, ct.byref(p)):
            return None
        try:
            c = p.contents
            raw = ct.string_at(c.CredentialBlob, c.CredentialBlobSize)
            return raw.decode("utf-8") or None
        finally:
            self.free_(p)

    def set(self, key):
        ct = self.ct
        blob = key.encode("utf-8")
        buf = (ct.c_ubyte * len(blob)).from_buffer_copy(blob)
        c = self.CRED()
        c.Type = 1                      # CRED_TYPE_GENERIC
        c.TargetName = self.TARGET
        c.UserName = "NoFrameCat"
        c.CredentialBlobSize = len(blob)
        c.CredentialBlob = ct.cast(buf, ct.POINTER(ct.c_ubyte))
        c.Persist = 2                   # CRED_PERSIST_LOCAL_MACHINE: 이 PC의 이 사용자에게만
        if not self.write_(ct.byref(c), 0):
            raise AIError("키를 Windows 자격 증명 관리자에 저장하지 못했습니다.")

    def delete(self):
        self.del_(self.TARGET, 1, 0)


class KeyStore:
    """키를 돌려주는 곳은 Claude.send 하나뿐. 화면에는 '있음/없음'과 끝 4자리만 보여 준다."""

    def __init__(self, backend=None, target="NoFrameCat/ClaudeAPI"):
        self._mem = None
        self._lock = threading.Lock()
        if backend is not None:
            self._pc = backend
        elif os.name == "nt":
            try:
                self._pc = _WinCred(target)
            except Exception:          # noqa: BLE001
                self._pc = None
        else:
            self._pc = None             # Windows가 아니면 메모리에만 (파일에는 절대 쓰지 않음)

    @staticmethod
    def check(key):
        k = (key or "").strip()
        if not k or len(k) < 20 or len(k) > 400 or any(ch.isspace() for ch in k) or not k.isascii():
            raise AIError("키 모양이 맞지 않습니다. 발급받은 키를 그대로 붙여 넣어 주세요.")
        return k

    def set(self, key, remember=True):
        k = self.check(key)
        with self._lock:
            if remember:
                if self._pc is None:
                    raise AIError("이 PC에서는 키를 기억할 수 없습니다. '이 PC에 기억하기'를 끄고 넣어 주세요.")
                self._pc.set(k)
                self._mem = None
            else:
                self._mem = k
                if self._pc is not None:
                    try:
                        self._pc.delete()
                    except Exception:      # noqa: BLE001
                        pass

    def clear(self):
        with self._lock:
            self._mem = None
            if self._pc is not None:
                try:
                    self._pc.delete()
                except Exception:          # noqa: BLE001
                    pass

    def _get(self):
        with self._lock:
            if self._mem:
                return self._mem, "session"
            if self._pc is not None:
                try:
                    k = self._pc.get()
                except Exception:          # noqa: BLE001
                    k = None
                if k:
                    return k, "pc"
            return None, ""

    def where(self):
        k, w = self._get()
        return {"where": w, "tail": k[-4:] if k else ""}

    def can_remember(self):
        return self._pc is not None


# ── 비용 ───────────────────────────────────────────────────
def known_price(pv, model):
    return model in PROVIDERS[pv]["models"]


def price(pv, model, tin, tout):
    ms = PROVIDERS[pv]["models"]
    if model in ms:
        pin, pout = ms[model][:2]
    else:                                    # 가격을 모르는 새 모델: 한도를 넘지 않게 가장 비싼 값으로
        pin, pout = max(m[0] for m in ms.values()), max(m[1] for m in ms.values())
    if model == "claude-haiku-5-5" and tin > HAIKU_LONG[0]:
        pin, pout = HAIKU_LONG[1], HAIKU_LONG[2]
    return (tin * pin + tout * pout) / 1e6


def image_tokens(w, h, patch=28):
    return math.ceil(w / patch) * math.ceil(h / patch)


def make_image(frame, edge=IMG_EDGE, quality=88):
    """BGR 화면 한 장 → (jpeg 바이트, 'image/jpeg', 너비, 높이). 긴 변을 edge로 줄인다."""
    import cv2
    h, w = frame.shape[:2]
    s = min(1.0, edge / max(w, h))
    if s < 1.0:
        frame = cv2.resize(frame, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise AIError("정지 화면을 만들지 못했습니다.")
    return buf.tobytes(), "image/jpeg", frame.shape[1], frame.shape[0]


def parse_json(text):
    """답 글에서 첫 JSON 덩어리를 꺼낸다 (앞뒤 설명이 붙어도)."""
    s = text.find("{")
    while s >= 0:
        depth, q, esc = 0, False, False
        for i in range(s, len(text)):
            ch = text[i]
            if q:
                esc = (ch == "\\") and not esc
                if ch == '"' and not esc:
                    q = False
                continue
            if ch == '"':
                q = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[s:i + 1])
                    except ValueError:
                        break
        s = text.find("{", s + 1)
    raise AIError("AI의 답을 읽지 못했습니다.")


# ── 사용량 (이번 달) ───────────────────────────────────────
class Usage:
    """data 폴더의 claude_usage.json — 달마다 횟수·토큰·추정 비용. 키나 내용은 쓰지 않는다."""

    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()
        self._d = {}
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
                self._d = d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            pass

    @staticmethod
    def month():
        return time.strftime("%Y-%m")

    def now(self):
        with self._lock:
            m = self._d.get(self.month()) or {}
            return {"calls": m.get("calls", 0), "cached": m.get("cached", 0), "in": m.get("in", 0),
                    "out": m.get("out", 0), "usd": round(m.get("usd", 0.0), 4), "fail": m.get("fail", 0)}

    def add(self, **kw):
        with self._lock:
            m = self._d.setdefault(self.month(), {})
            for k, v in kw.items():
                m[k] = m.get(k, 0) + v
            for k in sorted(self._d)[:-12]:          # 1년 치만
                self._d.pop(k, None)
            try:
                tmp = self.path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(self._d, f)
                os.replace(tmp, self.path)
            except OSError:
                pass


# ── 보내기 ─────────────────────────────────────────────────
def _post(pv, body, key, timeout):
    h = {"Content-Type": "application/json", "Authorization": "Bearer " + key}
    if pv == "claude":
        h["anthropic-version"] = CLAUDE_VERSION
    req = urllib.request.Request(PROVIDERS[pv]["url"], data=json.dumps(body).encode("utf-8"), method="POST", headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


# ── 모델 목록 ───────────────────────────────────────────────
_CLAUDE_ID = re.compile(r"^claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?$")
_GPT_ID = re.compile(r"^gpt-(\d+)(?:\.(\d+))?-(luna|terra|sol|astra)$")


def _get_list(pv, key, timeout=20):
    h = {"Authorization": "Bearer " + key}
    if pv == "claude":
        h["anthropic-version"] = CLAUDE_VERSION
    req = urllib.request.Request(PROVIDERS[pv]["list"], headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _line_ver(pv, mid):
    """모델 이름 → (계열, 판 번호) 또는 None (날짜가 붙은 이름·다른 쓰임의 모델은 뺀다)."""
    m = (_CLAUDE_ID if pv == "claude" else _GPT_ID).match(mid or "")
    if not m:
        return None
    if pv == "claude":
        return m.group(1), (int(m.group(2)), int(m.group(3) or 0))
    return m.group(3), (int(m.group(1)), int(m.group(2) or 0))


def read_list(pv, raw):
    """받은 목록 → [{"id", "name", "end"}] 쓸 수 있는 이름만."""
    out = []
    for m in (raw.get("data") or []) if isinstance(raw, dict) else []:
        mid = m.get("id") if isinstance(m, dict) else None
        lv = _line_ver(pv, mid) if isinstance(mid, str) else None
        if not lv or m.get("lifecycle") == "retired":
            continue
        name = m.get("display_name") if pv == "claude" else None
        name = (name or "").replace("Claude ", "")[:40]
        if not name:
            v = f"{lv[1][0]}.{lv[1][1]}" if lv[1][1] else str(lv[1][0])
            name = f"GPT-{v} {lv[0].title()}" if pv == "openai" else f"{lv[0].title()} {v}"
        out.append({"id": mid, "name": name, "end": m.get("lifecycle") == "deprecated"})
    return out


def merge_models(pv, got):
    """가격표에 있는 모델 + 목록에만 있는 새 모델 → [{"id", "name", "price", "known", "end", "gone"}].
    새 모델은 같은 계열의 가격표 판보다 새것이거나 처음 보는 계열일 때만 (옛 모델이 줄줄이 붙지 않게)."""
    ms = PROVIDERS[pv]["models"]
    ids = {m["id"]: m for m in got or []}
    newest = {}
    for mid in ms:
        ln, v = _line_ver(pv, mid)
        newest[ln] = max(newest.get(ln, (0, 0)), v)
    top = max(newest.values())
    fresh = []
    for m in got or []:
        if m["id"] in ms:
            continue
        ln, v = _line_ver(pv, m["id"])
        if v > newest.get(ln, (top[0], -1)):
            fresh.append({"id": m["id"], "name": m["name"], "price": None, "known": False, "end": m["end"], "gone": False})
    out = fresh
    for mid, (pin, pout, name) in ms.items():
        out.append({"id": mid, "name": name, "price": [pin, pout], "known": True,
                    "end": bool(ids.get(mid, {}).get("end")), "gone": bool(got) and mid not in ids})
    return out


def as_parts(text, images=(), parts=None):
    """보낼 내용 → [글 또는 (바이트, mime, 너비, 높이)] (글과 장면을 섞어 순서대로 — 장면마다 이름표를 붙일 때)."""
    if parts is not None:
        return [p for p in parts if p is not None and p != ""]
    return [*images, text]


def build_body(pv, name, parts, max_tokens, system, schema=None):
    """schema: 답을 받을 JSON 모양 (있으면 정해진 형식으로만 답하게 한다)."""
    content = []
    for p in parts:
        if isinstance(p, str):
            content.append({"type": "text", "text": p} if pv == "claude" else {"type": "input_text", "text": p})
            continue
        b, mime, _w, _h = p
        data = base64.b64encode(b).decode("ascii")
        if pv == "claude":
            content.append({"type": "image", "source": {"type": "base64", "media_type": mime, "data": data}})
        else:
            content.append({"type": "input_image", "image_url": f"data:{mime};base64," + data, "detail": "high"})
    if pv == "claude":
        body = {"model": name, "max_tokens": int(max_tokens), "messages": [{"role": "user", "content": content}]}
        if system:
            body["system"] = system
        if schema:
            body["output_config"] = {"format": {"type": "json_schema", "schema": schema}}
        return body
    body = {"model": name, "max_output_tokens": int(max_tokens), "input": [{"role": "user", "content": content}]}
    if system:
        body["instructions"] = system
    if schema:
        body["text"] = {"format": {"type": "json_schema", "name": "answer", "strict": True, "schema": schema}}
    return body


def est_tokens(pv, parts, system=None):
    patch = PROVIDERS[pv]["patch"]
    n = 50 + len(system or "") // 2
    for p in parts:
        n += len(p) // 2 if isinstance(p, str) else image_tokens(p[2], p[3], patch)
    return n


def read_out(pv, out):
    """→ (글, 입력 토큰, 출력 토큰, 끝까지 썼는지)"""
    u = out.get("usage") or {}
    if pv == "claude":
        tin = int(u.get("input_tokens", 0)) + int(u.get("cache_creation_input_tokens", 0) or 0) \
            + int(u.get("cache_read_input_tokens", 0) or 0)
        txt = "".join(b.get("text", "") for b in out.get("content") or [] if b.get("type") == "text")
        return txt, tin, int(u.get("output_tokens", 0)), out.get("stop_reason") != "max_tokens"
    txt = out.get("output_text") or "".join(
        c.get("text", "") for it in out.get("output") or [] if it.get("type") == "message"
        for c in it.get("content") or [] if c.get("type") == "output_text")
    return txt, int(u.get("input_tokens", 0)), int(u.get("output_tokens", 0)), out.get("status") != "incomplete"


def _fail_text(pv, code, etype):
    w = PROVIDERS[pv]["where"]
    if code == 401:
        return "키가 맞지 않습니다. 키를 다시 넣어 주세요."
    if code == 403:
        return "이 키로는 쓸 수 없습니다 (권한 없음)."
    if code == 402 or etype in ("contract_spend_limit_reached", "enforced_spend_limit_reached", "insufficient_quota"):
        return f"{w} 계정의 사용 한도나 결제 문제로 멈췄습니다. {w} 사이트에서 확인해 주세요."
    if code == 413:
        return "보낼 장면이 너무 큽니다."
    if code == 404:
        return "모델을 찾지 못했습니다. 설정에서 다른 모델을 골라 주세요."
    if code == 429:
        return "잠시 요청이 많아 받지 않았습니다. 조금 뒤 다시 합니다."
    if code and code >= 500:
        return f"{w} 쪽이 잠시 응답하지 않습니다."
    return "요청이 받아들여지지 않았습니다" + (f" ({etype})" if etype else "") + "."


STOP_TYPES = ("contract_spend_limit_reached", "enforced_spend_limit_reached", "insufficient_quota")


_LIST_LOCK = threading.Lock()


class AI:
    """API 하나(Claude 또는 ChatGPT)를 부르는 곳. 모든 요청은 net 작업 안에서 send()로 (편집 화면을 붙잡지 않음)."""

    def __init__(self, pv, data_dir, settings, save, cache_dir, log, keys=None, post=None, get_list=None, on_stat=None):
        self.pv, self.P = pv, PROVIDERS[pv]
        self._s = settings                   # editor_settings.json 의 그 API 칸 (dict, 함께 쓰는 것)
        self._save = save
        self._cache_dir = cache_dir          # () → 캐시 폴더
        self._log = log
        self.keys = keys or KeyStore(target=self.P["cred"])
        self.usage = Usage(os.path.join(data_dir, self.P["usage"]))
        self._post = post or (lambda body, key, timeout: _post(pv, body, key, timeout))   # 시험에서 가짜 서버로
        for k, v in DEFAULTS.items():
            self._s.setdefault(k, v)
        self._get_list = get_list or (lambda key: _get_list(pv, key))
        self._on_stat = on_stat              # 상태가 바뀌면 부른다 (화면의 켜짐 표시)
        self._list_path = os.path.join(data_dir, LIST_FILE)
        self._got, self._got_when = self._load_list()
        self._stat = ("", "")                # 마지막으로 확인한 결과: ("ok"|"bad"|"", 이유)
        self._busy = 0
        self._lock = threading.Lock()
        self._plain = set()                  # 정해진 답 형식을 받지 않는 모델 (한 번 거절되면 글로만 묻는다)
        m = self._s.get("model")
        m = self.P["old"].get(m, m)          # 중간본 39·40의 짧은 이름
        ids = {x["id"] for x in self.models()}
        self._s["model"] = m if m in ids else self.P["default"]

    @property
    def name(self):
        return self.P["name"]

    # 모델 목록
    def _load_list(self):
        try:
            with open(self._list_path, encoding="utf-8") as f:
                d = json.load(f).get(self.pv) or {}
            return [m for m in d.get("models") or [] if _line_ver(self.pv, m.get("id"))], float(d.get("when") or 0)
        except (OSError, ValueError, AttributeError, TypeError):
            return [], 0.0

    def models(self):
        return merge_models(self.pv, self._got)

    def model_name(self, mid=None):
        mid = mid or self._s["model"]
        return next((m["name"] for m in self.models() if m["id"] == mid), mid)

    def list_old(self):
        return time.time() - self._got_when > LIST_DAY

    def check(self):
        """연결 확인 겸 모델 목록 받기 (글·장면을 보내지 않아 토큰 비용이 없다). 돌려줌: 새로 생긴 모델 이름들."""
        key, _w = self.keys._get()
        if not key:
            raise AIOff(f"{self.name} API 키가 없습니다.")
        before = {m["id"] for m in self.models()}
        had = bool(self._got)
        try:
            got = read_list(self.pv, self._get_list(key))
        except urllib.error.HTTPError as e:
            self._log.warning("%s 모델 목록: HTTP %s", self.name, e.code)
            t = _fail_text(self.pv, e.code, "")
            self.set_stat("bad", t)
            raise AIError(t) from None
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            self._log.warning("%s 모델 목록: %s", self.name, type(e).__name__)
            self.set_stat("bad", "인터넷에 연결되지 않습니다.")
            raise AIError(f"인터넷 연결이 되지 않아 {self.name}에 연결하지 못했습니다.") from None
        if got:
            self._got, self._got_when = got, time.time()
            try:
                with _LIST_LOCK:
                    try:
                        with open(self._list_path, encoding="utf-8") as f:
                            d = json.load(f)
                    except (OSError, ValueError):
                        d = {}
                    d = d if isinstance(d, dict) else {}
                    d[self.pv] = {"when": self._got_when, "models": got}
                    with open(self._list_path + ".tmp", "w", encoding="utf-8") as f:
                        json.dump(d, f, ensure_ascii=False)
                    os.replace(self._list_path + ".tmp", self._list_path)
            except OSError:
                pass
        self.set_stat("ok", "")
        new = [m["name"] for m in self.models() if m["id"] not in before]
        self._log.info("%s 모델 목록: %d개%s", self.name, len(got), (" · 새 모델 " + ", ".join(new)) if new else "")
        return new if had or new else []

    # 화면에 보일 상태
    def set_stat(self, st, why=""):
        self._stat = (st, why)
        self._tell()

    def _tell(self):
        if self._on_stat:
            try:
                self._on_stat(self.pv)
            except Exception:          # noqa: BLE001  화면 알림이 실패해도 보내기는 계속
                pass

    def stat(self):
        """{"state": off|nokey|limit|bad|send|ok|wait, "text": 짧은 말, "why": 이유}"""
        s = self._s
        if not s["on"]:
            return {"state": "off", "text": "꺼짐", "why": ""}
        if not self.keys.where()["where"]:
            return {"state": "nokey", "text": "키 없음", "why": "키를 넣어야 쓸 수 있습니다."}
        if self.usage.now()["usd"] >= float(s["limit"]):
            return {"state": "limit", "text": "한도 도달", "why": "한 달 한도를 올리면 바로 이어서 쓸 수 있습니다."}
        if self._busy:
            return {"state": "send", "text": "보내는 중", "why": ""}
        st, why = self._stat
        if st == "bad":
            return {"state": "bad", "text": "확인 필요", "why": why}
        return {"state": "ok", "text": "켜짐", "why": ""} if st == "ok" else {"state": "wait", "text": "연결 확인 중", "why": ""}

    # 설정
    def view(self):
        s, k = self._s, self.keys.where()
        u = self.usage.now()
        return {"pv": self.pv, "name": self.name, "on": bool(s["on"]), "model": s["model"], "limit": float(s["limit"]),
                "notice": bool(s["notice"]), "key": k["where"], "tail": k["tail"], "remember_ok": self.keys.can_remember(),
                "models": self.models(), "list_when": self._got_when, "stat": self.stat(), "usage": u,
                "left": round(max(0.0, float(s["limit"]) - u["usd"]), 4), "notice_text": notice_text(self.pv)}

    def set(self, on=None, model=None, limit=None, notice=None):
        s = self._s
        if model is not None:
            if model not in {m["id"] for m in self.models()}:
                raise AIError("알 수 없는 모델입니다.")
            s["model"] = model
        if limit is not None:
            v = float(limit)
            if not (0 <= v <= LIMIT_MAX):
                raise AIError(f"한 달 한도는 0~{LIMIT_MAX:.0f}달러 사이로 넣어 주세요.")
            if round(v, 2) > float(s["limit"]):
                s.pop("warned", None)            # 한도를 올리면 80% 알림도 새로
            s["limit"] = round(v, 2)
        if notice is not None:
            s["notice"] = bool(notice)
        if on is not None:
            if on and not s["notice"]:
                raise AIError("처음 켤 때는 보내는 내용 안내를 먼저 확인해 주세요.")
            s["on"] = bool(on)
        self._save()
        self._tell()

    def near_limit(self):
        """한도의 80%를 처음 넘은 때 한 번만 True (한 달에 한 번, 한도를 올리면 다시)."""
        lim, m = float(self._s["limit"]), Usage.month()
        if lim <= 0 or self._s.get("warned") == m or self.usage.now()["usd"] < lim * WARN_AT:
            return False
        with self._lock:
            if self._s.get("warned") == m:
                return False
            self._s["warned"] = m
        self._save()
        return True

    def ready(self, need_on=True):
        """지금 보낼 수 있으면 None, 아니면 이유."""
        if need_on and not self._s["on"]:
            return f"{self.name} API가 꺼져 있습니다."
        if not self.keys.where()["where"]:
            return f"{self.name} API 키가 없습니다."
        if self.usage.now()["usd"] >= float(self._s["limit"]):
            return f"{self.name} API의 이번 달 사용 한도에 닿았습니다."
        return None

    # 보내기
    def _cache_path(self, h):
        d = os.path.join(self._cache_dir(), "ai")
        return d, os.path.join(d, h + ".json")

    def send(self, task, text="", images=(), max_tokens=800, system=None, ctx=None, use_cache=True, need_on=True,
             parts=None, schema=None, model=None):
        """images: [(바이트, mime, 너비, 높이)] (또는 parts: 글과 장면을 순서대로). schema: 답 형식 (JSON).
        model: 이번만 다른 모델로 (정확도 시험). 돌려줌: {"who", "text", "usd", "cached", "model"}.
        실패하면 AIError(쉬운 말). 키·장면 내용은 기록에 남기지 않는다."""
        why = self.ready(need_on)
        if why:
            raise (AILimit if "한도" in why else AIOff)(why)
        model = model or self._s["model"]
        max_tokens = self._out_cap(max_tokens)
        if model in self._plain:
            schema = None
        parts = as_parts(text, images, parts)
        n_img = sum(1 for p in parts if not isinstance(p, str))
        body = build_body(self.pv, model, parts, max_tokens, system, schema)
        h = hashlib.md5((self.pv + json.dumps(body, sort_keys=True)).encode("utf-8")).hexdigest()
        cdir, cpath = self._cache_path(h)
        if use_cache:
            try:
                with open(cpath, encoding="utf-8") as f:
                    got = json.load(f)
                self.usage.add(cached=1)
                self._log.info("%s %s: 기억해 둔 답 사용", self.name, task)
                return {**got, "usd": 0.0, "cached": True}
            except (OSError, ValueError):
                pass
        est = price(self.pv, model, est_tokens(self.pv, parts, system), max_tokens)
        left = float(self._s["limit"]) - self.usage.now()["usd"]
        if est > left:
            raise AILimit(f"{self.name} API의 이번 달 사용 한도 안에서 보낼 수 없습니다 (남은 한도보다 비쌈).")
        key, _w = self.keys._get()
        if not key:
            raise AIOff(f"{self.name} API 키가 없습니다.")
        t0 = time.time()
        self._mark(1)
        try:
            out = self._try(task, body, key, model, ctx)
        finally:
            self._mark(-1)
        txt, tin, tout, whole = read_out(self.pv, out)
        usd = price(self.pv, model, tin, tout)
        self.usage.add(calls=1, **{"in": tin, "out": tout, "usd": usd})
        self.set_stat("ok")
        self._log.info("%s %s: %s 장 %d · 입력 %d 출력 %d 토큰 · 약 $%.4f · %.1f초",
                       self.name, task, model, n_img, tin, tout, usd, time.time() - t0)
        got = {"who": self.pv, "text": txt, "model": model, "whole": whole, "cost": usd}
        if use_cache and whole and txt:
            try:
                os.makedirs(cdir, exist_ok=True)
                tmp = f"{cpath}.{threading.get_ident()}.tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(got, f, ensure_ascii=False)
                os.replace(tmp, cpath)
            except OSError:
                pass
        return {**got, "usd": usd, "cached": False}

    def _mark(self, d):
        """보내는 중 표시 (여러 요청이 함께 나가도 한 번만 바뀐다)."""
        with self._lock:
            was = self._busy > 0
            self._busy += d
            now = self._busy > 0
        if was != now:
            self._tell()

    def _try(self, task, body, key, model, ctx):
        i = 0
        while True:
            if ctx is not None:
                ctx.check()
            try:
                return self._post(body, key, TIMEOUT)
            except urllib.error.HTTPError as e:
                etype, msg, wait = "", "", None
                try:
                    err = json.loads(e.read().decode("utf-8")).get("error") or {}
                    etype = "insufficient_quota" if err.get("code") == "insufficient_quota" else (err.get("type") or "")
                    msg = str(err.get("message") or "")[:200]
                    if e.code == 400 and "credit balance" in msg.lower():
                        etype = "insufficient_quota"         # 남은 금액 없음: 400으로 온다
                except Exception:          # noqa: BLE001
                    pass
                try:
                    wait = float(e.headers.get("retry-after") or "")
                except (TypeError, ValueError, AttributeError):
                    wait = None
                self._log.warning("%s %s: HTTP %s %s %s", self.name, task, e.code, etype, msg if e.code == 400 else "")
                if e.code == 400 and etype not in STOP_TYPES and ("output_config" in body or "text" in body):
                    body.pop("output_config", None)      # 답 형식을 받지 않는 모델: 글로만 다시 묻는다
                    body.pop("text", None)
                    self._plain.add(model)
                    continue
                again = e.code in (429, 500, 502, 503, 504, 529) and etype not in STOP_TYPES
                if not again or i >= len(RETRY):
                    self.usage.add(fail=1)
                    t = _fail_text(self.pv, e.code, etype)
                    if e.code in (401, 402, 403) or etype in STOP_TYPES:
                        self.set_stat("bad", t)
                    raise AIError(t) from None
                self._sleep(min(RETRY_AFTER_MAX, wait) if wait else RETRY[i], ctx)
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                self._log.warning("%s %s: 연결 실패 %s", self.name, task, type(e).__name__)
                if i >= len(RETRY):
                    self.usage.add(fail=1)
                    self.set_stat("bad", "인터넷에 연결되지 않습니다.")
                    raise AIError(f"인터넷 연결이 되지 않아 {self.name}에게 보내지 못했습니다.") from None
                self._sleep(RETRY[i], ctx)
            i += 1

    @staticmethod
    def _out_cap(n):
        """답 길이 한도. 생각하는 데 쓰는 토큰도 출력에 들어가므로 넉넉히 (모자라면 답이 잘려 읽지 못함)."""
        return int(n) + THINK_ROOM

    def estimate(self, parts, out_tokens=250, system=None, model=None):
        """화면에 보일 예상 비용 (달러): 보통의 답 길이 + 생각하는 몫."""
        return price(self.pv, model or self._s["model"], est_tokens(self.pv, parts, system), out_tokens + THINK_USUAL)

    @staticmethod
    def _sleep(sec, ctx):
        end = time.time() + sec
        while time.time() < end:
            if ctx is not None:
                ctx.check()
            time.sleep(0.2)

    def test(self, ctx=None):
        """연결 확인: 아주 짧은 글 하나 (비용 거의 없음, 기억해 둔 답 안 씀)."""
        return self.send("연결 확인", "Reply with exactly: OK", max_tokens=16, ctx=ctx, use_cache=False, need_on=False)


def ask(ais, use, task, text="", images=(), max_tokens=800, system=None, ctx=None, parts=None, use_cache=True,
        schema=None, models=None):
    """기능 ①~④가 부르는 한 곳. use: claude | openai | both.
    models: {pv: 이번에 쓸 모델} (기능별 모델).
    돌려줌: 받은 답 목록 [{who, text, …}] (둘 다일 때 한쪽이 안 되면 다른 쪽 답만, 이유는 'skip'에).
    아무 쪽도 못 보내면 AIError. 멈춤(취소)은 그대로 위로 올린다."""
    want = ["claude", "openai"] if use == "both" else [use]
    res, skip, errs, stop = [], [], [], []

    def one(pv):
        try:
            res.append(ais[pv].send(task, text, images, max_tokens, system, ctx, use_cache=use_cache, parts=parts, schema=schema,
                                    model=(models or {}).get(pv)))
        except AIError as e:
            (skip if isinstance(e, (AIOff, AILimit)) else errs).append((pv, str(e)))
        except BaseException as e:      # noqa: BLE001  취소 등 — 스레드 밖으로 넘긴다
            stop.append(e)
    if len(want) == 1:
        one(want[0])
    else:                                    # 둘 다: 같이 보내 기다리는 시간을 늘리지 않는다
        th = [threading.Thread(target=one, args=(pv,), daemon=True) for pv in want]
        for t in th:
            t.start()
        for t in th:
            while t.is_alive():
                t.join(0.2)
                if ctx is not None:
                    ctx.check()
    if stop:
        raise stop[0]
    if not res:
        why = (errs or skip or [("", "AI를 쓸 수 없습니다.")])[0][1]
        raise AIError(why)
    order = {"claude": 0, "openai": 1}
    res.sort(key=lambda r: order.get(r["who"], 9))
    for r in res:
        r["skip"] = [f"{PROVIDERS[pv]['name']}: {t}" for pv, t in skip + errs]
    return res
