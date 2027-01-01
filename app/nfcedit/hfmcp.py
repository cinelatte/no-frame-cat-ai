"""Higgsfield 공식 연결(MCP)로 오래된 생성 기록의 목록을 읽는다 (중간본 60-3). 크레딧은 들지 않는다.

공식 CLI의 `generate list`는 최근 것만 주고 다음 쪽이 없다. 공식 연결은 날짜로 거슬러 올라갈 수 있다. 목록만 여기서 받고, 프롬프트 전문은 CLI의 `generate get`으로 연다.
- 로그인은 사용자의 브라우저에서 (OAuth, PKCE). 이 PC(127.0.0.1)로만 돌아온다. 비밀번호는 프로그램을 거치지 않는다.
- 오래 쓰는 표(refresh token)는 Windows 자격 증명 관리자에만, 짧은 표(access token)는 메모리에만 둔다. 기록(editor.log)이나 파일에 적지 않는다.
- 부르는 도구는 목록 보기 하나뿐이다 (TOOL). 만들거나 지우는 도구는 부르지 않는다.
"""
from __future__ import annotations

import base64
import csv
import hashlib
import http.server
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

from .hfcli import UUID, HfError, _walk, good_url

URL = "https://mcp.higgsfield.ai/mcp"
AUTH = "https://higgsfield.ai/_clerk/oauth"
SCOPE = "openid email offline_access"
TOOL = "show_generations"
PORTS = (53682, 53683, 53684)        # 등록한 주소와 같아야 하므로 정해 둔다
WAIT = 300                           # 브라우저에서 로그인을 기다리는 시간(초)
PAGE = 100
UA = "NoFrameCat"


def _base():
    """(연결 주소, 로그인 주소). 시험에서는 가짜 서버."""
    dev = os.environ.get("NFC_HF_MCP") if os.environ.get("NFC_HF_CLI") else None
    return (dev + "/mcp", dev + "/oauth") if dev else (URL, AUTH)


class _Mem:
    v = None

    def get(self):
        return self.v

    def set(self, v):
        self.v = v

    def delete(self):
        self.v = None


def _box():
    if os.name == "nt" and not os.environ.get("NFC_HF_MCP"):
        try:
            from .aiapi import _WinCred
            return _WinCred("NoFrameCat/HiggsfieldHistory")
        except Exception:              # noqa: BLE001
            pass
    return _Mem()                      # Windows가 아니면 메모리에만


def _http(url, data=None, head=None, timeout=40):
    """→ (상태, 머리말, 본문)"""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data, headers={"User-Agent": UA, "Accept": "application/json", **(head or {})}), timeout=timeout) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()
    except (OSError, ValueError) as e:
        raise HfError("인터넷 연결을 확인해 주세요. Higgsfield에 닿지 못했습니다", "net") from e


def _json(raw):
    try:
        d = json.loads(raw)
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


PAGE_HTML = """<!doctype html><meta charset="utf-8"><title>NO FRAME CAT</title><body style="background:#17181c;color:#eee;font:16px/1.7 'Malgun Gothic',sans-serif;display:grid;place-items:center;height:95vh;text-align:center"><div><h2>{}</h2><p>{}</p></div>"""


class Link:
    """로그인과 목록 보기."""

    def __init__(self, log=None, box=None):
        self.log, self.box = log, box or _box()
        self.token, self.until, self.sid, self.n = "", 0.0, "", 0
        self.lock, self._stop = threading.Lock(), False

    # ── 보관 ──
    def _kept(self):
        try:
            return _json(self.box.get() or "{}")
        except Exception:              # noqa: BLE001
            return {}

    def on(self):
        return bool(self._kept().get("r")) or bool(self.token) and time.time() < self.until

    def logout(self):
        r = self._kept()
        self.token, self.sid = "", ""
        self.box.delete()
        if r.get("r"):
            try:
                self._form("/token/revoke", {"token": r["r"], "client_id": r["c"]})
            except HfError:
                pass

    def _form(self, path, data):
        st, _h, raw = _http(_base()[1] + path, urllib.parse.urlencode(data).encode(), {"Content-Type": "application/x-www-form-urlencoded"})
        return st, _json(raw)

    def _keep(self, client, d):
        self.token, self.until = d["access_token"], time.time() + float(d.get("expires_in") or 600) - 60
        r = d.get("refresh_token")
        if r:
            self.box.set(json.dumps({"c": client, "r": r}))

    # ── 로그인 ──
    def stop(self):
        self._stop = True

    def login(self, opener=None):
        """브라우저를 열고 돌아오기를 기다린다. 오래 걸리므로 뒤에서 부른다."""
        self._stop, got, state = False, {}, secrets.token_urlsafe(24)

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):          # noqa: N802
                q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(self.path).query))
                mine = self.path.startswith("/callback") and secrets.compare_digest(q.get("state", ""), state)
                if mine:
                    got.update(q)
                ok = mine and "code" in q
                body = PAGE_HTML.format(*(("로그인했습니다", "이 창을 닫고 NO FRAME CAT으로 돌아가시면 이어서 찾습니다.") if ok else ("로그인하지 못했습니다", "NO FRAME CAT에서 다시 눌러 주세요."))).encode()
                self.send_response(200 if mine else 404)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):  # 주소에 로그인 표가 들어 있으므로 적지 않는다
                pass
        srv = None
        for p in PORTS:
            try:
                srv = _Server(("127.0.0.1", p), H)
                break
            except OSError:
                continue
        if not srv:
            raise HfError("로그인 결과를 받을 자리를 열지 못했습니다. PC를 다시 켠 뒤 눌러 주세요", "bad")
        try:
            back = f"http://127.0.0.1:{srv.server_address[1]}/callback"
            client = self._kept().get("c") or self._register()
            ver = secrets.token_urlsafe(48)
            ch = base64.urlsafe_b64encode(hashlib.sha256(ver.encode()).digest()).rstrip(b"=").decode()
            url = _base()[1] + "/authorize?" + urllib.parse.urlencode({"response_type": "code", "client_id": client, "redirect_uri": back, "scope": SCOPE, "state": state, "code_challenge": ch, "code_challenge_method": "S256", "resource": _base()[0]})
            (opener or webbrowser.open)(url)
            srv.timeout, end = .5, time.time() + WAIT
            while not got and time.time() < end and not self._stop:
                srv.handle_request()
        finally:
            srv.server_close()
        if self._stop:
            raise HfError("로그인을 멈췄습니다", "stop")
        if "code" not in got:
            if self.log:
                self.log.info("공식 연결 로그인: 돌아온 결과 %s", got.get("error") or "없음(시간 지남)")
            self.box.delete()                                       # 등록해 둔 것이 지워졌을 수도 있으므로 다음에는 처음부터
            raise HfError("Higgsfield 로그인이 끝나지 않았습니다. 다시 눌러 주세요", "login")
        st, d = self._form("/token", {"grant_type": "authorization_code", "code": got["code"], "redirect_uri": back, "client_id": client, "code_verifier": ver, "resource": _base()[0]})
        if st >= 300 or not d.get("access_token"):
            if self.log:
                self.log.warning("공식 연결 로그인: 표를 받지 못함 %s %s", st, d.get("error"))
            self.box.delete()
            raise HfError("Higgsfield가 로그인을 받아 주지 않았습니다", "login")
        self._keep(client, d)
        self.sid = ""
        if self.log:
            self.log.info("공식 연결 로그인: 됨 · 다음에도 이어 쓰기 %s", "됨" if self.on() else "안 됨(다시 로그인 필요)")

    def _register(self):
        """이 프로그램을 Higgsfield 로그인에 알린다 (공개 프로그램: 비밀 열쇠 없음)."""
        st, _h, raw = _http(_base()[1] + "/register", json.dumps({"client_name": "NO FRAME CAT", "redirect_uris": [f"http://127.0.0.1:{p}/callback" for p in PORTS], "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"],
                                                                "token_endpoint_auth_method": "none", "scope": SCOPE}).encode(), {"Content-Type": "application/json"})
        d = _json(raw)
        if st >= 300 or not d.get("client_id"):
            if self.log:
                self.log.warning("공식 연결: 프로그램 등록이 거절됨 %s %s %s", st, d.get("error"), str(d.get("error_description"))[:200])
            raise HfError("Higgsfield가 이 프로그램의 로그인을 받아 주지 않았습니다", "refused")
        return d["client_id"]

    def _access(self):
        with self.lock:
            if self.token and time.time() < self.until:
                return self.token
            k = self._kept()
            if not k.get("r"):
                if self.token:          # 이어 쓰는 표를 받지 못한 로그인: 켜 둔 동안만
                    self.token = ""
                raise HfError("오래된 기록을 보려면 Higgsfield에 로그인해 주세요", "login")
            st, d = self._form("/token", {"grant_type": "refresh_token", "refresh_token": k["r"], "client_id": k["c"], "resource": _base()[0]})
            if st >= 500:
                raise HfError("Higgsfield가 잠시 대답하지 않습니다", "busy")
            if st >= 300 or not d.get("access_token"):
                self.box.delete() if d.get("error") == "invalid_client" else self.box.set(json.dumps({"c": k["c"]}))
                raise HfError("Higgsfield 로그인이 풀렸습니다. 다시 로그인해 주세요", "login")
            self._keep(k["c"], d)
            return self.token

    # ── 부르기 ──
    def _post(self, body, again=True):
        h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", "Authorization": "Bearer " + self._access(), "MCP-Protocol-Version": "2025-06-18"}
        if self.sid:
            h["Mcp-Session-Id"] = self.sid
        st, head, raw = _http(_base()[0], json.dumps(body).encode(), h, 90)
        if st == 401:
            self.token = ""
            if again:
                return self._post(body, False)
            raise HfError("Higgsfield가 이 로그인으로 기록을 보여 주지 않습니다", "login")
        if st == 404 and self.sid:
            self.sid = ""
            raise _Gone()
        if st == 429 or st >= 500:
            raise HfError("Higgsfield가 잠시 대답하지 않습니다. 조금 뒤에 다시 눌러 주세요", "busy")
        if st >= 300:
            if self.log:
                self.log.warning("공식 연결: 거절됨 %s %s", st, raw[:200])
            raise HfError("Higgsfield가 기록 보기를 받아 주지 않았습니다")
        self.sid = head.get("Mcp-Session-Id") or self.sid
        return _answer(raw.decode("utf-8", "replace"), body.get("id"))

    def _ready(self):
        if self.sid or self.n:
            return
        self.n = 1
        self._post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "NO FRAME CAT", "version": "1"}}})
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def page(self, before):
        """before(시각)보다 앞에 만든 영상들, 새것부터 → (기록들, 다음 시각 또는 None)."""
        for k in range(2):
            try:
                self._ready()
                self.n += 1
                d = self._post({"jsonrpc": "2.0", "id": self.n, "method": "tools/call", "params": {"name": TOOL, "arguments": {"type": "video", "size": PAGE, "cursor": before}}})
                break
            except _Gone:
                self.n = 0
                if k:
                    raise HfError("Higgsfield 연결이 끊겼습니다. 다시 눌러 주세요", "busy") from None
            except HfError:
                if not self.sid:
                    self.n = 0
                raise
        if d.get("error") or (d.get("result") or {}).get("isError"):
            if self.log:
                self.log.warning("공식 연결: 목록을 받지 못함 %s", json.dumps(d, ensure_ascii=False)[:300])
            raise HfError("Higgsfield가 기록 목록을 주지 않았습니다")
        rows, nxt, say = read(d.get("result") or {})
        if self.log and not rows:
            self.log.info("공식 연결: 빈 목록 · 모양 %s", say)
        return rows, nxt


class _Server(http.server.HTTPServer):
    allow_reuse_address = os.name != "nt"                           # Windows에서는 켜면 남의 자리를 함께 쓰게 된다


class _Gone(Exception):
    """연결 번호가 만료됨."""


def _answer(text, rid):
    """JSON 하나이거나 이벤트 흐름(SSE) → 내 물음의 답."""
    if text.lstrip().startswith("{"):
        return _json(text)
    for part in re.split(r"\r?\n\r?\n", text):
        d = _json("\n".join(x[5:].lstrip() for x in part.splitlines() if x.startswith("data:")))
        if d and d.get("id") == rid and ("result" in d or "error" in d):
            return d
    return {}


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _row(d):
    """목록의 한 줄 → hffind.record와 같은 꼴."""
    from . import hffind
    r = hffind.record(d)
    if not r or not UUID.fullmatch(r["id"]):
        return None
    urls = [(k, v) for k, v in _walk(d) if isinstance(v, str) and good_url(v) and v.split("?")[0].lower().endswith((".mp4", ".mov", ".webm"))]
    own = [x for x in urls if r["id"] in x[1]] or urls              # 첨부로 쓴 영상의 주소와 섞이지 않게, 작업 번호가 든 것 먼저
    r["small"] = r["small"] or next((v for k, v in own if re.search("min", k, re.I)), "")
    full = next((v for k, v in own if not re.search("min|thumb|preview", k, re.I)), "")
    r["url"] = full or (r["url"] if r["url"].split("?")[0].lower().endswith((".mp4", ".mov", ".webm")) else "")
    r["at"] = r["at"] or hffind._when(d.get("createdAt") or 0)
    return r


def read(res):
    """도구의 답 → (기록들, 다음 시각 또는 None, 모양). 정리된 자료가 있으면 그것을, 없으면 글로 적은 표를 읽는다."""
    texts = [c.get("text") or "" for c in res.get("content") or [] if isinstance(c, dict) and c.get("type") == "text"]
    tries = [res.get("structuredContent")] + [_json(t) for t in texts if t.lstrip().startswith("{")]
    for d in tries:
        for rows in [v for _k, v in _walk(d or {}) if isinstance(v, list) and v and isinstance(v[0], dict)]:
            got = [r for r in map(_row, rows) if r]
            if got:
                return got, next((_num(v) for k, v in _walk(d) if k in ("next_cursor", "nextCursor") and v), 0.0) or None, "자료"
    for t in texts:                                                 # items[3]{id,type,…}: 다음 줄마다 한 기록
        m = re.search(r"^\s*\w+\[\d+\]\{([^}]+)\}:\s*$", t, re.M)
        if not m:
            continue
        cols, got = m[1].split(","), []
        for ln in t[m.end():].splitlines():
            v = next(csv.reader([ln.strip()]), [])
            if len(v) == len(cols):
                r = _row(dict(zip(cols, v)))
                if r:
                    got.append(r)
        n = re.search(r"^\s*next_cursor:\s*\"?([\d.]+)", t, re.M)
        return got, _num(n[1]) or None if n else None, "표"
    return [], None, f"자료 {sorted(res.get('structuredContent') or {})[:8]} · 글 {sum(map(len, texts))}자"
