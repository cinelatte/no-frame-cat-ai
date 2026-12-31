"""장면이 바뀌는 자리에서 잇기 (중간본 58-1).

이어서 만든 컷은 앞 컷의 마지막 장면을 1초쯤 되풀이한 뒤 다음 화면으로 넘어가는 일이 많다. 되풀이된 부분은 앞 컷과 구도는 같아도
다시 그린 다른 그림이라, 섞으면 두 겹·모핑이 보이고 그냥 붙이면 튄다. 그 부분을 통째로 빼고 '영상 안에서 화면이 바뀌는 자리'에서
이으면 섞을 것이 없다 — 보는 사람에게는 원래 있던 장면 전환일 뿐이다.
- side "b": 뒤 영상 앞부분이 앞 영상 끝과 같은 장면 → 뒤 영상을 전환 뒤부터 쓴다.
- side "a": 앞 영상 끝부분이 뒤 영상 처음과 같은 장면 → 앞 영상을 전환 앞까지만 쓴다.
사용자가 확인한 예: scene8 cut2→3 (뒤 영상 앞 25장을 빼고 얼굴 장면부터).
"""
import numpy as np

from . import seamscore as sc

LEAD = 36            # 되풀이가 이 장수(1.5초) 안에서 끝날 때만
REST = 12            # 전환 뒤(앞)에 남는 장면이 이만큼은 있어야
SAME = 20.0          # 되풀이된 장면: 두 화면에서 눈에 띄게 다른 자리의 넓이(%)가 이 아래
OTHER_X = 2.5        # 전환 너머와는 이 배 넘게 달라야
END_X, END_ADD = 1.3, 3.0      # 되풀이하는 동안 장면이 이만큼 넘게 달라졌으면 새로운 동작이 있는 것 → 스스로 고르지는 않는다
SCORE = 0.3          # 섞지 않으므로 점수를 재지 않고 이 값으로 견준다


def turns(frames):
    """작은 회색 화면들 안에서 장면이 바뀌는 자리들 (바뀐 뒤 첫 장의 번호). 번쩍임 한 장은 아니다."""
    if len(frames) < 6:
        return []
    d = sc._steps(frames)
    med = float(np.median(d))
    return [i + 1 for i, x in enumerate(d)
            if x >= max(sc.CUT_MIN, sc.CUT_X * med) and 1 <= i < len(d) - 2 and sc._steps([frames[i - 1], frames[i + 3]])[0] >= .7 * sc.CUT_MIN]


def find(get_a, na, get_b, nb):
    """→ 쓸 수 있는 자리들 [{side, a_len, b_from, drop, same, other, still}] (빼는 것이 짧은 것부터).
    a_len: 앞 영상을 몇 장까지, b_from: 뒤 영상을 몇 번 장부터. still: 되풀이하는 동안 장면이 그대로였는지."""
    out = []
    if na < 2 or nb < 2:
        return out
    n = LEAD + 6
    b = [sc.small(get_b(i)) for i in range(min(nb, n))]
    a = [sc.small(get_a(i)) for i in range(max(0, na - n), na)]
    same = sc.apart(a[-1], b[0])
    if same > SAME:
        return out
    t = [k for k in turns(b) if k <= LEAD]
    if t and nb - t[0] >= REST:
        k = t[0]
        other = sc.apart(a[-1], b[min(k + 1, len(b) - 1)])
        if other > max(OTHER_X * same, SAME):
            out.append({"side": "b", "a_len": na, "b_from": k, "drop": k, "same": round(same, 1), "other": round(other, 1),
                        "still": bool(sc.apart(a[-1], b[k - 1]) <= END_X * same + END_ADD)})
    t = [k for k in turns(a) if len(a) - k <= LEAD]
    if t and na - (len(a) - t[-1]) >= REST:
        k, left = t[-1], len(a) - t[-1]
        other = sc.apart(a[max(0, k - 2)], b[0])
        if other > max(OTHER_X * same, SAME):
            out.append({"side": "a", "a_len": na - left, "b_from": 0, "drop": left, "same": round(same, 1), "other": round(other, 1),
                        "still": bool(sc.apart(a[k], b[0]) <= END_X * same + END_ADD)})
    return sorted(out, key=lambda x: x["drop"])
