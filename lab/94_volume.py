"""음량 점: 재생이 쓰는 섞은 소리와 내보낸 WAV가 같은지, 화면의 선과 실제 크기가 같은지 (중간본 46).
    python lab/94_volume.py   — 1kHz 소리 90초 영상 두 개로: 점·전체 음량·자르기·옮기기·페이드를 섞어서"""
import json, os, re, subprocess, sys, tempfile, time, wave
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app"))
import numpy as np
from nfcedit.api import Api
from nfcedit import prep
from nfcore.time import TPS
bad = []


def ck(n, ok, info=""): print("통과" if ok else "실패", n, info, flush=True); ok or bad.append(n)


d = tempfile.mkdtemp(); fs = []
for i, hz in enumerate((1000, 700)):
    f = f"{d}/{i}.mp4"; fs.append(f)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=gray:s=320x180:r=24:d=90", "-f", "lavfi", "-i", f"sine=frequency={hz}:sample_rate=48000:duration=90",
                    "-c:v", "libx264", "-preset", "ultrafast", "-ac", "2", "-c:a", "aac", "-b:a", "256k", "-shortest", f], check=True)


class Dlg:
    def save_file(self, a, n, k): return f"{d}/out.{k}"


a = Api(d + "/data", notify=lambda e: None, dialogs=Dlg()); a._settings["cache_root"] = a._cache = d + "/cache"; a._set_cad_dir()
a.import_media(fs); a.diag_answer({"video": False, "deform": False, "audio": False}, "light", True)
snd = lambda: [c for t, c in a._ed.timeline.clips() if t.kind == "audio"]
S = TPS
r = [a.do("set_audio", {"clip_id": snd()[0].id, "pts": [[10 * S, 0], [12 * S, -12], [30 * S, -12], [31 * S, 6], [70 * S, -60]]}),
     a.do("set_audio", {"clip_id": snd()[1].id, "db": -6, "fin": S, "fout": 2 * S}), a.do("split", {"t": 58 * S + 7 * a._ed.timeline.frame}),
     a.do("drag_clips", {"clip_ids": [snd()[1].id], "dt": 95 * S, "pt": 170 * S}), a.do("shift_audio", {"clip_ids": [c.id for c in snd()], "d": 2})]
ck("편집", all(x["ok"] for x in r), [x.get("error") for x in r if not x["ok"]])
t = time.time()
while time.time() - t < 300 and a._q.pending(): time.sleep(.3)
tl, by = a._ed.timeline, a._ed.project.media_by_id()
edl = a._audio_edl(tl, by, {m.id: m.sig for m in by.values()}); txt = open(edl, encoding="utf-8").read() if os.path.exists(str(edl)[:250]) else str(edl)
wavs = re.findall(r"^%\d+%(.+?),0,", txt, re.M); ck("재생: 섞은 소리가 준비됨", wavs and all(x.endswith(".wav") and "/mix/" in x for x in wavs), len(wavs))
rd = lambda p: np.frombuffer(wave.open(p).readframes(10 ** 9), "<i2").reshape(-1, 2)[:, 0].astype(np.float32) / 32768
play = np.concatenate([rd(p) for p in wavs])
r = a.export_start("audio", {"fmt": "wav"}); r = r if r["ok"] else a.export_start("wav", {}); ck("내보내기 시작", r["ok"], r.get("error") or "")
t = time.time()
while a._export.state and time.time() - t < 200: time.sleep(.3)
out = rd(f"{d}/out.wav"); n = min(len(out), len(play)); k = np.abs(out[:n] - play[:n])
ck("재생 소리 = 내보낸 소리", abs(len(out) - len(play)) < 200 and k.max() < 2e-3, f"길이 {len(out)}/{len(play)} 가장 큰 차이 {k.max():.5f}")
rms = lambda x, s, w=.05: float(np.sqrt((x[int((s - w / 2) * 48000):int((s + w / 2) * 48000)] ** 2).mean()))
raw = subprocess.run(["ffmpeg", "-v", "error", "-i", fs[0], "-vn", "-f", "f32le", "-ar", "48000", "-"], capture_output=True).stdout; b0 = rms(np.frombuffer(raw, np.float32).reshape(-1, 2)[:, 0], 5)
worst = 0
for c in snd():
    g = next((x.p for x in c.fx if x.kind == "gain"), {}); fade = any(x.kind == "fade" for x in c.fx)
    for q in np.arange(.5, c.dur / S - .5, 1.37):
        if fade and (q < 1.2 or q > c.dur / S - 2.2): continue
        want = float(prep.gain_curve(g["pts"], [c.src_in + q * S])[0]) if g.get("pts") else 10 ** (g.get("db", 0) / 20)
        got = rms(out, c.start / S + q) / b0; worst = max(worst, abs(got - want)); abs(got - want) > .03 and print('  ', c.start / S, c.src_in / S, c.dur / S, q, got, want, g)
ck("선의 높이대로 들림", worst < .03, f"가장 큰 차이 {worst:.4f}배")
print("실패: " + (", ".join(bad) if bad else "없음")); os._exit(bool(bad))
