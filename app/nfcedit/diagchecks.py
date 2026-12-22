"""진단 검사 (5단계): 측정값(diagprobe)을 보고 문제와 바로 쓸 수 있는 고침을 낸다.

화면: 흰 번쩍 프레임(빼기) · 시작·끝의 거의 빈 어두운 프레임(잘라 내기) · 모양이 갑자기 바뀌는 프레임(표시만, 확신 정도와 함께)
소리: 컷에서 소리 끊김(0.1초 겹쳐 잇기) · 디지털 무음(주변 소리로 메우기) · 짧게 튀는 소리(비슷한 배경 소리로 덮기 / 무음)
컷 연결(이음매 겹침)·색감 차이·정지 구간·프레임 정리는 컷 체크리스트가 맡는다 (목록에는 한 줄로 모아 보여 줌).
"""
from __future__ import annotations

import numpy as np

from nfcore import diagnose as dg
from nfcore.diagnose import Finding, Fix, fid
from nfcore.time import TPS

from .diagprobe import HOP, ASR, f2t

GROUPS = {"video": ("flash", "dark"), "deform": ("deform",), "audio": ("adrop", "silence", "pop")}
F24 = TPS // 24


def _used_media(project, kind):
    seen = set()
    for tr, c in project.timeline.clips():
        if tr.kind == kind and c.media and c.media not in seen and c.kind == "media":
            seen.add(c.media)
            yield c.media


def _m(project, mid):
    return project.media_by_id().get(mid)


_MEMO = {}


class _One:
    """소재 하나만 쓰는 것처럼 보이는 프로젝트 (소재마다 따로 기억해 두려고)."""

    def __init__(self, project, pair):
        self.project, self.pair, self.timeline = project, pair, self

    def media_by_id(self):
        return self.project.media_by_id()

    def clips(self):
        return (self.pair,)


def media_only(kind):
    """소재 측정값만 보는 검사: 소재마다 한 번만 계산해 둔다. 편집하거나 다른 소재의 측정이 끝나도 다시 하지 않는다
    (중간본 45: 50개를 넣으면 하나 잴 때마다 모두 다시 계산해 화면이 1초 넘게 멈췄다)."""
    def deco(fn):
        def run(project, probe):
            by, out, seen = project.media_by_id(), [], set()
            for tr, c in project.timeline.clips():
                if tr.kind != kind or not c.media or c.media in seen or c.kind != "media" or c.media not in by:
                    continue
                seen.add(c.media)
                m = by[c.media]
                key = (fn.__name__, m.id, m.sig, probe.get(m) is not None)
                if key not in _MEMO:
                    if len(_MEMO) > 4000:
                        _MEMO.clear()
                    _MEMO[key] = list(fn(_One(project, (tr, c)), probe))
                out += _MEMO[key]
            return out
        run.__name__ = fn.__name__
        return run
    return deco


@dg.check("flash", needs=("video",))
@media_only("video")
def _flash(project, probe):
    for mid in _used_media(project, "video"):
        m = _m(project, mid)
        d = probe.get(m)
        v = (d or {}).get("v")
        if not v:
            continue
        mean = np.array(v["mean"])
        n = len(mean)
        i = 2
        while i < n - 2:
            if not (mean[i] > 170 and mean[i - 1] < mean[i] - 40):       # 가벼운 조건부터 (긴 영상에서 장마다 가운데값을 구하지 않게)
                i += 1
                continue
            lo = np.median(np.concatenate([mean[max(0, i - 8):max(0, i - 2)], mean[i + 3:i + 9]])) if n > 6 else mean.mean()
            if mean[i] > 170 and mean[i] - lo > 50 and mean[i - 1] < mean[i] - 40:   # 앞이 어둡다가 갑자기 (서서히 밝아지는 것은 아님)
                j = i
                while j + 1 < n and j - i < 3 and mean[j + 1] > 170 and mean[j + 1] - lo > 50:
                    j += 1
                if j - i < 3 and j + 1 < n and mean[j + 1] < mean[j] - 40:   # 4프레임 넘게 밝거나 서서히 어두워지면 번쩍임이 아님
                    a, b = f2t(i), f2t(j + 1)
                    k = j - i + 1
                    yield Finding(id=fid("flash", m.sig, i, j), check="flash", kind="flash", media=mid, m0=a, m1=b, level=3,
                                  title="흰 번쩍 프레임이 있습니다", note=f"{k}프레임 동안 화면이 하얗게 번쩍입니다 (밝기 {mean[i]:.0f}, 주변 {lo:.0f}).",
                                  evidence={"frames": [i, j]},
                                  fixes=(Fix("cut", "그 프레임 빼기", (("delete_range", {"t0": "$t0", "t1": "$t1", "ripple": True}),),
                                             note="그 프레임만큼 뒤가 당겨집니다"),))
                i = j + 1
            i += 1


@dg.check("dark", needs=("video",))
@media_only("video")
def _dark(project, probe):
    for mid in _used_media(project, "video"):
        m = _m(project, mid)
        v = ((probe.get(m) or {}).get("v"))
        if not v:
            continue
        mean, std = np.array(v["mean"]), np.array(v["std"])
        n = len(mean)
        dark = (mean < 18) & (std < 6)
        if n < 30 or dark.all():
            continue
        k = 0
        while k < n and dark[k]:
            k += 1
        if 0 < k <= 24:
            yield Finding(id=fid("dark", m.sig, "s", k), check="dark", kind="dark", media=mid, m0=0, m1=f2t(k), level=2,
                          title="시작에 거의 빈 어두운 프레임이 있습니다", note=f"처음 {k}프레임이 검은 화면에 가깝습니다.",
                          fixes=(Fix("cut", "잘라 내기", (("delete_range", {"t0": "$t0", "t1": "$t1", "ripple": True}),)),))
        base = float(np.median(mean[24:48])) if n >= 48 else float(mean[-1])
        w = 0
        while w < min(n, 24) and mean[w] > base + 40:
            w += 1
        if w and mean[0] > 150:
            yield Finding(id=fid("dark", m.sig, "w", w), check="dark", kind="white", media=mid, m0=0, m1=f2t(w), level=2,
                          title="시작이 하얗게 밝았다가 돌아옵니다", note=f"처음 {w}프레임이 하얗게 밝다가 서서히 원래 화면이 됩니다 (밝기 {mean[0]:.0f} → {base:.0f}).",
                          fixes=(Fix("cut", "잘라 내기", (("delete_range", {"t0": "$t0", "t1": "$t1", "ripple": True}),)),))
        e = 0
        while e < n and dark[n - 1 - e]:
            e += 1
        if 0 < e <= 24:
            yield Finding(id=fid("dark", m.sig, "e", e), check="dark", kind="dark", media=mid, m0=f2t(n - e), m1=f2t(n), level=2,
                          title="끝에 거의 빈 어두운 프레임이 있습니다", note=f"마지막 {e}프레임이 검은 화면에 가깝습니다.",
                          fixes=(Fix("cut", "잘라 내기", (("delete_range", {"t0": "$t0", "t1": "$t1", "ripple": True}),)),))


@dg.check("deform", needs=("video",))
@media_only("video")
def _deform(project, probe):
    """앞뒤와 달리 한두 프레임만 크게 바뀌었다 돌아오는 곳 (생성 오류 의심). 카메라 움직임과 헷갈릴 수 있어 표시만."""
    for mid in _used_media(project, "video"):
        m = _m(project, mid)
        v = ((probe.get(m) or {}).get("v"))
        if not v:
            continue
        diff, mean = np.array(v["diff"]), np.array(v["mean"])
        n = len(diff)
        for i in (np.nonzero((diff[3:n - 3] > 10) & (diff[4:n - 2] > 10))[0] + 3).tolist() if n > 6 else ():      # 크게 바뀐 곳만
            base = np.median(np.concatenate([diff[max(1, i - 12):i - 1], diff[i + 3:i + 14]])) if n > 8 else 0
            if base <= 0:
                continue
            # i 프레임으로 크게 바뀌고(i) 바로 돌아옴(i+1): 튀는 프레임
            skip = v.get("skip") or [0] * n
            if (diff[i] > max(10, 4 * base) and diff[i + 1] > max(10, 3 * base) and abs(mean[i] - mean[i - 1]) < 25
                    and skip[i] < 0.5 * min(diff[i], diff[i + 1])):        # 앞뒤 프레임끼리는 비슷함 = 한 프레임만 튐
                ratio = min(diff[i], diff[i + 1]) / base
                conf = float(min(0.75, 0.3 + 0.05 * ratio))
                a, b = f2t(i), f2t(i + 1)
                yield Finding(id=fid("deform", m.sig, i), check="deform", kind="deform", media=mid, m0=a, m1=b, level=2, conf=conf,
                              title="모양이 갑자기 바뀌는 프레임이 있습니다 (확인 필요)",
                              note="한 프레임만 앞뒤와 크게 다르다가 돌아옵니다. 카메라가 지나가며 생긴 변화일 수도 있어 표시만 합니다. "
                                   "생성 오류라면 컷으로 가리거나 다른 장면(인서트)을 넣어 보세요.",
                              evidence={"ratio": round(float(ratio), 1)})


def _env_at(d, t):
    env = (d or {}).get("a", {}).get("env")
    if not env:
        return None
    i = int(t / TPS * 100)
    return env[max(0, min(len(env) - 1, i))]


@dg.check("adrop", needs=("audio",))
def _adrop(project, probe):
    """서로 다른 소리가 맞닿은 컷에서 소리 크기가 갑자기 바뀌는 곳 → 0.1초 겹쳐 잇기."""
    tl = project.timeline
    by = project.media_by_id()
    xf = {(s.left, s.right) for s in tl.seams if s.kind == "xfade"}
    for tr in tl.tracks:
        if tr.kind != "audio":
            continue
        for a, b in zip(tr.clips, tr.clips[1:]):
            if a.end != b.start or not a.media or not b.media or (a.id, b.id) in xf:
                continue
            if a.media == b.media and a.src_in + a.dur == b.src_in:
                continue                                     # 같은 소리가 이어짐
            da, db = probe.get(by.get(a.media)), probe.get(by.get(b.media))
            ea = [_env_at(da, a.src_in + a.dur - k * TPS // 100) for k in (1, 2, 3)]
            eb = [_env_at(db, b.src_in + k * TPS // 100) for k in (0, 1, 2)]
            if None in ea or None in eb:
                continue
            la, lb = max(ea), max(eb)
            if max(la, lb) < -40:
                continue                                     # 둘 다 조용하면 괜찮음
            jump = abs(la - lb)
            if jump >= 10 or (la > -30 and lb > -30):
                yield Finding(id=fid("adrop", a.id, b.id, round(la), round(lb)), check="adrop", kind="adrop", on="audio",
                              span=(b.start - TPS // 20, b.start + TPS // 20), level=2,
                              title="컷에서 소리가 끊깁니다",
                              note=f"앞 소리 끝 {la:.0f}dB, 뒤 소리 시작 {lb:.0f}dB로 갑자기 바뀝니다.",
                              evidence={"left": a.id, "right": b.id},
                              fixes=(Fix("xfade", "0.1초 겹쳐 잇기", (("set_xfade", {"left": a.id, "right": b.id, "length": TPS // 10}),)),
                                     Fix("xfade5", "0.5초 겹쳐 잇기", (("set_xfade", {"left": a.id, "right": b.id, "length": TPS // 2}),))))


@dg.check("silence", needs=("audio",))
@media_only("audio")
def _silence(project, probe):
    """소리 안에 완전히 0인(디지털 무음) 구간 — 앞뒤에 소리가 있을 때만."""
    for mid in _used_media(project, "audio"):
        m = _m(project, mid)
        d = probe.get(m)
        a = (d or {}).get("a")
        if not a:
            continue
        env = a["env"]
        end = len(env) / 100
        for s, e in a.get("zero", []):
            if s < 0.05 or e > end - 0.05:
                continue                                     # 처음·끝의 무음은 흔함
            pre = max(env[max(0, int(s * 100) - 20):max(1, int(s * 100) - 1)] or [-120])
            post = max(env[int(e * 100) + 1:int(e * 100) + 20] or [-120])
            if max(pre, post) < -50:
                continue
            m0, m1 = int(s * TPS), int(e * TPS)
            yield Finding(id=fid("silence", m.sig, round(s, 2)), check="silence", kind="silence", media=mid, on="audio",
                          m0=m0, m1=m1, level=2, title="소리가 뚝 끊기는 곳이 있습니다 (디지털 무음)",
                          note=f"{e - s:.2f}초 동안 소리가 완전히 비어 있습니다.",
                          fixes=(Fix("fill", "주변 소리로 메우기", (("fill_range", {"t0": "$t0", "t1": "$t1", "track_ids": ["$track"]}),)),))


@dg.check("pop", needs=("audio",))
@media_only("audio")
def _pop(project, probe):
    """짧게 튀는 소리 (딱·틱 소리): 60ms 안쪽에서 앞뒤보다 15dB 넘게 큼."""
    for mid in _used_media(project, "audio"):
        m = _m(project, mid)
        a = ((probe.get(m) or {}).get("a"))
        if not a:
            continue
        env, peak = np.array(a["env"]), np.array(a["peak"])
        n = len(env)
        i = 5
        while i < n - 5:
            if peak[i] > -6:
                j = i
                while j + 1 < n and j - i < 6 and env[j + 1] > env[i] - 6:
                    j += 1
                before, after = env[max(0, i - 8):max(1, i - 2)], env[j + 3:j + 9]
                if j - i < 6 and len(before) and len(after) and env[i] - max(before.max(), after.max()) >= 15:
                    m0, m1 = int((i - 1) * TPS / 100), int((j + 2) * TPS / 100)
                    yield Finding(id=fid("pop", m.sig, i), check="pop", kind="pop", media=mid, on="audio", m0=m0, m1=m1, level=2,
                                  title="짧게 튀는 소리가 있습니다",
                                  note=f"{(j - i + 1) * 10}ms 동안 앞뒤보다 {env[i] - max(before.max(), after.max()):.0f}dB 큰 소리가 납니다.",
                                  fixes=(Fix("fill", "비슷한 배경 소리로 덮기", (("fill_range", {"t0": "$t0", "t1": "$t1", "track_ids": ["$track"]}),)),
                                         Fix("mute", "무음으로", (("silence", {"t0": "$t0", "t1": "$t1", "track_ids": ["$track"]}),))))
                    i = j + 3
                    continue
            i += 1
