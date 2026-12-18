"""편집기 컷 연결 처리 ↔ NO FRAME CAT 0.1.13 엔진 저장 결과 맞대기.

같은 두 영상, 같은 후보·옵션으로
  (가) 0.1.13 엔진이 저장할 프레임 순서 (engine.Job._tracks/_frame_at — render()가 쓰는 그대로)
  (나) 편집기 방식: 앞 클립(처리 구간 전까지 원본) + 처리 구간 영상 + 뒤 클립(색감 맞춤만)
을 프레임마다 비교한다. 다르면 몇 번째 프레임이 얼마나 다른지 적는다.

python3 lab/40_seam_vs_0113.py A.mp4 B.mp4 [방법...]
"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
import numpy as np  # noqa: E402

from nfcedit import seamwork as sw  # noqa: E402
from nfcore.time import TPS  # noqa: E402


def engine_frames(sj, plan):
    """0.1.13 render()와 같은 순서의 프레임들."""
    job = sj.job
    proc = sj.proc(plan)
    for k, f0, f1, pos in job._tracks([plan]):
        for x in pos:
            yield job._frame_at([plan], proc, k, x, "opencv")


def engine_count(sj, plan):
    return sum(len(pos) for *_, pos in sj.job._tracks([plan]))


def editor_frames(sj, dec):
    """편집기 타임라인이 틀 프레임들: 앞 클립 a_end까지, 뒤 클립 b_start부터. 처리 구간은 덮는다."""
    p = dec["plan"]
    a_len = sw.frames(dec["a_end"]) - sj.a0             # 앞 클립 길이 (프레임)
    b_from = sw.frames(dec["b_start"]) - sj.b0          # 뒤 클립 시작 (엔진 번호)
    b_len = sj.B.n - b_from
    pre, post = len(dec["a_pos"]), len(dec["b_pos"])
    gfx = sj.b_grade(dec)

    def gen():
        for i in range(a_len - pre):
            yield sj.get_a(i)
        yield from sj.zone_frames(dec, "opencv")
        for i in range(b_from + post, b_from + b_len):
            f = sj.B.get(i)
            yield gfx(f, sj.b0 + i) if gfx else f
    return gen(), a_len, b_len


def psnr(a, b):
    d = np.mean((a.astype(np.float32) - b.astype(np.float32)) ** 2)
    return 99.0 if d < 1e-9 else 10 * np.log10(255 ** 2 / d)


def run(a, b, keys):
    from nfc import io as nio
    ia, ib = nio.probe(a), nio.probe(b)
    ra = (0, int(round(ia["n"] / float(ia["fps"]) * TPS)))
    rb = (0, int(round(ib["n"] / float(ib["fps"]) * TPS)))
    t = time.time()
    sj = sw.SeamJob(a, ra, b, rb)
    res = sj.analyze()
    print(f"\n== {os.path.basename(a)} + {os.path.basename(b)}  (분석 {time.time() - t:.1f}초)")
    print("  종류:", res["kind"].get("hardcut"), " 후보:",
          [(c["kind"], c.get("a"), c.get("b"), c.get("grade")) for c in res["cands"][:4]])
    ms = sw.methods(sj, res)
    print("  추천 순서:", [m["key"] for m in ms])
    for m in ms:
        if keys and m["key"] not in keys:
            continue
        if m["key"] == "plain":
            continue
        cand = sj._raw[m["pick"]] if m["pick"] is not None else sw.hardcut_cand(sj)
        t = time.time()
        dec = sj.decide(cand, m["opts"])
        n_eng = engine_count(sj, dec["plan"])
        ed, a_len, b_len = editor_frames(sj, dec)
        n_ed = a_len + b_len
        worst, cnt = (99.0, -1), 0
        for i, (x, y) in enumerate(zip(engine_frames(sj, dec["plan"]), ed)):
            worst, cnt = min(worst, (psnr(x, y), i)), cnt + 1
        info = dec["info"]
        print(f"  [{m['key']}] 엔진 {n_eng}장 / 편집기 {n_ed}장 (비교 {cnt}장) (앞 {a_len} + 뒤 {b_len}), "
              f"처리 구간 앞 {len(dec['a_pos'])} 뒤 {len(dec['b_pos'])}, 속도 {dec['ramp']}, "
              f"blend {info.get('blend')}, ghost {info.get('ghost_px')}, 최저 PSNR {worst[0]:.1f}dB @{worst[1]} "
              f"({time.time() - t:.1f}초)")
        assert n_eng == n_ed == cnt, "길이가 다릅니다"
        assert worst[0] > 60, "프레임이 다릅니다"
    sj.close()


if __name__ == "__main__":
    sw.setup(ffmpeg="ffmpeg", ffprobe="ffprobe")
    run(sys.argv[1], sys.argv[2], set(sys.argv[3:]))
