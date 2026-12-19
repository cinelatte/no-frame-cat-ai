"""시험 (중간본 30): 컷 체크리스트 창의 창 이벤트가 화면 줄기를 붙잡지 않는지.

진짜 창 부품(pywebview)은 닫기(closing) 같은 창 이벤트가 끝날 때까지 화면 줄기를 멈춰 두고 기다린다.
그 안에서 창을 건드리거나(숨기기·닫기) 알림(evaluate_js)을 보내면 두 창이 함께 멈춘다 (중간본 29의 ✕ 멈춤).
여기서는 가짜 webview로 main()을 띄우고, 이벤트 안에서 창 메서드가 불리면 '멈춤'으로 센다.
실행: python lab/73_checklist_window_events.py
"""
import os
import sys
import tempfile
import threading
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
os.environ["NFC_DATA"] = tempfile.mkdtemp(prefix="nfc73_")

IN_EVENT = threading.local()
BAD = []                     # 창 이벤트 안에서 불린 창 메서드 (= 진짜 창에서는 멈춤)
WINS = []


class Ev:
    def __init__(self):
        self.fns = []

    def __iadd__(self, fn):
        self.fns.append(fn)
        return self

    def fire(self, *a):
        IN_EVENT.on = True
        try:
            out = [f(*a) for f in self.fns]
        finally:
            IN_EVENT.on = False
        return out

    def wait(self, *a):
        return True


class Win:
    def __init__(self, title, **kw):
        self.title, self.kw, self.calls, self.js = title, kw, [], []
        self.events = types.SimpleNamespace(**{n: Ev() for n in
                                               ("loaded", "closing", "closed", "shown", "moved", "resized", "minimized", "restored", "maximized")})

    def _call(self, name):
        if getattr(IN_EVENT, "on", False):
            BAD.append(f"{self.title}: {name}")
        self.calls.append(name)

    def evaluate_js(self, js):
        self._call("evaluate_js")
        self.js.append(js)

    def destroy(self):
        self._call("destroy")
        self.events.closing.fire()
        self.events.closed.fire()

    def restore(self):
        self._call("restore")
        self.events.restored.fire()

    def hide(self):
        self._call("hide")

    def show(self):
        self._call("show")


def create_window(title, url=None, js_api=None, **kw):
    w = Win(title, url=url, js_api=js_api, **kw)
    WINS.append(w)
    return w


wv = types.ModuleType("webview")
wv.create_window = create_window
wv.start = lambda *a, **k: None
wv.FileDialog = types.SimpleNamespace(OPEN=0, FOLDER=1, SAVE=2)
dom = types.ModuleType("webview.dom")
dom.DOMEventHandler = lambda *a, **k: None
wv.dom = dom
sys.modules["webview"], sys.modules["webview.dom"] = wv, dom

from nfcedit import main as M  # noqa: E402

M.main()
ed = WINS[0]
api = ed.kw["js_api"]
ok = fail = 0


def check(name, cond):
    global ok, fail
    print(("  ok  " if cond else "  XX  ") + name)
    ok, fail = ok + bool(cond), fail + (not cond)


def wait(cond, sec=2.0):
    t0 = time.time()
    while time.time() - t0 < sec:
        if cond():
            return True
        time.sleep(0.02)
    return cond()


r = api.checklist(True, None, True)
check("버튼으로 켜면 창을 새로 띄움", len(WINS) == 2 and r.get("open") is True)
cl = WINS[1]
check("새 창은 다 뜨기 전에는 알림을 받지 않음 (뜨는 중에 evaluate_js로 기다리지 않게)", "evaluate_js" not in cl.calls)
cl.events.loaded.fire()
st = api.cl_state()
check("새 창이 열면서 고를 줄(첫 확인 전)을 받아 감", st.get("first") is True)
api.cl_save({"a|b": {"kind": "shot"}})
cl.events.moved.fire(120, 80)
cl.events.resized.fire(900, 500)
check("창을 옮기거나 크기를 바꾸면 기억", api._settings.get("cl_geom") == {"x": 120, "y": 80, "w": 900, "h": 500})
api._notify({"type": "seams"})
check("다 뜬 창에는 알림이 감", any("seams" in j for j in cl.js))

cl.events.minimized.fire()
cl.events.moved.fire(-32000, -32000)
check("내려 둔 창의 자리(-32000)는 기억하지 않음", api._settings["cl_geom"]["x"] == 120)
r = api.checklist(None)
check("내려 둔 창에서 버튼 → 다시 앞으로 (닫지 않음)", r.get("open") is True and "restore" in cl.calls and "destroy" not in cl.calls)

n_ed = len(ed.js)
BAD.clear()
res = cl.events.closing.fire()                    # ✕ 누름 → closing → closed
check("✕: closing은 바로 닫히게 (True)", res == [True])
cl.events.closed.fire()
check("✕: 창 이벤트 안에서 창을 건드리거나 알림을 보내지 않음", not BAD)
check("✕: 닫힌 뒤 편집 창에 '닫힘' 알림이 따로 감", wait(lambda: any('"cl"' in j and '"open": false' in j for j in ed.js[n_ed:])))
check("✕: 창은 아주 닫힘", not api._cl_open())
api._notify({"type": "seams"})
check("닫힌 창에는 알림을 보내지 않음", sum("seams" in j for j in cl.js) == 1)

r = api.checklist(None)
check("다시 버튼 → 창을 새로 띄움", len(WINS) == 3 and r.get("open") is True)
cl2 = WINS[2]
check("다시 띄울 때 기억한 자리·크기로", cl2.kw.get("x") == 120 and cl2.kw.get("width") == 900)
cl2.events.loaded.fire()
check("고친 칸이 남아 있음", api.cl_state().get("edits") == {"a|b": {"kind": "shot"}})

BAD.clear()
r = api.checklist(None)
check("떠 있는 창에서 버튼 → 창 닫기", r.get("open") is False and "destroy" in cl2.calls)
check("버튼으로 닫을 때도 창 이벤트 안에서 멈출 일 없음", not BAD)

api.checklist(True)
cl3 = WINS[3]
cl3.events.loaded.fire()
BAD.clear()
api.cl_applied("", True)                          # 이대로 작업 → 창 닫기 (창 자신이 부른 일이 먼저 끝나게 잠깐 뒤에)
check("이대로 작업 뒤 체크리스트 창이 닫힘", wait(lambda: "destroy" in cl3.calls) and not api._cl_open())
check("이대로 작업 뒤 닫을 때도 창 이벤트 안에서 멈출 일 없음", not BAD)
api.checklist(True)
cl3 = WINS[4]
cl3.events.loaded.fire()
BAD.clear()
ed.events.closing.fire()                          # 프로그램 끄기 (편집 창 closing, 저장할 편집 없음)
check("프로그램을 끌 때 편집 창 closing 안에서 체크리스트 창을 바로 건드리지 않음", not BAD)
check("프로그램을 끌 때 체크리스트 창도 닫힘", wait(lambda: "destroy" in cl3.calls))
print(f"\n{ok} 통과 · {fail} 실패")
sys.exit(1 if fail else 0)
