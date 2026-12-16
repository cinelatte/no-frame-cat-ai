"""변형본 결과를 원본 결과(base.txt)와 견준다: 판단·정지 구간·이어짐 자리의 방법과 자른 자리.
python3 lab/59_compare.py 변형폴더  (각 변형 결과는 <변형폴더>/<이름>.txt)"""
import os, re, sys, ast
D = sys.argv[1] if len(sys.argv) > 1 else "/home/claude/nfc_var"
TAB = re.compile(r"^  (\d\d) .*?: (cont|shot|trans)( ❓)? \(정답 \w+ (맞음|다름)\) 색 \S+ 정지 (.*)$")
RES = re.compile(r"^  (\d\d): (\w+) 앞 끝 (\d+)장 뒤 시작 (\d+)장 처리 (\d+)/(\d+)")


def parse(p):
    tab, res = {}, {}
    for line in open(p, encoding="utf-8"):
        m = TAB.match(line.rstrip("\n"))
        if m:
            st = m.group(5)
            tab[m.group(1)] = {"kind": m.group(2), "amb": bool(m.group(3)), "ok": m.group(4) == "맞음",
                               "still": {} if st == "없음" else ast.literal_eval(st)}
            continue
        m = RES.match(line)
        if m:
            res[m.group(1)] = {"m": m.group(2), "a": int(m.group(3)), "b": int(m.group(4))}
    return tab, res


bt, br = parse(os.path.join(D, "base.txt"))
for f in sorted(os.listdir(D)):
    if not f.endswith(".txt") or f == "base.txt" or "작업 끝" not in open(os.path.join(D, f), encoding="utf-8").read():
        continue
    vt, vr = parse(os.path.join(D, f)); name = f[:-4]; diffs = []
    kok = sum(1 for k in vt if vt[k]["ok"])
    amb = [k for k in vt if vt[k]["amb"]]
    for k in sorted(bt):
        if k not in vt:
            diffs.append(f"{k} 표에 없음"); continue
        if not vt[k]["ok"]:
            diffs.append(f"{k} 판단 {vt[k]['kind']}(정답과 다름)")
        sb, sv = bt[k]["still"], vt[k]["still"]
        for s in set(sb) | set(sv):
            x, y = sb.get(s), sv.get(s)
            if (x is None) != (y is None) or (x is not None and abs(x - y) > 0.35):
                diffs.append(f"{k} 정지 {s}: 원본 {x} → {y}")
    for k in sorted(br):
        a, b = br[k], vr.get(k)
        if not b:
            diffs.append(f"{k} 결과 없음"); continue
        if a["m"] != b["m"]:
            diffs.append(f"{k} 방법 {a['m']} → {b['m']}")
        elif a["m"] != "plain" and (abs(a["a"] - b["a"]) > 2 or abs(a["b"] - b["b"]) > 2):
            diffs.append(f"{k} (참고) 자른 자리 앞 {a['a']}/뒤 {a['b']} → {b['a']}/{b['b']} — 같은 방법, 이어진 구간 안의 다른 지점")
    print(f"[{name}] 판단 {kok}/{len(vt)} · 애매 {','.join(amb) or '없음'} · 다른 곳 {len(diffs)}")
    for d in diffs:
        print("   ", d)
