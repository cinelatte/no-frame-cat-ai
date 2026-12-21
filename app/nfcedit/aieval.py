"""AI 검사 정확도 시험 (중간본 40).

시험 묶음 폴더(truth.json + cases/<id>/NN.jpg)를 읽어, 실제 기능과 같은 장면·묻는 글로 고른 AI에게 묻고
정답과 맞춰 본다. 보고서에는 장면·키·파일 경로를 넣지 않는다 (사례 이름·정답·AI의 답 글·숫자만).
"""
from __future__ import annotations

import json
import os
import threading
import time

from . import aiapi, aicheck as ac

GROUPS = {"seam": "① 컷 연결 눈 검사", "gen": "A 생성 결함 찾기", "kind": "② 이어진 컷인지"}
MAX_TOK = {"seam": 700, "gen": 700, "kind": 250}
WORKERS = 3
MIN_SEV = 2                  # 보통 정도(2) 이상만 '문제'로 본다 — 보고서에는 1 이상으로 본 결과도 함께


class EvalError(ValueError):
    pass


def load(folder):
    """시험 묶음 → {"name", "cases"} (모양이 맞지 않으면 EvalError)."""
    p = os.path.join(folder or "", "truth.json")
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        raise EvalError("이 폴더에는 AI 검사 시험 묶음이 없습니다 (truth.json을 찾지 못함).") from None
    cases = [c for c in d.get("cases") or [] if c.get("group") in GROUPS and c.get("layout")]
    if not cases:
        raise EvalError("시험 묶음에 사례가 없습니다.")
    for c in cases:
        for it in c["layout"]:
            if "img" in it and not os.path.exists(os.path.join(folder, "cases", c["id"], it["img"])):
                raise EvalError(f"시험 묶음 파일이 빠져 있습니다 ({c['id']}). 묶음을 다시 풀어 주세요.")
    return {"name": d.get("name", ""), "cases": cases, "folder": folder}


def counts(ev):
    out = {}
    for c in ev["cases"]:
        out[c["group"]] = out.get(c["group"], 0) + 1
    return out


def parts(ev, c):
    """사례 → 보낼 내용 (장면 + 그때의 묻는 글)."""
    out = []
    for it in c["layout"]:
        if "text" in it:
            out.append(it["text"])
        else:
            with open(os.path.join(ev["folder"], "cases", c["id"], it["img"]), "rb") as f:
                out.append((f.read(), "image/jpeg", int(it["w"]), int(it["h"])))
    g = c["group"]
    if g == "seam":
        out += ac.seam_ask(c.get("kind", "cont"))
    elif g == "gen":
        out.append(ac.GEN_ASK)
    else:
        out.append(ac.KIND_ASK)
    return out


def system(g):
    return {"seam": ac.SEAM_SYS, "gen": ac.GEN_SYS, "kind": ac.KIND_SYS}[g]


def estimate(ev, ai):
    """이 AI로 전부 물을 때 추정 비용 (달러)."""
    usd = 0.0
    for c in ev["cases"]:
        layout_imgs = [(b"", "image/jpeg", int(it["w"]), int(it["h"])) if "img" in it else it["text"] for it in c["layout"]]
        g = c["group"]
        tail = ac.seam_ask(c.get("kind", "cont")) if g == "seam" else [ac.GEN_ASK if g == "gen" else ac.KIND_ASK]
        usd += ai.estimate(layout_imgs + tail, MAX_TOK[g], system(g))
    return round(usd, 3)


# ── 맞춰 보기 ──────────────────────────────────────────────
def judge(c, text):
    """사례 하나와 AI 답 글 → 판정 {"read", "got", "verdict", "scored", …}.
    verdict: right | miss(놓침) | false(잘못 찾음) | code(문제는 맞췄지만 항목이 다름) | unsure(모르겠음) | unread(읽지 못함)."""
    g, t = c["group"], c["truth"]
    try:
        if g == "seam":
            r = ac.read_seam(text)
            items = r["issues"]
        elif g == "gen":
            r = ac.read_gen(text)
            items = r["defects"]
        else:
            r = ac.read_kind(text)
            items = None
    except aiapi.AIError:
        return {"read": False, "verdict": "unread", "scored": True, "got": None}
    out = {"read": True, "got": r}
    if g == "kind":
        out["scored"] = not t.get("amb")
        out["verdict"] = "unsure" if r["kind"] == "unsure" else ("right" if r["kind"] == t["kind"] else "wrong")
        return out
    want = set(t.get("codes") or t.get("defects") or [])
    bad = bool(t.get("bad")) if g == "seam" else bool(want)
    out["scored"] = (not t.get("amb")) if g == "seam" else t.get("tag") == "clear"
    for sev, key in ((MIN_SEV, "verdict"), (1, "verdict1")):
        f = {i["code"] for i in ac.found(items, sev)}
        if bad and not f:
            v = "miss"
        elif not bad and f:
            v = "false"
        elif bad and want and not (f & want):
            v = "code"
        else:
            v = "right"
        out[key] = v
    return out


def summarize(rows, whos):
    """판정 모음 → AI별·묶음별 숫자."""
    out = {}
    for who in whos:
        for g in GROUPS:
            rs = [r for r in rows if r["group"] == g and who in r["ans"]]
            if not rs:
                continue
            s = {"cases": len(rs), "scored": 0, "right": 0, "miss": 0, "false": 0, "code": 0, "wrong": 0,
                 "unsure": 0, "unread": 0, "error": 0, "right1": 0, "by_code": {}}
            for r in rs:
                a = r["ans"][who]
                if a.get("error"):
                    s["error"] += 1
                    continue
                j = a["judge"]
                if not j["scored"]:
                    continue
                s["scored"] += 1
                s[j["verdict"]] = s.get(j["verdict"], 0) + 1
                if j.get("verdict1") == "right":
                    s["right1"] += 1
                if g == "seam" and r["truth"].get("bad"):
                    for code in r["truth"].get("codes") or []:
                        b = s["by_code"].setdefault(code, [0, 0])
                        b[1] += 1
                        b[0] += j["verdict"] == "right"
            out[f"{who}:{g}"] = s
    if len(whos) == 2:                         # 둘 다: 같게 판단한 곳과 그때 맞은 수
        for g in GROUPS:
            rs = [r for r in rows if r["group"] == g and all(w in r["ans"] and not r["ans"][w].get("error") for w in whos)]
            rs = [r for r in rs if r["ans"][whos[0]]["judge"]["scored"]]
            if not rs:
                continue
            same = [r for r in rs if r["ans"][whos[0]]["judge"]["verdict"] == r["ans"][whos[1]]["judge"]["verdict"]
                    or _same_call(r, whos)]
            ok = [r for r in same if r["ans"][whos[0]]["judge"]["verdict"] == "right"]
            out[f"both:{g}"] = {"cases": len(rs), "agree": len(same), "agree_right": len(ok)}
    return out


def _same_call(r, whos):
    """두 AI가 같은 결론(문제 있음/없음, 이어짐/다른 숏)을 냈는지."""
    js = [r["ans"][w]["judge"] for w in whos]
    if not all(j["read"] for j in js):
        return False
    if r["group"] == "kind":
        return js[0]["got"]["kind"] == js[1]["got"]["kind"]
    key = "issues" if r["group"] == "seam" else "defects"
    return ac.agree(js[0]["got"][key], js[1]["got"][key], MIN_SEV)


# ── 돌리기 ─────────────────────────────────────────────────
def run(ev, ais, use, ctx=None, progress=None, use_cache=True):
    """모든 사례를 묻는다 (사례 3개씩 함께). 돌려줌: {"rows", "summary", "usd", "sec", "whos", …}."""
    whos = ["claude", "openai"] if use == "both" else [use]
    rows = [None] * len(ev["cases"])
    lock = threading.Lock()
    nxt = [0]
    done = [0]
    stop = []
    t0 = time.time()

    def work():
        while not stop:
            with lock:
                i = nxt[0]
                nxt[0] += 1
            if i >= len(ev["cases"]):
                return
            c = ev["cases"][i]
            row = {"id": c["id"], "group": c["group"], "note": c.get("note", ""), "truth": c["truth"],
                   "kind": c.get("kind"), "ans": {}}
            try:
                got = aiapi.ask(ais, use, "AI 검사 시험", system=system(c["group"]), parts=parts(ev, c),
                                max_tokens=MAX_TOK[c["group"]], ctx=ctx, use_cache=use_cache)
                for a in got:
                    row["ans"][a["who"]] = {"text": a["text"][:1200], "usd": round(a["usd"], 5), "cached": a["cached"],
                                            "model": a["model"], "judge": judge(c, a["text"])}
                for s in got[0].get("skip") or []:
                    who = "claude" if s.startswith("Claude") else "openai"
                    row["ans"].setdefault(who, {"error": s})
            except aiapi.AIError as e:
                for w in whos:
                    row["ans"][w] = {"error": str(e)}
            except BaseException as e:     # noqa: BLE001  취소 — 다른 일꾼도 멈춘다
                stop.append(e)
                return
            rows[i] = row
            with lock:
                done[0] += 1
                if progress:
                    progress(done[0], len(rows))
    th = [threading.Thread(target=work, daemon=True) for _ in range(min(WORKERS, len(rows)))]
    for t in th:
        t.start()
    for t in th:
        while t.is_alive():
            t.join(0.2)
            if ctx is not None:
                try:
                    ctx.check()
                except BaseException:
                    stop.append(True)
                    raise
    if stop and not isinstance(stop[0], bool):
        raise stop[0]
    rows = [r for r in rows if r]
    usd = sum(a.get("usd", 0) for r in rows for a in r["ans"].values())
    models = {w: ais[w]._s.get("model") for w in whos}
    return {"ver": ac.VER, "name": ev.get("name", ""), "use": use, "whos": whos, "models": models, "rows": rows,
            "summary": summarize(rows, whos), "usd": round(usd, 4), "sec": round(time.time() - t0, 1),
            "when": time.strftime("%Y-%m-%d %H:%M")}


# ── 보고서 ─────────────────────────────────────────────────
VERDICT = {"right": "맞힘", "miss": "놓침", "false": "잘못 찾음", "code": "항목 다름", "wrong": "틀림",
           "unsure": "모르겠다고 함", "unread": "답을 읽지 못함"}
NAME = {"claude": "Claude", "openai": "ChatGPT"}


def table(res):
    """화면에 보일 요약 줄들 [(제목, 글)]."""
    lines = []
    s = res["summary"]
    for w in res["whos"]:
        for g, gname in GROUPS.items():
            x = s.get(f"{w}:{g}")
            if not x:
                continue
            parts_ = [f"맞힘 {x['right']}/{x['scored']}"]
            for k in ("miss", "false", "code", "wrong", "unsure", "unread"):
                if x.get(k):
                    parts_.append(f"{VERDICT[k]} {x[k]}")
            if x["error"]:
                parts_.append(f"보내지 못함 {x['error']}")
            if g == "seam" and x["by_code"]:
                parts_.append("항목별 " + ", ".join(f"{ac.SEAM_CODES[k]} {v[0]}/{v[1]}" for k, v in sorted(x["by_code"].items())))
            lines.append((f"{NAME[w]} · {gname}", " · ".join(parts_)))
    for g, gname in GROUPS.items():
        x = s.get(f"both:{g}")
        if x:
            lines.append((f"둘 다 · {gname}", f"같게 판단 {x['agree']}/{x['cases']} (그중 맞힘 {x['agree_right']})"))
    return lines


def misses(res):
    """틀린 사례 줄들 (화면용)."""
    out = []
    for r in res["rows"]:
        for w, a in r["ans"].items():
            if a.get("error"):
                out.append(f"{r['id']} · {NAME[w]}: 보내지 못함 — {a['error']}")
                continue
            j = a["judge"]
            if j["scored"] and j["verdict"] != "right":
                got = j.get("got") or {}
                what = (", ".join(f"{i['code']}({i['severity']})" for i in got.get("issues") or got.get("defects") or [])
                        if r["group"] != "kind" else got.get("kind", "")) or "문제 없음"
                out.append(f"{r['id']} · {NAME[w]}: {VERDICT.get(j['verdict'], j['verdict'])} — AI: {what}")
    return out


def report_text(res):
    L = [f"NO FRAME CAT · AI 검사 시험 보고서 ({res['when']})",
         f"시험 묶음: {res['name']} · 묻는 글 판 {res['ver']}",
         "AI: " + ", ".join(f"{NAME[w]} {res['models'][w]}" for w in res["whos"]) +
         f" · 든 비용 약 ${res['usd']:.3f} · {res['sec']:.0f}초", ""]
    for t, x in table(res):
        L.append(f"{t}: {x}")
    L += ["", "틀린 곳"] + (misses(res) or ["없음"]) + ["", "----- 자료 (Claude가 읽는 부분) -----",
                                                   json.dumps(res, ensure_ascii=False)]
    return "\n".join(L)
