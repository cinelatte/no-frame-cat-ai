"""NO FRAME CAT 처리 엔진.

창 프로그램은 이 파일의 Job 과 extras 의 저장 기능만 쓰면 된다.

    job = Job([영상1, 영상2, 영상3])          # 2~4개
    seams = job.analyze(progress)             # 이음매마다 후보 목록
    job.preview(0, seams[0][1], "미리보기.mp4")  # 후보 미리보기 (이음매 앞뒤 1초)
    out, info = job.render([seams[0][0], seams[1][0]],
                           options=[{"align": True, "morph": True}, {"align": False, "morph": True}])

자르기: Job(paths, trims=[None, {"start": 0.5, "end": 9.0, "cuts": [[3.0, 3.5]]}, ...]) 처럼 영상마다
쓸 부분을 주면, 자른 결과를 하나의 영상처럼 다룬다 (이음매도 자른 결과에서 찾는다).
"""
import os
import uuid

from . import candidates, morph
from .io import Cancelled, FrameSource, VideoError, Writer, output_path, run
from . import io as _io
from .seam import make_plan
from .trim import Trimmed

SEARCH_SEC = 2.0      # 이음매 후보를 찾는 범위 (앞 영상 끝 / 뒤 영상 앞)
MIN_KEEP_SEC = 0.5    # 가운데 영상에서 최소로 남겨야 하는 길이
FADE_SEC = 1.0        # 색·위치 보정을 푸는 시간
HALF_SEC = 0.1        # 보간 구간의 절반 (30fps 에서 3프레임 -> 6프레임 구간)
AUDIO_FADE = 0.03     # 이음매에서 소리를 겹치는 길이(초)
CUT_FADE = 0.01       # 중간을 잘라낸 자리에서 소리를 겹치는 길이(초) — "틱" 소리 방지
SUFFIX = "NoFrameCat"


def _sub(progress, lo, hi, label):
    if progress is None:
        return None
    return lambda f: progress(label, lo + (hi - lo) * max(0.0, min(1.0, f)))


class Job:
    def __init__(self, paths, trims=None):
        if not 2 <= len(paths) <= 4:
            raise VideoError("영상은 2개에서 4개까지 이어 붙일 수 있습니다.")
        first = FrameSource(paths[0])
        spec = (first.W, first.H, first.fps)
        raw = [first] + [FrameSource(p, spec) for p in paths[1:]]
        trims = list(trims or []) + [None] * len(paths)
        self.sources = [Trimmed(s, trims[k]) for k, s in enumerate(raw)]
        for k, S in enumerate(self.sources):
            if S.n < 2:
                raise VideoError(f"자르고 남은 부분이 너무 짧습니다: {os.path.basename(paths[k])}")
        self.paths = list(paths)
        self.fps = first.fps
        f = float(self.fps)
        self.fade = max(1, round(f * FADE_SEC))
        self.half = max(1, round(f * HALF_SEC))
        self.search = max(2, round(f * SEARCH_SEC))
        self.min_keep = max(2, round(f * MIN_KEEP_SEC))
        self.candidates = [None] * (len(paths) - 1)
        self._ranges = [self._range(k) for k in range(len(paths) - 1)]

    # ---------- 탐색 범위 ----------
    def _ends(self, k):
        """k 번째 영상에서 (앞쪽 탐색 길이, 뒤쪽 탐색 길이)."""
        n = self.sources[k].n
        both = 0 < k < len(self.sources) - 1
        if both:
            s = min(self.search, (n - self.min_keep) // 2)
        else:
            s = min(self.search, n - self.min_keep - 1)
        if s < 2:
            raise VideoError(f"영상이 너무 짧습니다: {os.path.basename(self.paths[k])}")
        head = s if k > 0 else 0
        tail = s if k < len(self.sources) - 1 else 0
        return head, tail

    def _range(self, k):
        A, B = self.sources[k], self.sources[k + 1]
        a_tail = self._ends(k)[1]
        b_head = self._ends(k + 1)[0]
        a_lo = max(1, A.n - a_tail)
        return a_lo, A.last, b_head - 1

    # ---------- 1. 후보 찾기 ----------
    def analyze(self, progress=None, cancel=None):
        """이음매마다 후보 목록을 찾는다. 각 후보에는 a, b, score, grade 와
        잘라내는 길이(cut_a_sec: 앞 영상 끝에서, cut_b_sec: 뒤 영상 앞에서)가 들어 있다."""
        m = len(self._ranges)
        for k, (a_lo, a_hi, b_hi) in enumerate(self._ranges):
            cb = _sub(progress, k / m, (k + 1) / m, f"이음매 {k + 1} 후보 찾는 중")
            cands = candidates.find(self.sources[k], self.sources[k + 1], a_lo, a_hi, b_hi, progress=cb,
                                    cancel=cancel)
            for c in cands:
                c["seam"] = k
                c["cut_a_sec"] = round((self.sources[k].last - c["a"]) / float(self.fps), 2)
                c["cut_b_sec"] = round((c["b"] + 1) / float(self.fps), 2)
            self.candidates[k] = cands
        if progress:
            progress("후보 찾기 완료", 1.0)
        return self.candidates

    # ---------- 2. 계획 ----------
    def _plans(self, choices, options, method):
        plans = []

        def proc(k, n):
            f = self.sources[k].get(n)
            return plans[k - 1].correct_b(f, n) if k > 0 else f

        for k, c in enumerate(choices):
            A, B = self.sources[k], self.sources[k + 1]
            start = plans[k - 1].b + 1 if k > 0 else 0
            if not (start < c["a"] <= A.last and 0 <= c["b"] < B.last):
                raise VideoError(f"이음매 {k + 1} 의 지점이 영상 범위를 벗어났습니다.")
            o = {"color": True, "align": True, "morph": True}
            o.update((options or [{}] * len(choices))[k] or {})
            plans.append(make_plan(lambda n, k=k: proc(k, n), B.get, c["a"], c["b"], A.last, B.last,
                                   do_color=o["color"], do_align=o["align"], do_morph=o["morph"],
                                   fade=self.fade, half=self.half, method=method))
        return plans, proc

    @staticmethod
    def _frame(plans, proc, k, n):
        """k 번째 영상 n 번 프레임이 결과 영상에 나가는 모습 (보간 포함)."""
        if k < len(plans):                      # 뒤 이음매의 보간 구간 (앞쪽)
            p = plans[k]
            mix = p.mix_at(n - p.a)
            if mix is not None:
                d = n - p.a
                return morph.between(proc(k, n), proc(k + 1, p.b + d), mix, p.method)
        if k > 0:                               # 앞 이음매의 보간 구간 (뒤쪽)
            p = plans[k - 1]
            d = n - p.b
            mix = p.mix_at(d)
            if mix is not None and d > 0:
                return morph.between(proc(k - 1, p.a + d), proc(k, n), mix, p.method)
        return proc(k, n)

    # ---------- 3. 저장 ----------
    def render(self, choices, options=None, out_path=None, progress=None, method="rife", cancel=None):
        """고른 후보로 이어 붙여 저장한다.

        choices: 이음매마다 고른 후보 (analyze 가 돌려준 것)
        options: 이음매마다 {"align": bool, "morph": bool, "color": bool} (생략하면 모두 켬)
        돌려주는 값: (저장한 파일 경로, 이음매별 처리 정보)
        """
        if len(choices) != len(self.sources) - 1:
            raise VideoError("이음매마다 지점을 하나씩 골라야 합니다.")
        if progress:
            progress("준비 중", 0.0)
        plans, proc = self._plans(choices, options, method)
        out_path = out_path or output_path(self.paths[0], SUFFIX, ".mp4")
        segs = []
        for k, S in enumerate(self.sources):
            f0 = plans[k - 1].b + 1 if k > 0 else 0
            f1 = plans[k].a if k < len(plans) else S.last
            segs.append((k, f0, f1))
        total = sum(f1 - f0 + 1 for _, f0, f1 in segs)
        tmp = os.path.join(os.path.dirname(os.path.abspath(out_path)), f".nfc_{uuid.uuid4().hex[:8]}.mp4")
        first = self.sources[0].info
        w = Writer(tmp, self.sources[0].W, self.sources[0].H, self.fps, first["vbitrate"], first["color"])
        try:
            done = 0
            for k, f0, f1 in segs:
                for n in range(f0, f1 + 1):
                    if cancel is not None and cancel.is_set():
                        w.close_quietly()
                        raise Cancelled()
                    w.write(self._frame(plans, proc, k, n))
                    done += 1
                    if progress and done % 10 == 0:
                        progress("이어 붙이는 중", 0.95 * done / total)
            w.close()
            if progress:
                progress("소리 합치는 중", 0.96)
            self._mux(tmp, segs, out_path, total)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
            for S in self.sources:
                S.close()
        if progress:
            progress("완료", 1.0)
        return out_path, [p.info for p in plans]

    def preview_frames(self, k, cand, seconds=1.0, option=None, method="opencv", size=None):
        """미리보기용 프레임 목록과 이음매 위치(뒤 영상 첫 프레임의 순번)를 돌려준다.

        미리보기는 빠르게 보여 주는 것이 목적이라 보간은 기본으로 OpenCV 방식을 쓰고,
        앞 영상은 다른 이음매의 보정 없이 원본 그대로 쓴다.
        """
        import cv2
        A, B = self.sources[k], self.sources[k + 1]
        s = max(1, round(float(self.fps) * seconds))
        o = {"color": True, "align": True, "morph": True}
        o.update(option or {})
        plan = make_plan(A.get, B.get, cand["a"], cand["b"], A.last, B.last,
                         do_color=o["color"], do_align=o["align"], do_morph=o["morph"],
                         fade=self.fade, half=self.half, method=method)
        proc = lambda kk, n: A.get(n) if kk == 0 else plan.correct_b(B.get(n), n)
        f0, f1 = max(0, cand["a"] - s + 1), cand["a"]
        g0, g1 = cand["b"] + 1, min(B.last, cand["b"] + s)
        out = []
        for kk, lo, hi in ((0, f0, f1), (1, g0, g1)):
            for n in range(lo, hi + 1):
                f = self._frame([plan], proc, kk, n)
                if size:
                    f = cv2.resize(f, size, interpolation=cv2.INTER_AREA)
                out.append(f)
        return out, f1 - f0 + 1, plan.info, (f0, f1, g0, g1)

    def preview(self, k, cand, out_path, seconds=1.0, option=None, method="opencv"):
        """이음매 k 를 후보 cand 로 이었을 때 앞뒤 seconds 초를 짧은 영상 파일로 만든다 (소리 포함)."""
        A = self.sources[k]
        frames, _, info, (f0, f1, g0, g1) = self.preview_frames(k, cand, seconds, option, method)
        tmp = out_path + ".tmp.mp4"
        w = Writer(tmp, A.W, A.H, self.fps, A.info["vbitrate"], A.info["color"])
        for f in frames:
            w.write(f)
        w.close()
        B = self.sources[k + 1]
        saved = self.sources
        self.sources = [A, B]
        try:
            self._mux(tmp, [(0, f0, f1), (1, g0, g1)], out_path, (f1 - f0 + 1) + (g1 - g0 + 1))
        finally:
            self.sources = saved
            if os.path.exists(tmp):
                os.remove(tmp)
        return out_path, info

    # ---------- 소리 ----------
    def _mux(self, video, segs, out_path, total_frames):
        """영상에 소리를 붙인다. 구간마다 원본 소리를 잘라 이어 붙이고, 이음매에서는 AUDIO_FADE 초,
        중간을 잘라낸 자리에서는 CUT_FADE 초 겹친다. segs 의 번호는 자른 결과 기준이다."""
        fps = float(self.fps)
        pieces = []                                  # (영상 k, 원본 시작 초, 원본 끝 초, 앞과 겹치는 길이)
        for idx, (k, f0, f1) in enumerate(segs):
            S = self.sources[k]
            parts_k = S.pieces(f0, f1) if hasattr(S, "pieces") else [(f0, f1)]
            for j, (r0, r1) in enumerate(parts_k):
                d = 0.0 if (idx == 0 and j == 0) else (CUT_FADE if j > 0 else AUDIO_FADE)
                pieces.append((k, r0 / fps, (r1 + 1) / fps, d))
        auds = [self.sources[k].info["audio"] for k, _, _, _ in pieces]
        if not any(auds):
            run([_io.FFMPEG, "-v", "error", "-y", "-i", video, "-c", "copy", "-movflags", "+faststart",
                 out_path], check=True)
            return
        sr = next(a["sample_rate"] for a in auds if a)
        inputs, parts = [], []
        for idx, (k, t0, t1, d_in) in enumerate(pieces):
            lead = min(d_in / 2, t0) if d_in else 0.0
            if idx < len(pieces) - 1:
                d_out, nt0 = pieces[idx + 1][3], pieces[idx + 1][1]
                tail = d_out - min(d_out / 2, nt0)
            else:
                tail = 0.0
            s, e = t0 - lead, t1 + tail
            if auds[idx]:
                inputs += ["-i", self.sources[k].path]
                parts.append(f"[{len(inputs) // 2}:a]atrim=start={s:.6f}:end={e:.6f},asetpts=PTS-STARTPTS,"
                             f"aresample={sr},aformat=sample_fmts=fltp:channel_layouts=stereo,"
                             f"apad=whole_dur={e - s:.6f}[s{idx}]")
            else:
                parts.append(f"anullsrc=r={sr}:cl=stereo,atrim=duration={e - s:.6f}[s{idx}]")
        cur = "s0"
        for idx in range(1, len(pieces)):
            parts.append(f"[{cur}][s{idx}]acrossfade=d={pieces[idx][3]}:c1=tri:c2=tri[x{idx}]")
            cur = f"x{idx}"
        dur = total_frames / fps
        parts.append(f"[{cur}]apad,atrim=duration={dur:.6f}[aout]")
        run([_io.FFMPEG, "-v", "error", "-y", "-i", video] + inputs +
            ["-filter_complex", ";".join(parts), "-map", "0:v", "-map", "[aout]", "-c:v", "copy",
             "-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart", out_path], check=True)
