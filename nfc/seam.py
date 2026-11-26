"""이음매 하나를 처리한다: 색 맞춤 -> 위치 맞춤 -> 보간.

용어
  i : 앞 영상에서 마지막으로 쓰는 프레임 번호
  j : 뒤 영상에서 A[i] 와 같은 순간인 프레임 번호 (실제로 이어 붙는 첫 프레임은 B[j+1])
  d : 이음매 기준 시간. A[i+d] 와 B[j+d] 가 같은 순간이다.
"""
from . import align, color, morph


def window(i, j, last_a, half=3):
    """보간 구간 [d0, d1] 을 정한다. 양쪽 영상에 모두 프레임이 있는 범위 안에서만 잡는다."""
    total = 2 * half
    lo, hi = -j, last_a - i            # 겹치는 범위
    d0, d1 = max(lo, -half + 1), min(hi, half)
    # 한쪽이 모자라면 다른 쪽으로 늘려 길이를 유지한다
    d1 = min(hi, d0 + total - 1)
    d0 = max(lo, d1 - total + 1)
    if d1 < d0:
        return None
    return d0, d1


def render(get_a, get_b, i, j, last_a, n_after, *, do_color=True, do_align=True,
           do_morph=True, fade=30, half=3, morph_method="rife"):
    """이음매 뒤쪽 결과 프레임들을 만든다.

    get_a(n), get_b(n): 원본 프레임을 돌려주는 함수
    n_after: 이음매 뒤로 만들 프레임 수 (B[j+1] 부터)

    돌려주는 값: (head, tail, info)
      head: {A 프레임 번호: 바뀐 프레임}  - 보간 때문에 바뀐 앞 영상 프레임
      tail: B[j+1] 부터 n_after 장의 결과 프레임
    """
    need = max(fade, n_after) + 1
    info = {}
    b_raw = lambda k: get_b(j + k)

    gains = None
    if do_color:
        gains, seam_gain = color.plan(get_a(i), [b_raw(k) for k in range(min(fade, need - 1) + 1)], fade)
        info["color_gain_bgr"] = [round(float(x), 4) for x in seam_gain]

    def colored(k):
        f = b_raw(k)
        if gains is None:
            return f
        g = gains[0] if k < 0 else (gains[k] if k < len(gains) else None)
        return f if g is None else color.apply(f, g)

    T = None
    if do_align:
        T, resid = align.estimate(get_a(i), colored(0))
        H, W = get_a(i).shape[:2]
        applied = align.limit(T, W, H)       # 확대 한도 안에서 적용할 비율
        amt = align.amounts(need, fade) * applied
        info["align"] = {"scale": round(T[0], 4), "tx": round(T[1], 1), "ty": round(T[2], 1),
                         "residual_px": round(resid, 1), "applied": round(applied, 3)}

    def fixed(k):
        f = colored(k)
        if T is None:
            return f
        a = applied if k < 0 else (amt[k] if k < len(amt) else 0.0)
        out, z = align.apply(f, T, float(a))
        if k == 0:
            info["align"]["zoom_at_seam"] = round(z, 4)
        return out

    if T is not None:
        fixed(0)  # 이음매에서의 확대 배율 기록

    head, tail = {}, [None] * n_after
    win = window(i, j, last_a, half) if do_morph else None
    if win:
        d0, d1 = win
        info["morph_window"] = [d0, d1]
        info["morph_method"] = morph_method if (morph_method != "rife" or morph.rife_ready()) else "opencv"
        for d in range(d0, d1 + 1):
            mix = (d - d0 + 1) / (d1 - d0 + 2)
            f = morph.between(get_a(i + d), fixed(d), mix, morph_method)
            if d <= 0:
                head[i + d] = f
            elif d - 1 < n_after:
                tail[d - 1] = f
    for k in range(1, n_after + 1):
        if tail[k - 1] is None:
            tail[k - 1] = fixed(k)
    return head, tail, info
