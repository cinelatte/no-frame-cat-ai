"""Claude API 기반 (중간본 39).

지키는 것
- 키는 Windows 자격 증명 관리자에만 둔다 ('이 PC에 기억하기'를 끄면 프로그램을 켜 둔 동안 메모리에만).
  프로젝트·설정·기록 파일에는 키를 절대 쓰지 않는다. 기록에는 상태 번호와 크기만 남긴다.
- 보내는 것은 작게 줄인 정지 화면과 측정 숫자·짧은 글뿐 (영상·소리·파일 이름·경로는 보내지 않는다).
- 'Claude API 사용'을 끄면 아무것도 보내지 않는다. 한 달 한도에 닿으면 API 기능만 멈춘다.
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
import threading
import time
import urllib.error
import urllib.request

API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2026-10-21"
TIMEOUT = 90                 # 초: 한 번 요청을 기다리는 시간
RETRY = (3, 8)               # 잠깐 실패(과부하·연결 끊김)일 때 다시 보내기 전 기다리는 시간 (초)
RETRY_AFTER_MAX = 20

# 모델: (API 이름, 입력 $/백만 토큰, 출력 $/백만 토큰) — 2026-12 platform.claude.com 가격표
MODELS = {
    "haiku": ("claude-haiku-5-5", 0.10, 0.50),
    "sonnet": ("claude-sonnet-5-5", 2.0, 10.0),
    "opus": ("claude-opus-5-5", 4.0, 20.0),
}
MODEL_NAME = {"haiku": "Haiku 5.5 (가장 쌈)", "sonnet": "Sonnet 5.5 (기본)", "opus": "Opus 5.5 (가장 정확·비쌈)"}
HAIKU_LONG = (100_000, 0.50, 2.50)     # Haiku는 입력이 10만 토큰을 넘으면 값이 달라진다
DEFAULTS = {"on": False, "model": "sonnet", "limit": 5.0, "notice": False}
LIMIT_MAX = 1000.0
IMG_EDGE = 1024              # 보내는 정지 화면의 긴 변 (px) — 작게 줄여 비용을 낮춘다
NOTICE = ("Claude API를 켜면 컷 연결을 검사할 때 처리된 구간의 작게 줄인 정지 화면 몇 장과 측정 숫자를 "
          "Anthropic으로 보냅니다. 영상 파일·소리·파일 이름·경로는 보내지 않습니다. "
          "사용한 만큼 Anthropic 계정에 비용이 들고, 한 달 한도에 닿으면 API 기능만 멈춥니다.")


class ClaudeError(Exception):
    """화면에 그대로 보여 줄 쉬운 말."""


class ClaudeOff(ClaudeError):
    pass


class ClaudeLimit(ClaudeError):
    pass


# ── 키 보관 (Windows 자격 증명 관리자) ─────────────────────────
class _WinCred:
    TARGET = "NoFrameCat/ClaudeAPI"

    def __init__(self):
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
            raise ClaudeError("키를 Windows 자격 증명 관리자에 저장하지 못했습니다.")

    def delete(self):
        self.del_(self.TARGET, 1, 0)


class KeyStore:
    """키를 돌려주는 곳은 Claude.send 하나뿐. 화면에는 '있음/없음'과 끝 4자리만 보여 준다."""

    def __init__(self, backend=None):
        self._mem = None
        self._lock = threading.Lock()
        if backend is not None:
            self._pc = backend
        elif os.name == "nt":
            try:
                self._pc = _WinCred()
            except Exception:          # noqa: BLE001
                self._pc = None
        else:
            self._pc = None             # Windows가 아니면 메모리에만 (파일에는 절대 쓰지 않음)

    @staticmethod
    def check(key):
        k = (key or "").strip()
        if not k or len(k) < 20 or len(k) > 400 or any(ch.isspace() for ch in k) or not k.isascii():
            raise ClaudeError("키 모양이 맞지 않습니다. Anthropic 콘솔에서 복사한 키를 그대로 붙여 넣어 주세요.")
        return k

    def set(self, key, remember=True):
        k = self.check(key)
        with self._lock:
            if remember:
                if self._pc is None:
                    raise ClaudeError("이 PC에서는 키를 기억할 수 없습니다. '이 PC에 기억하기'를 끄고 넣어 주세요.")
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
def price(model, tin, tout):
    name, pin, pout = MODELS[model]
    if model == "haiku" and tin > HAIKU_LONG[0]:
        pin, pout = HAIKU_LONG[1], HAIKU_LONG[2]
    return (tin * pin + tout * pout) / 1e6


def image_tokens(w, h):
    return math.ceil(w / 28) * math.ceil(h / 28)


def make_image(frame, edge=IMG_EDGE, quality=88):
    """BGR 화면 한 장 → (jpeg 바이트, 'image/jpeg', 너비, 높이). 긴 변을 edge로 줄인다."""
    import cv2
    h, w = frame.shape[:2]
    s = min(1.0, edge / max(w, h))
    if s < 1.0:
        frame = cv2.resize(frame, (max(1, round(w * s)), max(1, round(h * s))), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise ClaudeError("정지 화면을 만들지 못했습니다.")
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
    raise ClaudeError("Claude의 답을 읽지 못했습니다.")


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
def _post(body, key, timeout):
    req = urllib.request.Request(API_URL, data=json.dumps(body).encode("utf-8"), method="POST", headers={
        "Content-Type": "application/json", "anthropic-version": API_VERSION,
        "Authorization": "Bearer " + key})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _fail_text(code, etype, msg):
    if code == 401:
        return "키가 맞지 않습니다. 키를 다시 넣어 주세요."
    if code == 403:
        return "이 키로는 쓸 수 없습니다 (권한 없음)."
    if code == 402 or etype in ("contract_spend_limit_reached", "enforced_spend_limit_reached"):
        return "Anthropic 계정의 사용 한도나 결제 문제로 멈췄습니다. Anthropic 콘솔에서 확인해 주세요."
    if code == 413:
        return "보낼 장면이 너무 큽니다."
    if code == 404:
        return "모델을 찾지 못했습니다. 설정에서 다른 모델을 골라 주세요."
    if code == 429:
        return "잠시 요청이 많아 받지 않았습니다. 조금 뒤 다시 합니다."
    if code and code >= 500:
        return "Anthropic 쪽이 잠시 응답하지 않습니다."
    return "요청이 받아들여지지 않았습니다" + (f" ({etype})" if etype else "") + "."


class Claude:
    """API를 부르는 한 곳. 모든 요청은 net 작업 안에서 send()로 보낸다 (편집 화면을 붙잡지 않음)."""

    def __init__(self, data_dir, settings, save, cache_dir, log, keys=None, post=None):
        self._s = settings                   # editor_settings.json 의 "claude" 칸 (dict, 함께 쓰는 것)
        self._save = save
        self._cache_dir = cache_dir          # () → 캐시 폴더
        self._log = log
        self.keys = keys or KeyStore()
        self.usage = Usage(os.path.join(data_dir, "claude_usage.json"))
        self._post = post or _post           # 시험에서 가짜 서버로 바꾼다
        self._lock = threading.Lock()
        for k, v in DEFAULTS.items():
            self._s.setdefault(k, v)

    # 설정
    def view(self):
        s, k = self._s, self.keys.where()
        u = self.usage.now()
        return {"on": bool(s["on"]), "model": s["model"], "limit": float(s["limit"]), "notice": bool(s["notice"]),
                "key": k["where"], "tail": k["tail"], "remember_ok": self.keys.can_remember(),
                "models": [[m, MODEL_NAME[m]] for m in MODELS], "usage": u,
                "left": round(max(0.0, float(s["limit"]) - u["usd"]), 4), "notice_text": NOTICE}

    def set(self, on=None, model=None, limit=None, notice=None):
        s = self._s
        if model is not None:
            if model not in MODELS:
                raise ClaudeError("알 수 없는 모델입니다.")
            s["model"] = model
        if limit is not None:
            v = float(limit)
            if not (0 <= v <= LIMIT_MAX):
                raise ClaudeError(f"한 달 한도는 0~{LIMIT_MAX:.0f}달러 사이로 넣어 주세요.")
            s["limit"] = round(v, 2)
        if notice is not None:
            s["notice"] = bool(notice)
        if on is not None:
            if on and not s["notice"]:
                raise ClaudeError("처음 켤 때는 보내는 내용 안내를 먼저 확인해 주세요.")
            s["on"] = bool(on)
        self._save()

    def ready(self, need_on=True):
        """지금 보낼 수 있으면 None, 아니면 이유."""
        if need_on and not self._s["on"]:
            return "Claude API가 꺼져 있습니다."
        if not self.keys.where()["where"]:
            return "Claude API 키가 없습니다."
        if self.usage.now()["usd"] >= float(self._s["limit"]):
            return "이번 달 사용 한도에 닿았습니다."
        return None

    # 보내기
    def _cache_path(self, h):
        d = os.path.join(self._cache_dir(), "claude")
        return d, os.path.join(d, h + ".json")

    def send(self, task, text, images=(), max_tokens=800, system=None, ctx=None, use_cache=True, need_on=True):
        """images: [(바이트, mime, 너비, 높이)]. 돌려줌: {"text", "usd", "cached", "model"}.
        실패하면 ClaudeError(쉬운 말). 키·장면 내용은 기록에 남기지 않는다."""
        why = self.ready(need_on)
        if why:
            raise (ClaudeLimit if "한도" in why else ClaudeOff)(why)
        model = self._s["model"]
        name = MODELS[model][0]
        content = [{"type": "image", "source": {"type": "base64", "media_type": mime,
                                                  "data": base64.b64encode(b).decode("ascii")}}
                   for b, mime, _w, _h in images]
        content.append({"type": "text", "text": text})
        body = {"model": name, "max_tokens": int(max_tokens), "messages": [{"role": "user", "content": content}]}
        if system:
            body["system"] = system
        h = hashlib.md5(json.dumps(body, sort_keys=True).encode("utf-8")).hexdigest()
        cdir, cpath = self._cache_path(h)
        if use_cache:
            try:
                with open(cpath, encoding="utf-8") as f:
                    got = json.load(f)
                self.usage.add(cached=1)
                self._log.info("Claude %s: 기억해 둔 답 사용", task)
                return {**got, "usd": 0.0, "cached": True}
            except (OSError, ValueError):
                pass
        est_in = sum(image_tokens(w, hh) for _b, _m, w, hh in images) + len(text) // 2 + len(system or "") // 2 + 50
        est = price(model, est_in, max_tokens)
        left = float(self._s["limit"]) - self.usage.now()["usd"]
        if est > left:
            raise ClaudeLimit("이번 달 사용 한도 안에서 보낼 수 없습니다 (남은 한도보다 비쌈).")
        key, _w = self.keys._get()
        if not key:
            raise ClaudeOff("Claude API 키가 없습니다.")
        t0 = time.time()
        out = None
        for i in range(len(RETRY) + 1):
            if ctx is not None:
                ctx.check()
            try:
                out = self._post(body, key, TIMEOUT)
                break
            except urllib.error.HTTPError as e:
                etype, wait = "", None
                try:
                    etype = (json.loads(e.read().decode("utf-8")).get("error") or {}).get("type", "")
                except Exception:          # noqa: BLE001
                    pass
                try:
                    wait = float(e.headers.get("retry-after") or "")
                except (TypeError, ValueError, AttributeError):
                    wait = None
                self._log.warning("Claude %s: HTTP %s %s", task, e.code, etype)
                again = e.code in (429, 500, 502, 503, 504, 529) and etype not in (
                    "contract_spend_limit_reached", "enforced_spend_limit_reached")
                if not again or i == len(RETRY):
                    self.usage.add(fail=1)
                    raise ClaudeError(_fail_text(e.code, etype, "")) from None
                self._sleep(min(RETRY_AFTER_MAX, wait) if wait else RETRY[i], ctx)
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                self._log.warning("Claude %s: 연결 실패 %s", task, type(e).__name__)
                if i == len(RETRY):
                    self.usage.add(fail=1)
                    raise ClaudeError("인터넷 연결이 되지 않아 Claude에게 보내지 못했습니다.") from None
                self._sleep(RETRY[i], ctx)
        u = out.get("usage") or {}
        tin = int(u.get("input_tokens", 0)) + int(u.get("cache_creation_input_tokens", 0) or 0) \
            + int(u.get("cache_read_input_tokens", 0) or 0)
        tout = int(u.get("output_tokens", 0))
        usd = price(model, tin, tout)
        self.usage.add(calls=1, **{"in": tin, "out": tout, "usd": usd})
        txt = "".join(b.get("text", "") for b in out.get("content") or [] if b.get("type") == "text")
        self._log.info("Claude %s: %s 장 %d · 입력 %d 출력 %d 토큰 · 약 $%.4f · %.1f초",
                       task, model, len(images), tin, tout, usd, time.time() - t0)
        got = {"text": txt, "model": model, "stop": out.get("stop_reason", "")}
        if use_cache and out.get("stop_reason") != "max_tokens":
            try:
                os.makedirs(cdir, exist_ok=True)
                with open(cpath + ".tmp", "w", encoding="utf-8") as f:
                    json.dump(got, f, ensure_ascii=False)
                os.replace(cpath + ".tmp", cpath)
            except OSError:
                pass
        return {**got, "usd": usd, "cached": False}

    @staticmethod
    def _sleep(sec, ctx):
        end = time.time() + sec
        while time.time() < end:
            if ctx is not None:
                ctx.check()
            time.sleep(0.2)

    def test(self, ctx=None):
        """연결 확인: 아주 짧은 글 하나 (비용 거의 없음, 기억해 둔 답 안 씀)."""
        r = self.send("연결 확인", "Reply with exactly: OK", max_tokens=5, ctx=ctx, use_cache=False, need_on=False)
        return r
