"""같은 계산을 여러 코어에 나눠 하기 (중간본 51). 결과는 하나씩 할 때와 한 값도 다르지 않다.

- 나눠 맡기는 일(fn) 안에서 다시 이 함수들을 부르지 않는다 (일꾼이 서로 기다리다 멈추지 않게) — 그런 때는 저절로 하나씩 한다.
- 화면 몫으로 코어 하나는 남긴다.
"""
import os
import threading
from concurrent.futures import ThreadPoolExecutor

N = max(1, min(8, (os.cpu_count() or 2) - 1)) if (os.cpu_count() or 2) > 2 else 2
_ex, _lk, _in = None, threading.Lock(), threading.local()


def _pool():
    global _ex
    with _lk:
        if _ex is None:
            _ex = ThreadPoolExecutor(N, thread_name_prefix="nfc-par")
        return _ex


def run(fn, items):
    """[fn(x) for x in items]를 나눠서 (차례는 그대로)."""
    items = list(items)
    if len(items) < 2 or getattr(_in, "on", False):
        return [fn(x) for x in items]

    def one(x):
        _in.on = True
        try:
            return fn(x)
        finally:
            _in.on = False
    return list(_pool().map(one, items))


def rows(fn, h, least=64):
    """화면을 가로 띠로 나눠 fn(slice)를 부른다."""
    n = max(1, min(N * 2, h // least))
    at = [h * i // n for i in range(n + 1)]
    run(fn, [slice(a, b) for a, b in zip(at, at[1:])])
