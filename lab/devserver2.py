"""새 편집 화면(ui2) 시험용 서버: 창 없이 브라우저에서 같은 화면과 Api를 띄운다.

    python lab/devserver2.py 8770 [자료 폴더]   ->  http://127.0.0.1:8770/ui2/index.html?dev
    NFC_DEV_FILES="a.mp4|b.mp4"  : '불러오기' 창 대신 돌려줄 파일들
    NFC_DEV_SAVE="경로.nfcp"      : '다른 이름으로 저장' 창 대신 쓸 경로
"""
import json
import os
import time
import queue
import sys
import tempfile
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(ROOT))
from nfcedit.api import Api  # noqa: E402
if os.environ.get("NFC_HF_MCP"):                 # 가짜 브라우저: 로그인 주소를 1.5초 뒤에 그대로 따라간다 (60-3)
    import threading as _th, urllib.request as _ur, webbrowser as _wb
    _wb.open = lambda u, *a: _th.Timer(1.5, lambda: _ur.urlopen(u).read()).start()
from nfcedit import takedesk as _td  # noqa: E402
if os.environ.get("NFC_DEV_PLAY") == "webm":             # 시험용 크로뮴은 H.264를 틀지 못한다 (진짜 창인 Edge는 튼다)
    _td.PLAY, _td.PLAY_EXT, _td.PLAY_TYPE = ["-c:v", "libvpx", "-deadline", "realtime", "-cpu-used", "8", "-b:v", "1M", "-c:a", "libopus"], ".webm", "video/webm"

listeners = []


def push(e):
    for q in list(listeners):
        q.put(e)


class Dialogs:
    def open_files(self, start, multiple=True):
        if not multiple:                                 # 시험: 연결 컷 생성의 '새 영상 고르기'
            return [os.environ["NFC_DEV_NEW"]] if os.environ.get("NFC_DEV_NEW") else None
        if os.environ.get("NFC_DEV_NEW") and getattr(self, "loaded", False):      # 처음은 컷 불러오기, 그 뒤는 내려받은 영상 고르기
            return os.environ["NFC_DEV_NEW"].split("|")
        self.loaded = True
        v = os.environ.get("NFC_DEV_FILES", "")
        return [p for p in v.split("|") if p] or None

    def open_image(self, start):
        return os.environ.get("NFC_DEV_IMAGE") or None

    def open_ref(self, start, kind, many=False):                     # 시험: NFC_DEV_REF="image=길;video=길;audio=길"
        d = dict(p.split("=", 1) for p in (os.environ.get("NFC_DEV_REF") or "").split(";") if "=" in p)
        r = d.get("image" if kind == "any" else kind)
        return (r.split("+") if many else [r.split("+")[0]]) if r else None

    def open_project(self, start):
        return os.environ.get("NFC_DEV_OPEN") or None

    def open_pack(self, start):
        return os.environ.get("NFC_DEV_PACK") or None

    def pick_folder(self, start):
        if os.environ.get("NFC_DEV_DICT"):
            return os.environ["NFC_DEV_DICT"]
        return os.environ.get("NFC_DEV_FOLDER") or None

    def save_file(self, start, name, kind):
        d = os.environ.get("NFC_DEV_EXPORT")             # 시험: 이 폴더에 이름.확장자로
        return os.path.join(d, f"{name}.{kind}") if d else None

    def save_project(self, start, name):
        return os.environ.get("NFC_DEV_SAVE") or None


data = sys.argv[2] if len(sys.argv) > 2 else tempfile.mkdtemp(prefix="nfcdev_")
api = Api(data, notify=push, dialogs=Dialogs())
if os.environ.get("NFC_DEV_MPV"):                # 시험: 진짜 재생 엔진을 가상 화면(Xvfb)에 띄운다. 값은 창 크기 (예: 1280x720)
    import mpv as _mpv
    from nfcedit.player import MpvViewer as _MV
    _v = _MV(_mpv, None, "view", api._on_view_event, os.path.join(data, "cache"), api._ed.timeline.frame)
    _v.p["geometry"], _v.p["border"], _v.p["force-window"], _v.p["ao"], _v.p["vo"] = os.environ["NFC_DEV_MPV"] + "+0+0", False, "yes", "null", "x11"
    api.attach_viewer(_v) if hasattr(api, "attach_viewer") else setattr(api, "_viewer", _v)
if os.environ.get("NFC_DEV_FAKE_AI"):            # 시험: 진짜 API 대신 가짜 답 (키는 메모리에만)
    import json as _json
    from nfcedit import aiapi as _aa

    class _Mem:
        v = None

        def get(self):
            return self.v

        def set(self, k):
            self.v = k

        def delete(self):
            self.v = None

    _tn = {"n": 0}

    def _fake(pv):
        def post(body, key, timeout):
            time.sleep(0.3)
            s = _json.dumps(body)
            if "Which version matches the REFERENCE" in s:
                t = '{"best": "D", "second": "A", "brightness": "ok", "sure": 0.8, "why": "어깨의 밝은 곳에 갈색이 비슷하게 남아 있습니다."}'
            elif "Choose one picture for each row" in s:
                _tn["n"] += 1
                t = '{"hue": 3, "light": 1, "sure": 0.8, "why": "기준보다 갈색이 돌고 조금 밝습니다."}' if _tn["n"] % 2 else '{"hue": 1, "light": 2, "sure": 0.7, "why": "기준보다 조금 초록빛입니다."}'
            elif "List the mistakes." in s:
                t = os.environ.get("NFC_DEV_AI_CHECK") or '{"mistakes": []}'
            elif "This join is a CONTINUOUS join" in s:
                t = '{"issues": [{"code": "double", "t": [0], "where": "안개", "severity": 2, "sure": 0.8}], "note": ""}'
            elif "This join is a SHOT CHANGE" in s:
                t = '{"issues": [], "note": ""}'
            elif "Suspected defect" in s:
                t = '{"what": "걸어 들어옴", "real": false, "severity": 1, "sure": 0.8, "from": 0, "to": 1}'
                if "가짜결함" in s or "\\uac00\\uc9dc\\uacb0\\ud568" in s:
                    t = '{"what": "오른쪽 끝에 손이 갑자기 나타났다 사라집니다.", "real": true, "severity": 3, "sure": 0.9, "from": 1.0, "to": 1.6}'
            elif _json.dumps("두 화면을 견주어, 그대로 만들면")[1:-1] in s:          # 만들기 전 확인 (56)
                t = os.environ.get("NFC_DEV_SCAN") or '{"start": [], "end": [], "issues": []}'
            elif _json.dumps("마지막으로 읽는 검사원입니다")[1:-1] in s:
                t = os.environ.get("NFC_DEV_READ") or '{"problems": []}'
            elif _json.dumps("무엇을 찾을지 정하는 사람입니다")[1:-1] in s:              # 사전에서 찾을 말 (59)
                t = os.environ.get("NFC_DEV_PLAN") or '{"mine": [1], "els": [{"name": "주먹 내리기", "words": [{"ko": "주먹", "en": ["fist"]}, {"ko": "연설", "en": ["speech", "lowers his hand"]}]}], "must": [{"name": "이마의 피", "words": [{"ko": "이마", "en": ["forehead"]}, {"ko": "피", "en": ["blood"]}]}, {"name": "carousel", "words": [{"ko": "회전목마", "en": ["carousel", "merry-go-round"]}]}], "leave": ["표정"], "scene": ["연설"], "topics": ["body"], "form": "실사"}'
            elif _json.dumps("참고할 항목을 고르는 사람입니다")[1:-1] in s:
                ids = __import__("re").findall(r"\\n(\d\d [^|\\]{1,12}?) \|", _json.dumps(_json.loads(s), ensure_ascii=False))
                _tn["ids"] = ids[:2]
                t = _json.dumps({"pick": [{"id": i, "el": "주먹 내리기"} for i in ids[:2]]}, ensure_ascii=False)
            elif _json.dumps("생성이 거부된 '지금 프롬프트'에서")[1:-1] in s:             # 거부된 글을 중립적인 말로 (59-1)
                p = next(x["text"] for m in body["messages"] for x in m["content"] if x.get("text", "").startswith("지금 프롬프트 (내용")) if pv == "claude" else ""
                t = _json.dumps({"prompt": p.split("\n", 1)[1].replace("A line of blood runs down his forehead", "A thin dark line runs down his forehead"), "about": "피를 어두운 줄로 바꿨습니다.", "ask": [], "lines": [], "used": [], "fresh": []}, ensure_ascii=False)
            elif _json.dumps("프롬프트와 견주는 검사원입니다")[1:-1] in s:             # 만든 영상과 견주기 (60)
                p = next(x["text"] for m in body["messages"] for x in m["content"] if "이 영상을 만든 프롬프트" in x.get("text", ""))
                _tn["j"] = _tn.get("j", 0) + 1
                ln = [x for x in p.split("이 영상을 만든 프롬프트", 1)[1].splitlines() if x.startswith(("He ", "By 2."))] or ["He breathes."]
                luck = os.environ.get("NFC_DEV_LUCK") and "color" not in s and _json.dumps("색·빛이 다름")[1:-1] in s
                t = _json.dumps({"marks": [{"text": ln[0], "got": "no", "why": "손이 내려가지 않고 가슴 높이에 머물러 있습니다."}, {"text": "No music, no music effects, only SFX.", "got": "ok", "why": ""}],
                                 "cause": "luck" if luck else "prompt", "say": "손을 언제 어디까지 내리는지가 분명하지 않아 중간에서 멈췄습니다." if not luck else "빛에 대한 문장은 분명하게 적혀 있습니다.",
                                 "fixes": [{"text": ln[0], "how": "2초에 손이 연단 뒤로 완전히 사라진다고 쓴다"}], "lesson": {"word": "lowers his hand", "what": "손이 중간에서 멈춤", "how": "몇 초에 손이 화면에서 사라지는지로 쓰기"},
                                 "same": 1 if _tn["j"] > 1 else 0}, ensure_ascii=False)
            elif _json.dumps("원래 프롬프트를 바탕으로 이번에 바꿀 것만")[1:-1] in s:       # 원래 프롬프트 고쳐 쓰기 (60-2)
                import re as _re
                q = [x["text"] for m in body["messages"] for x in m["content"] if x.get("text", "").startswith(("원래 프롬프트 (번호는", "방금 고친 프롬프트\n"))]
                p = q[-1].split("\n", 1)[1]
                p = "\n".join(_re.sub(r"[^.\n]*\[뺀 레퍼런스: [^\]]+\][^.\n]*\.?", "", x) for x in p.splitlines())
                ln = next((x for x in p.splitlines() if x.startswith("He ")), "")
                if ln: p = p.replace(ln, "By 2.0 s his right hand is gone below the lectern, on the left side of the frame.")
                t = _json.dumps({"prompt": p, "about": "손이 언제 사라지는지 적고, 뺀 레퍼런스를 말하던 문장을 지웠습니다.", "ask": [], "lines": [], "fresh": [],
                                 "used": [{"id": i, "how": "손이 멈추는 순간을 먼저 적은 순서"} for i in _tn.get("ids", [])[:1]] + ([{"id": "내 1", "how": "손이 화면에서 사라지는 때를 적은 방식"}] if _json.dumps("(이 사용자가 만들어 영화에 넣은")[1:-1] in s else [])}, ensure_ascii=False)
            elif _json.dumps("만든 영상에서 지켜지지 않은 문장만 고치는")[1:-1] in s:
                p = next(x["text"] for m in body["messages"] for x in m["content"] if x.get("text", "").startswith("지금 프롬프트\n")).split("\n", 1)[1]
                ln = next((x for x in p.splitlines() if x.startswith(("He ", "By 2."))), "")
                _tn["m"] = _tn.get("m", 0) + 1
                t = _json.dumps({"prompt": p.replace(ln, f"By 2.{_tn['m']} s his right hand is gone behind the lectern, on the left side of the frame."), "about": "손이 사라지는 때를 적었습니다.", "ask": [], "lines": [], "used": [], "fresh": []}, ensure_ascii=False)
            elif "FAIL TEST" in s:                       # 연결 컷 생성: 처음 답에는 없는 첨부 번호가 있고, 지적받으면 고친다
                _tn["o"] = _tn.get("o", 0) + 1
                shot = "THE SHOT\\nHe lowers his right hand, on the left side of the frame, out of sight behind the lectern at 2 seconds." + (" He looks at @이미지 9." if _tn["o"] % 2 else "")
                shot += os.environ.get("NFC_DEV_LINE", "")
                t = '{"prompt": "REFERENCES\\n@동영상 1 — x\\n\\n' + shot + '\\n\\nSTYLE\\nNo music, no music effects, only SFX.", "used": USED, "fresh": ["손끝의 떨림"], "about": "손을 내리는 동작을 앞 컷에서 그대로 잇습니다.", "ask": ["손을 내린 뒤 시선은 어디인가요?", "카메라는 가만히 있나요?"], "lines": [{"token": "@이미지 2", "line": "the meeting hall only: its walls, floor and light. Do not take any person from it."}]}'
                t = t.replace("USED", _json.dumps([{"id": i, "how": "손이 멈추는 순간을 먼저 적은 순서"} for i in _tn.get("ids", [])[:1]] + ([{"id": "내 1", "how": "손이 화면에서 사라지는 때를 적은 방식"}] if _json.dumps("(이 사용자가 만들어 영화에 넣은")[1:-1] in s else []), ensure_ascii=False))
                if _json.dumps("지금 할 일은 새로 쓰는 것이 아니라")[1:-1] in s:      # 답을 넣어 고쳐 쓰기: 지금 글에서 한 줄만 더한다
                    t = _json.dumps({"prompt": "REFERENCES\n@동영상 1 — x\n\nTHE SHOT\nHe lowers his right hand, on the left side of the frame, out of sight behind the lectern at 2 seconds.\nAfter that he looks straight at the audience.\n\nSTYLE\nNo music, no music effects, only SFX.", "about": "손을 내린 뒤 청중을 보도록 한 문장을 넣었습니다.", "ask": [], "lines": []}, ensure_ascii=False)
            elif "defects" in s:
                _tn["g"] = _tn.get("g", 0) + 1
                g = [p for p in (os.environ.get("NFC_DEV_GEN") or "").split(",") if p]
                k = g[(_tn["g"] - 1) % len(g)] if g else ""
                if k == "slow":
                    time.sleep(1.2)
                t = {"edge": '{"defects": [{"code": "pop", "s": [1.0, 1.6], "box": [88, 40, 100, 80], "where": "가짜결함", "severity": 3, "sure": 0.9}], "note": ""}',
                     "mid": '{"defects": [{"code": "face", "s": [1.2], "box": [40, 20, 60, 60], "where": "가짜결함", "severity": 2, "sure": 0.8}], "note": ""}',
                     "false": '{"defects": [{"code": "pop", "s": [1.0], "box": [10, 20, 30, 60], "where": "걸어옴", "severity": 2, "sure": 0.6}], "note": ""}'}.get(k, '{"defects": [], "note": ""}')
            else:
                t = '{"kind": "cont", "sure": 0.6, "why": ""}'
            u = {"input_tokens": 9000, "output_tokens": 120}
            return ({"content": [{"type": "text", "text": t}], "usage": u} if pv == "claude" else
                    {"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": t}]}], "usage": u})
        return post

    def _list(pv):                               # 가짜 모델 목록 (새 모델 하나 더)
        def get(key):
            time.sleep(0.6)
            if "BAD" in key:
                raise __import__("urllib.error").error.HTTPError("u", 401, "x", {}, None)
            if pv == "claude":
                return {"data": [{"id": m, "display_name": "Claude " + v[2], "lifecycle": "active"} for m, v in
                                 _aa.PROVIDERS[pv]["models"].items()] + [{"id": "claude-sonnet-6", "display_name": "Claude Sonnet 6", "lifecycle": "active"}]}
            return {"data": [{"id": m} for m in _aa.PROVIDERS[pv]["models"]] + [{"id": "whisper-1"}]}
        return get
    _orig_ai = api.ai

    def _ai(pv, _o=_orig_ai):
        if pv not in api._ai_objs:
            api._ai_objs[pv] = _aa.AI(pv, api._data, api._settings.setdefault(pv, {}), api._save_settings,
                                      lambda: api._cache, api._log, keys=_aa.KeyStore(_Mem()), post=_fake(pv),
                                      get_list=_list(pv), on_stat=api._ai_changed)
        return api._ai_objs[pv]
    api.ai = _ai


class DevChecklist:
    """시험: 컷 체크리스트 창은 브라우저에서 ui2/checklist.html?dev 를 따로 연다(새로 띄운 창이면 시험이 페이지를 새로 연다).
    여기서는 열림·내려 둠 상태만 센다."""
    def __init__(self):
        self.open, self.mini, self.made = False, False, 0

    def is_open(self):
        return self.open

    def show(self):
        if self.open:
            self.mini = False
            return False
        self.open, self.mini = True, False
        self.made += 1
        return True

    def hide(self):
        self.open, self.mini = False, False


api._clwin = DevChecklist()


class H(SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(ROOT), **k)

    def log_message(self, *a):
        pass

    def do_POST(self):
        name = self.path.split("/api/")[-1]
        args = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"[]")
        if name == "_cl_close":                          # 시험: 창의 닫기(✕)를 누른 것처럼 (창이 아주 닫힘)
            api._clwin.hide(); api._cl_closed(); name = "state"
        if name == "_cl_mini":                           # 시험: 창을 '－'로 내린 것처럼
            api._clwin.mini = True; name = "state"
        if name == "_cl_made":                           # 시험: 창을 몇 번 새로 띄웠나
            body = json.dumps({"made": api._clwin.made, "open": api._clwin.open, "mini": api._clwin.mini}).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
            return
        if name.startswith("_") or not hasattr(api, name):
            self.send_error(404)
            return
        res = getattr(api, name)(*args)
        body = json.dumps(res, ensure_ascii=False, default=list).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path != "/events":
            return super().do_GET()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        q = queue.Queue()
        listeners.append(q)
        try:
            while True:
                e = q.get()
                self.wfile.write(b"data: " + json.dumps(e, ensure_ascii=False).encode() + b"\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            listeners.remove(q)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8770
    print(f"http://127.0.0.1:{port}/ui2/index.html?dev  (자료: {data})", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
