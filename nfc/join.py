"""영상 두 개를 이음매 하나로 이어 붙인다 (1단계 시험용. 2단계에서 3~4개 연결로 넓힌다)."""
import os
import subprocess
import tempfile

from . import seam
from .io import Writer, probe, read_frames

AUDIO_FADE = 0.03   # 소리를 겹치는 길이(초)


def join_two(a_path, b_path, i, j, out_path, *, before=None, after=None, fade=30, half=3,
             do_color=True, do_align=True, do_morph=True, plain=False,
             morph_method="rife"):
    """A 를 i 번 프레임까지 쓰고, B 를 j+1 번 프레임부터 이어 붙여 저장한다.

    before/after 를 주면 이음매 앞 before 프레임, 뒤 after 프레임만 잘라서 저장한다 (비교용).
    plain=True 이면 아무 처리 없이 A 전체 + B 전체를 붙인다.
    """
    ia, ib = probe(a_path), probe(b_path)
    W, H, fps = ia["w"], ia["h"], ia["fps"]
    last_a, last_b = ia["n"] - 1, ib["n"] - 1
    if plain:
        i, j = last_a, -1
    a_start = 0 if before is None else max(0, i - before + 1)
    b_end = last_b if after is None else min(last_b, j + after)
    info = {}

    tmp = tempfile.mktemp(suffix=".mp4", dir=os.path.dirname(out_path) or ".")
    w = Writer(tmp, W, H, fps)
    if plain:
        for f in read_frames(a_path, a_start, i - a_start + 1):
            w.write(f)
        for f in read_frames(b_path, 0, b_end + 1):
            w.write(f)
    else:
        # 이음매 근처 프레임만 메모리에 올린다
        a0 = max(a_start, i - half - 2)
        A = read_frames(a_path, a0, last_a - a0 + 1)
        nb = min(last_b - j, fade + half + 2)
        B = read_frames(b_path, max(0, j - half - 2), j - max(0, j - half - 2) + nb + 1)
        b0 = max(0, j - half - 2)
        n_after = min(nb, b_end - j)
        head, tail, info = seam.render(lambda n: A[n - a0], lambda n: B[n - b0], i, j, last_a,
                                       n_after, do_color=do_color, do_align=do_align,
                                       do_morph=do_morph, fade=fade, half=half,
                                       morph_method=morph_method)
        if a0 > a_start:
            for f in read_frames(a_path, a_start, a0 - a_start):
                w.write(f)
        for n in range(a0, i + 1):
            w.write(head.get(n, A[n - a0]))
        for f in tail:
            w.write(f)
        rest = b_end - (j + n_after)
        if rest > 0:
            for f in read_frames(b_path, j + n_after + 1, rest):
                w.write(f)
    w.close()

    # 소리: 이음매에서 아주 짧게 겹쳐서 잇는다
    x = AUDIO_FADE / 2
    ta0, ta1 = a_start / fps, (i + 1) / fps
    tb0, tb1 = (j + 1) / fps, (b_end + 1) / fps
    lead = min(x, tb0)                      # 뒤 영상 소리를 조금 일찍 시작
    fc = (f"[1:a]atrim={ta0}:{ta1 + (AUDIO_FADE - lead)},asetpts=PTS-STARTPTS[a];"
          f"[2:a]atrim={tb0 - lead}:{tb1},asetpts=PTS-STARTPTS[b];"
          f"[a][b]acrossfade=d={AUDIO_FADE}:c1=tri:c2=tri[o]")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", tmp, "-i", a_path, "-i", b_path,
                    "-filter_complex", fc, "-map", "0:v", "-map", "[o]", "-c:v", "copy",
                    "-c:a", "aac", "-b:a", "256k", "-shortest", out_path], check=True)
    os.remove(tmp)
    return info
