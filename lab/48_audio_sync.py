"""소리 자리 시험: 소리 없는 cut2 + cut3를 줄여 이은 뒤 섞은 소리 조각 길이·녹음한 소리 자리, 짧게 남은 옛 조각 바로잡기,
재생기가 어긋난 영상 속 소리를 틀지 않는지 본다 (실제 mpv)."""
import os, sys, time, tempfile, shutil, subprocess, numpy as np, wave
sys.path.insert(0, "/home/claude/no-frame-cat-ai/app"); os.environ["NFC_SEAM_AUTO"] = "0"
import mpv
from nfcedit.api import Api
from nfcedit import prep
from nfcedit.player import MpvViewer
from nfcore import resolve
from nfcore.time import TPS
F = TPS // 24
fails = []
def check(ok, what):
    print(("  ✓ " if ok else "  ✗ ") + what); (None if ok else fails.append(what))
def rec(edl, out):
    open("/tmp/x.edl", "w").write(edl)
    pl = mpv.MPV(vo="null", ao="pcm", ao_pcm_file=out, untimed=True, audio_format="s16", audio_samplerate=48000, audio_channels="stereo")
    pl.play("/tmp/x.edl"); pl.wait_for_playback(); pl.terminate()
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", out, "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], capture_output=True).stdout
    return np.frombuffer(r, np.int16).astype(np.float32) / 32768
def mono(path, t0=0, d=30):
    r = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t0), "-t", str(d), "-i", path, "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], capture_output=True).stdout
    return np.frombuffer(r, np.int16).astype(np.float32) / 32768
api = Api(tempfile.mkdtemp(prefix="fa_"), notify=lambda e: None)
w = tempfile.mkdtemp(); ps = []
for i, f in enumerate(['1bf021af-scene9_cut2_1080', '8ff172fa-scene9_cut3_1080']):
    q = os.path.join(w, f'c{i+1}.mp4'); shutil.copy('/mnt/user-data/uploads/' + f + '.mp4', q); ps.append(q)
api.import_media(ps); api._prepare_black()
with api._lock:
    tl = api._ed.timeline; a, b = tl.tracks[0].clips
    api._ed.do("set_nfc_seam", left=a.id, right=b.id, a_end=a.src_in + a.dur - 25 * F, b_start=b.src_in + 14 * F, p={"method": "hardcut"}, media_dur=api._ed.media_dur())
def state():
    p = api._ed.project; tl = p.timeline
    return p, tl, p.media_by_id(), {m.id: m.sig for m in p.media}
def chunks_ok():
    p, tl, by, sigs = state(); lay = resolve.audio_layout(tl)
    return [prep.chunk_ok(prep.chunk_path(api._cache, prep.chunk_key(prep.chunk_segs(lay, t0, n), t0, n, sigs)), n) for _, t0, n in prep.chunks(tl.end)]
api._reload()
for _ in range(120):
    if all(chunks_ok()): break
    time.sleep(0.5)
check(all(chunks_ok()), "섞은 소리 조각이 모두 정확한 길이로 만들어짐")
p, tl, by, sigs = state()
lay = resolve.audio_layout(tl)
for _, t0, n in prep.chunks(tl.end):
    path = prep.chunk_path(api._cache, prep.chunk_key(prep.chunk_segs(lay, t0, n), t0, n, sigs))
    with wave.open(path) as ww: print(f"  조각 {t0/TPS:.0f}초~: {ww.getnframes()/48000:.4f}초 (기대 {n/TPS:.4f}초)")
mixed = api._audio_edl(tl, by, sigs)
x = rec(mixed, "/tmp/m1.wav")
cut = 7.0
print(f"  타임라인 {tl.end/TPS:.3f}초 · 녹음 {len(x)/8000:.3f}초")
check(abs(len(x) / 8000 - tl.end / TPS) < 0.05, "녹음 길이 = 타임라인 길이")
check(10 * np.log10((x[:int((cut - 0.05) * 8000)] ** 2).max() + 1e-12) < -90, "cut2 동안(0~7초) 소리 없음")
src = mono(ps[1], 14 / 24)
seg = x[int(cut * 8000):]
L = min(len(seg), len(src)) - 800
c = [float(np.dot(seg[400:L], src[400 + d:L + d])) if d >= 0 else float(np.dot(seg[400 - d:L], src[400:L + d])) for d in range(-160, 161, 2)]
lag = (np.argmax(c) * 2 - 160) / 8
print(f"  cut3 소리 어긋남 {lag:.2f}ms")
check(abs(lag) <= 2, "cut3 대사가 cut3 시작(7.0초)에 맞음")
# 예전에 잘못 만들어진 짧은 조각이 남아 있을 때
_, t0, n = prep.chunks(tl.end)[0]
path0 = prep.chunk_path(api._cache, prep.chunk_key(prep.chunk_segs(lay, t0, n), t0, n, sigs))
good = open(path0, "rb").read()
subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", "0", "-t", "3.042646", "-i", ps[1], "-vn", "-ac", "2", "-ar", "48000", "-c:a", "pcm_s16le", path0])
check(not prep.chunk_ok(path0, n), "짧게 남은 옛 조각은 쓰지 않음")
fb = api._audio_edl(tl, by, sigs)
check("mix" not in fb, "그동안은 대신 틀 소리 목록(자리 맞춤)으로")
api._queue_prep(p)
for _ in range(60):
    if prep.chunk_ok(path0, n): break
    time.sleep(0.5)
check(prep.chunk_ok(path0, n) and open(path0, "rb").read() == good, "짧은 조각을 다시 만들어 바로잡음")
# 실제 재생기: 바깥 소리를 고르는지, 소리 목록을 열지 못하면 영상 속 소리 대신 무음인지
v = MpvViewer(mpv, None, "t", lambda e: None, os.path.join(api._cache, "edl"), F)
video = resolve.mpv_edl(resolve.video_segments(tl, sigs), lambda g: by[g.ref].path, api._gap)
v.load(tl.end, video, api._audio_edl(tl, by, sigs))
sel = [t for t in v.p.track_list if t["type"] == "audio" and t.get("selected")]
check(len(sel) == 1 and sel[0].get("external"), "재생기가 섞은 소리(바깥 소리)를 고름")
v.load(tl.end, video, "# mpv EDL v0\n%9%/no/x.wav,0,5\n")
time.sleep(0.5)
sel = [t for t in v.p.track_list if t["type"] == "audio" and t.get("selected")]
check(not sel, "소리 목록을 열지 못하면 영상 속(어긋난) 소리를 틀지 않음")
v.p.terminate(); api._close()
print("실패: " + ", ".join(fails) if fails else "모두 통과")
