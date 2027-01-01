"""소리 쌓기 (중간본 61-1): 무비 위에 쌓은 소리들이 놓은 시간에 모두 함께 들리는지, 섞은 소리를 재어 확인한다.   python lab/126_stack.py"""
import os, re, subprocess, sys, tempfile, time, wave
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))
import numpy as np
from nfcedit.api import Api
from nfcore.time import TPS as S
bad = []


def ck(n, ok, info=""): print("통과" if ok else "실패", n, info, flush=True); ok or bad.append(n)


d = tempfile.mkdtemp(); ff = lambda *a: subprocess.run(["ffmpeg", "-v", "error", "-y", *a], check=True)
mv = [f"{d}/무비{i}.mp4" for i in (1, 2)]
for f in mv: ff("-f", "lavfi", "-i", "color=gray:s=320x180:r=24:d=6", "-f", "lavfi", "-i", "aevalsrc='0.1*sin(2*PI*500*t)':s=48000:d=6", "-c:v", "libx264", "-preset", "ultrafast", "-ac", "2", "-c:a", "aac", "-b:a", "256k", f)
TONE = {"음악": (1000, 20), "효과음": (2000, 2), "비명": (3000, 1.5), "바람": (4000, 2)}
for n, (hz, sec) in TONE.items(): ff("-f", "lavfi", "-i", f"aevalsrc='0.1*sin(2*PI*{hz}*t)':s=48000:d={sec}", "-ac", "2", f"{d}/{n}.wav")


class Dlg:
    def save_file(self, a, n, k): return f"{d}/out.{k}"


a = Api(d + "/data", notify=lambda e: None, dialogs=Dlg()); a._settings["cache_root"] = a._cache = d + "/cache"; a._set_cad_dir()
a.import_media(mv); a.import_media([f"{d}/{n}.wav" for n in TONE], to_timeline=False); a.diag_answer({"video": False, "deform": False, "audio": False}, "light", True)
tl = lambda: a._ed.timeline
mid = {os.path.basename(m.path).split(".")[0]: m.id for m in a._ed.project.media}
movie = lambda: [(c.media, c.start) for t in tl().tracks[:2] for c in t.clips]; m0 = movie()
v = tl().tracks[0].id; r = []
for n, at in (("음악", 0), ("효과음", 7), ("비명", 7.5), ("바람", 7.5)):
    sp = a.sound_spot(mid[n], int(at * S), v); before = {c.id for _, c in tl().clips()}; k = len(tl().tracks); r.append(a.add_to_timeline([mid[n]], int(at * S), v)["ok"])
    t, c = next((t, c) for t, c in tl().clips() if c.id not in before); ck(f"{n}: 미리 본 자리에 놓임", c.start == sp["at"] and (t.id == sp["track"] if sp["track"] else len(tl().tracks) == k + 1), f"{c.start / S:.2f}초 {t.name}")
ck("무비는 그대로, 소리 네 층", all(r) and movie() == m0 and len(tl().tracks) == 6, [t.name for t in tl().tracks])
a._changed_async(); time.sleep(.5); t0 = time.time(); ws = []
while time.time() - t0 < 200:
    m = a._ed.project.media_by_id(); e = a._audio_edl(tl(), m, {x.id: x.sig for x in m.values()}) or ""; txt = open(e, encoding="utf-8").read() if len(e) < 250 and os.path.exists(e) else e
    ws = re.findall(r"^%\d+%(.+?),0,", txt, re.M)
    if ws and all("/mix/" in w for w in ws): break
    time.sleep(.3)
rd = lambda p: np.frombuffer(wave.open(p).readframes(10 ** 9), "<i2").reshape(-1, 2)[:, 0].astype(np.float32) / 32768
x = np.concatenate([rd(p) for p in ws])


def lv(s, hz): y = x[int((s - .05) * 48000):int((s + .05) * 48000)]; return 2 * abs((y * np.exp(-2j * np.pi * hz * np.arange(len(y)) / 48000)).mean())


heard = lambda s: [round(float(lv(s, hz)), 3) for hz in (500, 1000, 2000, 3000, 4000)]
src = lambda p: np.frombuffer(subprocess.run(["ffmpeg", "-v", "error", "-i", p, "-f", "f32le", "-ac", "2", "-ar", "48000", "-"], capture_output=True).stdout, np.float32).reshape(-1, 2)[:, 0]
REF = [float(np.abs(src(p)[4800:43200]).max()) for p in [mv[0]] + [f"{d}/{n}.wav" for n in TONE]]; print("   원본 크기", [round(r, 3) for r in REF])
for s, want in ((3, (1, 1, 0, 0, 0)), (6.9, (1, 1, 0, 0, 0)), (7.2, (1, 1, 1, 0, 0)), (8.2, (1, 1, 1, 1, 1)), (9.2, (1, 1, 0, 0, 1)), (10.5, (1, 1, 0, 0, 0)), (15, (0, 1, 0, 0, 0))):
    h = heard(s); ck(f"{s}초에 들리는 소리 (무비·음악·효과음·비명·바람)", all(abs(q - r * w) < .003 for q, w, r in zip(h, want, REF)), h)
n0 = len(tl().tracks); a.add_to_timeline([mid["무비1"]], tl().tracks[0].clips[0].end, None); mu = [c for _, c in tl().clips() if c.media == mid["음악"]]
ck("무비를 사이에 더 끼워도 음악은 갈라지지 않음", len(mu) == 1 and mu[0].start == 0 and len(tl().tracks) == n0 and [c.start // S for c in tl().tracks[0].clips] == [0, 6, 12])
fx = next(c for _, c in tl().clips() if c.media == mid["효과음"]); ck("뒤의 효과음은 제 무비와 함께 밀림", abs(fx.start / S - 13) < .05, f"{fx.start / S:.2f}초")
y = x[:len(x)]; a.undo(); q = a.export_start("audio", {"fmt": "wav"}); t0 = time.time()
while a._export.state and time.time() - t0 < 200: time.sleep(.3)
o = rd(f"{d}/out.wav"); n = min(len(o), len(y)); ck("내보낸 소리도 같음", q["ok"] and np.abs(o[:n] - y[:n]).max() < 2e-3)
print("실패: " + (", ".join(bad) if bad else "없음")); os._exit(bool(bad))
