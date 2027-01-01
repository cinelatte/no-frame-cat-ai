"""대사·효과음이 날 때 배경음악 낮추기 (중간본 61): 실제로 섞은 소리의 크기를 재어 숫자로 확인한다.
    python lab/124_duck.py   — 700Hz '말소리'(세 번 남)와 3kHz '배경음악'을 만들어, 음악 쪽 크기만 골라 잰다"""
import os, re, subprocess, sys, tempfile, time, wave
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))
import numpy as np
from nfcedit.api import Api
from nfcedit import prep
from nfcore import duck
from nfcore.time import TPS as S
bad = []


def ck(n, ok, info=""): print("통과" if ok else "실패", n, info, flush=True); ok or bad.append(n)


d = tempfile.mkdtemp(); V, M = d + "/말.mp4", d + "/음악.wav"
SAY = [(3, 5), (9, 9.5), (15, 18)]
on = "+".join(f"between(t,{a},{b})" for a, b in SAY)
subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=gray:s=320x180:r=24:d=24", "-f", "lavfi", "-i", f"aevalsrc='0.3*sin(2*PI*700*t)*({on})+0.0015*random(0)':s=48000:d=24",
                "-c:v", "libx264", "-preset", "ultrafast", "-ac", "2", "-c:a", "aac", "-b:a", "256k", V], check=True)
subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "aevalsrc='0.3*sin(2*PI*3000*t)':s=48000:d=40", "-ac", "2", M], check=True)


class Dlg:
    def save_file(self, a, n, k): return f"{d}/out.{k}"


a = Api(d + "/data", notify=lambda e: None, dialogs=Dlg()); a._settings["cache_root"] = a._cache = d + "/cache"; a._set_cad_dir()
a.import_media([V, M]); a.diag_answer({"video": False, "deform": False, "audio": False}, "light", True)
by = {os.path.basename(m.path): m for m in a._ed.project.media}
a.do("delete_clips", {"clip_ids": [c.id for _, c in a._ed.timeline.clips()]})
r = a.add_to_timeline([by["말.mp4"].id], at=7 * S); ck("처음 넣는 영상은 어디에 놓아도 맨 앞", r["ok"] and {c.start for _, c in a._ed.timeline.clips()} == {0}, r.get("error", ""))
a.do("add_track", {"kind": "audio", "track_id": "bgm", "name": "배경음악"})
from nfcore import ops
from nfcore.model import Clip
a._ed.history.commit(ops.replace(a._ed.project, timeline=ops.place(a._ed.timeline, "bgm", Clip("m", 0, 30 * S, media=by["음악.wav"].id, src_in=2 * S))), "음악")
voice = next(c.id for t, c in a._ed.timeline.clips() if t.kind == "audio" and t.id != "bgm")


def mix():
    a._changed_async(); t = time.time(); time.sleep(.5)
    while time.time() - t < 200:
        tl, m = a._ed.timeline, a._ed.project.media_by_id()
        e = a._audio_edl(tl, m, {x.id: x.sig for x in m.values()}) or ""
        txt = open(e, encoding="utf-8").read() if len(e) < 250 and os.path.exists(e) else e
        ws = re.findall(r"^%\d+%(.+?),0,", txt, re.M)
        if ws and all("/mix/" in w for w in ws): break
        time.sleep(.3)
    return np.concatenate([np.frombuffer(wave.open(p).readframes(10 ** 9), "<i2").reshape(-1, 2)[:, 0].astype(np.float32) / 32768 for p in ws])


def tone(x, s, hz=3000, w=.02):                       # 그 순간 그 높이 소리의 크기
    y = x[int((s - w / 2) * 48000):int((s + w / 2) * 48000)]; t = np.arange(len(y)) / 48000
    return 2 * abs((y * np.exp(-2j * np.pi * hz * t)).mean())


base = mix(); b0 = tone(base, 1); ck("걸기 전에는 그대로", all(abs(tone(base, s) / b0 - 1) < .02 for s in (1, 4, 9.2, 16, 22)))
r = a.duck_on([voice]); ck("말소리 세 곳을 찾음", r["ok"] and r["found"] == 3, r.get("error") or r.get("found"))
on = next(x.p["on"] for x in a._ed.timeline.find(voice)[1].fx if x.kind == "duck"); ck("찾은 자리가 실제와 맞음 (0.15초 안)", all(abs(p / S - q) < .15 for x, y in zip(on, SAY) for p, q in zip(x, y)), [[round(p / S, 2) for p in x] for x in on])
x = mix(); db = lambda s, y=None: 20 * np.log10(max(1e-5, tone(x if y is None else y, s) / b0))
ck("말할 때 음악이 12dB 낮음", all(abs(db(s) + 12) < .3 for s in (3.1, 4, 4.9, 9.25, 16)), [round(db(s), 2) for s in (3.1, 4, 4.9, 9.25, 16)])
ck("말이 시작되기 전에 이미 낮아져 있음", abs(db(3.0) + 12) < .6, round(db(3.0), 2))
ck("그 밖은 원래 크기", all(abs(db(s)) < .2 for s in (1, 2.5, 7, 12, 20, 28)), [round(db(s), 2) for s in (1, 2.5, 7, 12, 20, 28)])
ck("말소리는 그대로", abs(tone(x, 4, 700) / tone(base, 4, 700) - 1) < .02)
rows, marks = duck.plan(a._ed.timeline); ts = np.arange(.5, 29, .083)
worst = max(abs(tone(x, s, w=.01) / b0 - float(duck.curve(rows["m"], np.array([s * S]))[0])) for s in ts); ck("화면에 그리는 선과 들리는 크기가 같음", worst < .03, f"가장 큰 차이 {worst:.4f}배")
m = marks[1]; r = a.do("duck_skip", {"clip_id": voice, "s0": m["s0"], "s1": m["s1"]}); y = mix()
ck("'여기는 낮추지 않기' — 그 자리만 그대로", r["ok"] and abs(db(9.25, y)) < .2 and abs(db(4, y) + 12) < .3 and abs(db(16, y) + 12) < .3, [round(db(s, y), 2) for s in (4, 9.25, 16)])
v = next(c.id for t, c in a._ed.timeline.clips() if t.kind == "video"); a.do("drag_clips", {"clip_ids": [v], "dt": 2 * S}); y = mix()
ck("영상을 2초 옮기면 낮추는 자리도, 그대로 둔 자리도 따라감", abs(db(11.25, y)) < .2 and abs(db(6, y) + 12) < .3 and abs(db(3.1, y)) < .2 and abs(db(18, y) + 12) < .3, [round(db(s, y), 2) for s in (3.1, 6, 11.25, 18)])
a.undo(); a.do("set_audio", {"clip_id": "m", "pts": [[4 * S, 0], [4.1 * S, 6], [8 * S, 6], [8.1 * S, 0]]}); y = mix()
ck("점을 찍어 맞춘 구간은 건드리지 않음", abs(db(4, y) - 6) < .3 and abs(db(16, y) + 12) < .3, [round(db(s, y), 2) for s in (4, 16)])
a.undo(); a.do("set_noduck", {"clip_id": "m"}); y = mix(); ck("이 음악 클립만 빼기", all(abs(db(s, y)) < .2 for s in (4, 16))); a.undo()
a.do("split", {"t": 4 * S}); y = mix(); ck("소리를 나눠도 그대로 낮아짐", all(abs(db(s, y) + 12) < .3 for s in (3.5, 4.5, 16)), [round(db(s, y), 2) for s in (3.5, 4.5, 16)]); a.undo()
a.do("drag_clips", {"clip_ids": ["m"], "dt": 0, "to_track": {"m": "+"}}); y = mix(); ck("음악을 새 트랙으로 옮겨도 낮아짐", abs(db(4, y) + 12) < .3, round(db(4, y), 2)); a.undo()
r = a.duck_on([voice], {"db": -24, "in": S, "out": 2 * S}); y = mix(); ck("정도와 시간을 바꾸면 그대로 들림", r["ok"] and abs(db(4, y) + 24) < .5 and abs(db(1.9, y)) < .3 and -14 < db(2.5, y) < -4, [round(db(s, y), 2) for s in (1.9, 2.5, 4)])
ck("'그대로' 둔 자리는 설정을 바꿔도 남음", abs(db(9.25, y)) < .2, round(db(9.25, y), 2))
a.duck_on([voice], {"all": True}); y = mix(); ck("클립 내내", all(abs(db(s, y) + 24) < .5 for s in (1, 7, 22)) and abs(db(28, y)) < .3, [round(db(s, y), 2) for s in (1, 7, 22, 28)])
r = a.export_start("audio", {"fmt": "wav"}); t = time.time()
while a._export.state and time.time() - t < 200: time.sleep(.3)
o = np.frombuffer(wave.open(f"{d}/out.wav").readframes(10 ** 9), "<i2").reshape(-1, 2)[:, 0].astype(np.float32) / 32768; n = min(len(o), len(y)); k = np.abs(o[:n] - y[:n]).max()
ck("재생 소리 = 내보낸 소리", r["ok"] and k < 2e-3, f"{k:.5f}")
a.do("set_duck", {"clip_ids": [voice], "p": None}); y = mix(); ck("빼면 원래대로", np.abs(y[:len(base)] - base[:len(y)]).max() < 2e-3)
print("실패: " + (", ".join(bad) if bad else "없음")); os._exit(bool(bad))
