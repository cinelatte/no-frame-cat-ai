"""맞대결용 이음새: 가르칠 때 쓰지 않은 컷을 둘로 자르고, 뒤쪽을 '다시 만든 영상'처럼 바꾼 뒤(크기·얼굴 모양·질감·밝기·빠르기, 시간이 갈수록 더 다르게)
진짜 NFC(이음새 엔진)에게 이어 보게 한다. 원래 이어진 장면을 알고 있으므로 방법마다 얼마나 어색한지 정답을 잴 수 있다.
    python lab/eye/duel_make.py <컷 폴더> <결과 폴더> <컷 번호,…> <컷마다 몇 곳> [씨앗]"""
import json, logging, os, subprocess, sys, tempfile, time, types
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [HERE, os.path.join(HERE, "..", "..", "app")]
import cv2, numpy as np  # noqa: E402,E401
import synth as S  # noqa: E402
from nfcedit import seamscore as sc, seamwork as sw  # noqa: E402
from nfcedit.seams import SeamDesk  # noqa: E402
sw.setup(ffmpeg="ffmpeg", ffprobe="ffprobe"); D, O, IDS, PER = sys.argv[1], sys.argv[2], sys.argv[3].split(","), int(sys.argv[4]); SEED = int(sys.argv[5]) if len(sys.argv) > 5 else 0; os.makedirs(O, exist_ok=True)
CUTS = {"12": 26, "13": 29, "15": 8, "22": 10}; W, H = 960, 540; names = {n[:2]: n for n in os.listdir(D)}


def write(p, fr):
    q = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", "24", "-i", "-", "-c:v", "libx264", "-crf", "12", "-preset", "veryfast", "-pix_fmt", "yuv420p", p], stdin=subprocess.PIPE)
    for f in fr: q.stdin.write(f.tobytes())
    q.stdin.close(); q.wait()


def warp(f, B, k):                                   # synth.Other를 색 있는 960x540 화면에
    s = 1 + (B.s - 1) * k; w = cv2.resize(B.w, (W, H)) * 2; gx, gy = np.meshgrid(np.arange(W, dtype=np.float32), np.arange(H, dtype=np.float32))
    o = cv2.remap(f, (gx - W / 2) / s + W / 2 - B.dx * 2 * k + w[..., 0] * k, (gy - H / 2) / s + H / 2 - B.dy * 2 * k + w[..., 1] * k, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REFLECT_101).astype(np.float32)
    if B.soft * 2 * k > .2: o = cv2.GaussianBlur(o, (0, 0), B.soft * 2 * k)
    return np.clip(o * (1 + (B.gain - 1) * k) + B.bias * k, 0, 255).astype(np.uint8)


for cid in IDS:
    r = np.random.default_rng(SEED * 1000 + int(cid)); src = cv2.VideoCapture; p = os.path.join(D, names[cid]); full = [0, sw.conform_frames(p) * sw.FRAME]; j = sw.SeamJob(p, full, p, full); n = j.A.n; lo = CUTS.get(cid, 0) + 34; hi = n - 44
    if hi - lo < 4: print(cid, "짧음"); continue
    for z in range(PER):
        name = f"{cid}_{SEED}_{z}"
        if os.path.exists(f"{O}/{name}.json"): continue
        t = int(r.integers(lo, hi)); ja, jb = (int(r.integers(0, 13)), int(r.integers(0, 13))) if r.random() < .75 else (0, -int(r.integers(2, 8))); q0, q1, sp = float(r.choice([.15, .3, .6, .9])), float(r.uniform(0, .5)), float(r.choice([1, 1, 1, .9, 1.12])); B = S.Other(r, 1.0)
        # 앞: t+ja 까지 · 뒤: t-jb 부터 (jb가 음수면 그만큼 비어 있어 꼭 맞는 자리가 없다)
        a0 = max(0, t - 66); A = [cv2.resize(j.A.get(i), (W, H), interpolation=cv2.INTER_AREA) for i in range(a0, min(n, t + ja))]; tb = [t - jb + i * sp for i in range(80) if t - jb + i * sp < n - 1]; kb = [q0 + q1 * i / 24 for i in range(len(tb))]
        def at(x):
            i = int(x); f = x - i; u = cv2.resize(j.A.get(i), (W, H), interpolation=cv2.INTER_AREA)
            if f < .12 or f > .88: return u if f < .5 else cv2.resize(j.A.get(i + 1), (W, H), interpolation=cv2.INTER_AREA)
            from nfc import morph; return morph.between(u, cv2.resize(j.A.get(i + 1), (W, H), interpolation=cv2.INTER_AREA), f, "opencv")
        BB = [warp(at(x), B, k) for x, k in zip(tb, kb)]; w = tempfile.mkdtemp(prefix="du_"); pa, pb = w + "/a.mp4", w + "/b.mp4"; write(pa, A); write(pb, BB); t0 = time.time()
        api = types.SimpleNamespace(_cache=w, _log=logging.getLogger("x")); desk = SeamDesk.__new__(SeamDesk); desk.api, desk.rife = api, False; ra, rb = [0, len(A) * sw.FRAME], [0, len(BB) * sw.FRAME]
        try:
            sj = sw.SeamJob(pa, ra, pb, rb); sj.keep_frames(); res = sj.analyze(); data = {"cands": res["cands"], "kind": res["kind"], "raw": [sw._clean(c) for c in sj._raw], "full": True}; desk._sync(sj, data); sj._raw = data["raw"]; vs = sw.variants(data); rows = []; keep = {}
            for v in vs:
                if v["key"] in ("plain", "hardcut"): continue
                if v.get("more"): desk._more_fit(sj, data, v["pick"])
                dec, fu = desk._decide(sj, data, v, ra, rb, full=True); fr, z0, z1 = sj.timeline_frames(fu, pad=24); cut = z0 + len(fu["a_pos"]); sm = [sc.small(f) for f in fr]
                s, z00, z11 = sc.trim_cuts(sm, z0, z1); score = sc.score(s, z00, z11); chk = sc.check(s, z00, z11, cut=z00 + len(fu["a_pos"])); gh = sj.ghost(fu)
                if sc.ghosted(gh): chk.update({"pass": False, "ghost": gh["area"]})
                h = len(rows); keep[str(h)] = np.stack(sm); a_n, b_n = dec["a_end"] // sw.FRAME, dec["b_start"] // sw.FRAME      # 앞 a_n장까지, 뒤 b_n장부터
                rows.append(dict(v, id=h, score=score, check=chk, ghost=gh, z0=z0, z1=z1, cut=cut, a_n=a_n, b_n=b_n, dec={"a_end": dec["a_end"], "b_start": dec["b_start"]}, info={"overlap": (dec["info"].get("overlap_frames") or 0)}))
            ms = SeamDesk._ranking(rows, res["kind"]); sj.close()
        except Exception as e:  # noqa: BLE001
            print(name, "실패", type(e).__name__, str(e)[:80]); continue
        for k, m in enumerate(ms): rows[m["vi"]]["rank57"] = k
        np.savez(f"{O}/{name}.npz", **keep); json.dump({"name": name, "cid": cid, "t": t, "a0": a0, "tb": tb, "kb": kb, "ja": ja, "jb": jb, "sp": sp, "q0": q0, "B": {"s": B.s, "dx": B.dx, "dy": B.dy, "gain": B.gain, "bias": B.bias, "soft": B.soft, "w": B.w[::6, ::6].round(2).tolist()}, "hard": bool(res["kind"].get("hardcut")), "rows": rows}, open(f"{O}/{name}.json", "w"), ensure_ascii=False, default=float)
        print(name, f"ja{ja} jb{jb} q{q0} 빠르기{sp}", len(rows), "개", round(time.time() - t0), "초", rows[ms[0]["vi"]]["label"], ms[0]["ok"], flush=True)
    j.close()
