"""중간본 61-2: 여러 개 한 번에 넣기·지우기, 자른 조각 다시 만들기 (화면 없이, 진짜 영상으로).   python lab/128_multi_piece.py a.mp4 b.mp4 음악.wav 그림.png"""
import os, sys, tempfile
from unittest import mock
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))
from nfcedit.api import Api
from nfcedit import regen, regenrefs, regenwhy
from nfcore.time import TPS as S
bad = []


def ck(n, ok, info=""): print("통과" if ok else "실패", n, info, flush=True); ok or bad.append(n)


d = tempfile.mkdtemp(); F = sys.argv[1:5]
a = Api(d + "/data", notify=lambda e: None, dialogs=object()); a._settings["cache_root"] = a._cache = d + "/cache"; a._set_cad_dir()
a.import_media(F, to_timeline=False); a.diag_answer({"video": False, "deform": False, "audio": False}, "light", True)
med = a._ed.project.media; V = [m.id for m in med if m.kind == "video"]; A = [m.id for m in med if m.kind == "audio"]; I = [m.id for m in med if m.kind == "image"]
tl = lambda: a._ed.timeline
row = lambda ids: [(round(c.start / S, 2), c.media) for t in tl().tracks for c in t.clips if c.media in ids and (t.kind == "video" or c.media in A)]
ALL = [m.id for m in med]; d1, d2 = (m.dur / S for m in med if m.kind == "video")
r = a.add_to_timeline(ALL, 9 * S, None); ck("섞어 고른 네 개를 빈 타임라인에: 무비는 이어서, 소리와 이미지는 그 위 맨 앞에", r["ok"] and [x for x, _ in row(V)] == [0, round(d1, 2)] and row(A)[0][0] == 0 and row(I)[0][0] == 0 and len(tl().tracks) == 4, r.get("error") or [(t.name, len(t.clips)) for t in tl().tracks])
ck("되돌리기 한 번", a.undo()["ok"] and not any(t.clips for t in tl().tracks))
a.add_to_timeline(V, 0, None); a.add_to_timeline(A, 0, None); m0 = row(A)
r = a.add_to_timeline(V, int((d1 + .3) * S), None); ck("두 무비 사이에 두 개를 함께 끼우기: 순서대로, 음악은 그대로", [m for _, m in row(V)] == [V[0], V[0], V[1], V[1]] and row(A) == m0, row(V)); a.undo()
ck("미리 본 자리: 소리 둘이면 두 층", (lambda q: q["ok"] and len(q["rows"]) == 2 and q["fresh"] == 2 and q["rows"][0]["on"] != q["rows"][1]["on"])(a.sound_spot([A[0], A[0]], 0, tl().tracks[0].id)))
n = len([1 for _ in tl().clips()]); r = a.remove_media([V[0], A[0], I[0]]); ck("세 개를 한 번에 지우기 (쓰는 클립도)", r["ok"] and len(a._ed.project.media) == 1 and all(c.media == V[1] for _, c in tl().clips())); a.undo()
ck("되돌리기 한 번에 모두", len(a._ed.project.media) == 4 and len([1 for _ in tl().clips()]) == n); ck("원본 파일은 그대로", all(os.path.exists(f) for f in F))

# ── 자른 조각 다시 만들기
vid = lambda: [c for t in tl().tracks if t.kind == "video" for c in t.clips]
PROMPT = "REFERENCES\n@이미지 1 — The general, wearing the face in this picture.\n\nTHE SHOT\n0.0–3.0s: The general @이미지 1 raises his right fist.\nAt 5.0 seconds he lowers the fist.\nAt 8.5 seconds he turns to the left of the frame.\n\nSTYLE\nReal skin with pores."
dk = a._order; dk.seek = lambda *x, **k: None
a.order_open("redo", [vid()[0].id]); ck("자르지 않은 컷: 조각이 아님", dk.o["part"] is None and not regen.part_say(dk.o)); a.order_close()
a.do("split", {"t": int(3.5 * S)}); a.do("split", {"t": int(7 * S)})
r = a.order_open("redo", [vid()[1].id]); a.order_set({"prompt": PROMPT}); v = a.order_view()["order"]; p = regen.part(dk.o)
ck("가운데 조각: 원본의 3.5~7초", p and [round(x, 1) for x in p] == [3.5, 7.0, round(d1, 1)] and v["part"] and v["cut_of"], p)
ck("무엇을 고칠지 적지 않아도 이 구간에 맞추는 일로 본다", not v["idle"])
say = regen.brief(dk.o, dk.o["need"]); ck("AI에 구간과 시간 옮기는 법", all(x in say for x in ("3.5~7.0초만", "3.5초를 뺀 값", "구간 뒤에 일어날 일은 지운다", "0.5초 길다")))
ls = [x for x in dk.parts() if isinstance(x, str)]; ck("이 구간의 화면 다섯과 구간 밖 화면 둘", sum("이 구간의 화면" in x for x in ls) == 5 and sum(x.startswith("구간 밖") for x in ls) == 2, [x for x in ls if "원본" in x and len(x) < 60])
asks = regenrefs.ask(dk.o, "글", ""); ck("원래 글을 고쳐 쓸 때도 먼저 구간에 맞춘다", "자른 조각에 맞추기" in asks[1] and "그대로 둔다" in asks[1])
ck("지금 컷과 견줄 때도 구간 밖은 빼게", "marks에 넣지 않고" in regenwhy.ask(PROMPT, ["act"], "", 3.5, (), p) and "잘라 낸 조각" not in regenwhy.ask(PROMPT, ["act"], "", 3.5))
dk.same(); c = dk.checks(); ck("전체 글을 그대로 넣으면 검사에서 알림", any("전체의 글입니다" in x["t"] for x in c) and any("뒤의 시간이 적혀" in x["t"] for x in c)); 
NEW = PROMPT.replace("0.0–3.0s: The general @이미지 1 raises his right fist.\nAt 5.0 seconds he lowers the fist.\nAt 8.5 seconds he turns to the left of the frame.", "The general @이미지 1 stands with his right fist raised. At 1.5 seconds he lowers the fist.")
import json
sent = []
with mock.patch.multiple(dk, _ask=lambda parts, *x, **k: sent.append(parts) or [{"text": json.dumps({"prompt": dk.o["text"].replace(PROMPT, NEW) if PROMPT in dk.o["text"] else NEW, "about": "구간만 남김", "ask": [], "lines": [], "used": [], "fresh": []}), "usd": .05, "who": "claude"}], ai_info=lambda: {"on": True, "why": "", "usd": .1, "scan": False}, _study=lambda o, ai=True: ({"pick": [], "mine": [], "fresh": []}, 0.0), _extra=lambda o, st: []):
    r = a.order_ai()
ck("AI로 쓰기: 구간을 알리고, 쓴 글에는 전체 글 알림이 없음", r["ok"] and sent and any("3.5~7.0초만" in x for x in sent[0] if isinstance(x, str)) and not any("전체의 글입니다" in x["t"] for x in dk.checks()), r.get("error", ""))
dk._store(); key = dk.o["key"]; q = dk._part({"a": 0.0, "b": 4.04}, None, {"order": key}); ck("이 조각을 다시 만든 영상을 또 열어도 원래 글의 같은 구간", q and round(q["a"], 1) == 3.5 and round(q["b"], 1) == 7.5 and q["made"], q)
a.order_close(); a.order_open("redo", [vid()[0].id]); a.order_set({"prompt": PROMPT}); t = regen.part_say(dk.o); ck("첫 조각: 앞이 없고 뒤만 뺀다", "맨 앞이다" in t and "일은 지운다" in t); a.order_close()
a.order_open("redo", [vid()[2].id]); a.order_set({"prompt": PROMPT}); t = regen.part_say(dk.o); ck("끝 조각: 앞의 일은 상태로만", "맨 끝이다" in t and "이미 그렇게 되어 있는" in t)
ck("컷 연결이 몇 장 덜어 낸 것은 조각이 아님", dk._part({"a": .2, "b": d1}, type("M", (), {"dur": int(d1 * S)}), {}) is None)
print("실패: " + (", ".join(bad) if bad else "없음")); os._exit(bool(bad))
