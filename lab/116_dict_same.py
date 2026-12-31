"""NFC의 사전 찾기가 사전 폴더의 도구/찾기.py와 같은 결과를 내는지 (중간본 59). 말마다 걸린 항목과 묶음(주된 내용·본문·관련·금지)을 견준다.
    python lab/116_dict_same.py <사전 폴더> [말 …]        (말이 없으면 한영 표에서 고르게 60개)"""
import importlib.util, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(HERE, "..", "app"))
from nfcedit import dictmake  # noqa: E402
base = dictmake.folder(sys.argv[1]); c = dictmake.read_folder(base)
sp = importlib.util.spec_from_file_location("finder", os.path.join(base, "도구", "찾기.py")); f = importlib.util.module_from_spec(sp); sp.loader.exec_module(f)
items, lst, idx = f.load_items(base), f.load_list(base), f.load_index(base)
print("항목", len(items), len(c.items), "같음" if items == c.items else "다름", "· 목록", "같음" if {k: tuple(v) for k, v in lst.items()} == c.lst else "다름")
T = c.tables["한영"]; words = sys.argv[2:] or [T[int(i * len(T) / 60)][0] for i in range(60)] + ["blood", "dawn", "눈", "트럭"]
bad, ta, tb = 0, 0, 0
for w in words:
    t = time.time(); a = f.find(base, w, items, lst, idx)[1]; ta += time.time() - t
    t = time.time(); b = c.find([w])[0]; tb += time.time() - t
    d = [i for i in set(a) | set(b) if (a.get(i) or (9,))[0] != (b.get(i) or (9,))[0]]
    if d: bad += 1; print("다름", w, len(a), len(b), [(i, (a.get(i) or (9,))[0], (b.get(i) or (9,))[0]) for i in d[:4]])
print(f"{len(words)}개 말 · 다른 말 {bad}개 · 찾기.py {ta:.1f}초 · NFC {tb:.1f}초"); sys.exit(bool(bad))
