"""자르기: 영상 한 개에서 쓸 부분만 남긴 것처럼 보이게 하는 읽기 도구.

자르기 정보는 초 단위로 받는다 (영상 순서가 바뀌어 초당 프레임 수가 달라져도 그대로 쓰기 위해).

    {"start": 0.5, "end": 9.0, "cuts": [[3.0, 3.5], [6.25, 6.5]]}

start 부터 end 까지 남기고, cuts 의 구간들은 뺀다 (구간은 [시작, 끝) — 끝 시각은 포함하지 않음).
프레임은 그 프레임의 가운데 시각이 남기는 구간 안에 있으면 남긴다.

Trimmed 는 FrameSource 와 같은 모양(n, last, get, W, H, fps, info, path, close)으로 쓸 수 있고,
번호는 남긴 프레임만 0, 1, 2, … 로 다시 매긴다.
"""
import bisect


def normalize(trim):
    """자르기 정보를 정리한다. 아무것도 자르지 않으면 None."""
    if not trim:
        return None
    s = max(0.0, float(trim.get("start") or 0.0))
    e = trim.get("end")
    e = float(e) if e is not None else None
    cuts = []
    for c in trim.get("cuts") or []:
        a, b = sorted((float(c[0]), float(c[1])))
        if b - a > 1e-6:
            cuts.append([a, b])
    cuts.sort()
    merged = []
    for a, b in cuts:
        if merged and a <= merged[-1][1] + 1e-6:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    if s <= 1e-6 and e is None and not merged:
        return None
    return {"start": s, "end": e, "cuts": merged}


def kept_frames(trim, n, fps):
    """남기는 프레임 번호들을 [(r0, r1), ...] (r1 포함) 구간으로 돌려준다."""
    fps = float(fps)
    t = normalize(trim)
    if t is None:
        return [(0, n - 1)] if n > 0 else []
    end = t["end"] if t["end"] is not None else float("inf")

    def keep(i):
        c = (i + 0.5) / fps
        if c < t["start"] or c >= end:
            return False
        return not any(a <= c < b for a, b in t["cuts"])

    out, run = [], None
    for i in range(n):
        if keep(i):
            if run is None:
                run = [i, i]
            else:
                run[1] = i
        elif run is not None:
            out.append(tuple(run))
            run = None
    if run is not None:
        out.append(tuple(run))
    return out


class Trimmed:
    """FrameSource 위에 자르기를 씌운 것. 원본 프레임 번호는 real(n) 으로 얻는다."""

    def __init__(self, src, trim):
        self.src = src
        self.ranges = kept_frames(trim, src.n, src.fps)
        self._starts = []
        acc = 0
        for r0, r1 in self.ranges:
            self._starts.append(acc)
            acc += r1 - r0 + 1
        self.n = acc
        self.last = acc - 1
        self.W, self.H, self.fps = src.W, src.H, src.fps
        self.info, self.path = src.info, src.path
        self.trimmed = self.ranges != [(0, src.n - 1)]

    def real(self, n):
        n = int(min(max(n, 0), self.last))
        k = bisect.bisect_right(self._starts, n) - 1
        return self.ranges[k][0] + (n - self._starts[k])

    def get(self, n):
        return self.src.get(self.real(n))

    def pieces(self, f0, f1):
        """남긴 번호 f0~f1 (포함) 을 원본 번호의 연속 구간들 [(r0, r1), ...] 로 나눈다."""
        out = []
        n = f0
        while n <= f1:
            k = bisect.bisect_right(self._starts, n) - 1
            r0, r1 = self.ranges[k]
            seg_end = self._starts[k] + (r1 - r0)
            m = min(f1, seg_end)
            out.append((r0 + (n - self._starts[k]), r0 + (m - self._starts[k])))
            n = m + 1
        return out

    def close(self):
        self.src.close()
