"""AI 검사 정확도 시험 (중간본 40 · 41: 여러 모델을 한 번에 시험해 나란히 비교).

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
WORKERS = 4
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
        for it in c["layout"] + (c.get("dense") or []):
            if "img" in it and not os.path.exists(os.path.join(folder, "cases", c["id"], it["img"])):
                raise EvalError(f"시험 묶음 파일이 빠져 있습니다 ({c['id']}). 묶음을 다시 풀어 주세요.")
    gen = [c for c in cases if c["group"] == "gen"]
    if (gen and not any(c.get("dense") for c in gen)) or int(d.get("ver") or 1) < 3:      # 3: 정답을 바로잡은 판
        raise EvalError("예전 시험 묶음입니다. 새로 받으신 시험 묶음을 푼 폴더(NFC_AI시험묶음3)를 골라 주세요.")
    return {"name": d.get("name", ""), "cases": cases, "folder": folder}


def counts(ev):
    out = {}
    for c in ev["cases"]:
        out[c["group"]] = out.get(c["group"], 0) + 1
    return out


def _read(ev, c, it):
    with open(os.path.join(ev["folder"], "cases", c["id"], it["img"]), "rb") as f:
        return f.read(), "image/jpeg", int(it["w"]), int(it["h"])


def layout(ev, c, blank=False):
    """사례의 장면들 (이름표 + 이미지). blank: 비용 셈용 (파일을 읽지 않음)."""
    return [it["text"] if "text" in it else ((b"", "image/jpeg", int(it["w"]), int(it["h"])) if blank else _read(ev, c, it))
            for it in c["layout"]]


def question(c):
    """사례에 붙일 묻는 글 (실제 기능과 같은 것)."""
    g = c["group"]
    return ac.seam_ask(c.get("kind", "cont")) if g == "seam" else [ac.GEN_ASK if g == "gen" else ac.KIND_ASK]


SYS = {"seam": ac.SEAM_SYS, "gen": ac.GEN_SYS, "kind": ac.KIND_SYS}
SCHEMA = {"seam": ac.SEAM_SCHEMA, "gen": ac.GEN_SCHEMA, "kind": ac.KIND_SCHEMA}


def estimate(ev, ai, model=None):
    """이 모델로 전부 물을 때 예상 비용 (달러). A는 다시 확인하는 몫도 넣는다 (셋에 하나꼴)."""
    usd = 0.0
    for c in ev["cases"]:
        usd += ai.estimate(layout(ev, c, blank=True) + question(c), 250, SYS[c["group"]], model)
        if c["group"] == "gen" and c.get("dense"):
            it = c["dense"][0]
            usd += ai.estimate([(b"", "", int(it["w"]), int(it["h"]))] * ac.CONFIRM_N, 120, ac.CONFIRM_SYS, model) / 3
    return round(usd, 3)


def dense_of(ev, c):
    """사례의 촘촘한 장면에서 원하는 시각에 가장 가까운 것을 준다 (실제 기능에서는 영상에서 바로 뽑는다)."""
    ds = c.get("dense") or []

    def get(ts):
        out, used = [], set()
        for t in ts:
            if not ds:
                break
            k = min(range(len(ds)), key=lambda i: abs(ds[i]["s"] - t))
            if abs(ds[k]["s"] - t) <= 0.15 and k not in used:
                used.add(k)
                out.append((ds[k]["s"], _read(ev, c, ds[k])))
        return out
    return get


def measure(ev, c):
    """① 과선명을 NFC가 잰 값 (AI를 쓰지 않음): (문제인지, 배수)."""
    import cv2
    import numpy as np
    im, lab = {}, ""
    for it in c["layout"]:
        if "text" in it:
            lab = it["text"].split(" (")[0]
        elif lab in ("REF_A", "REF_B", "t=+1", "t=+4"):
            im[lab] = cv2.imdecode(np.frombuffer(_read(ev, c, it)[0], np.uint8), cv2.IMREAD_COLOR)
    after = [im[k] for k in ("t=+1", "t=+4") if im.get(k) is not None]
    if im.get("REF_A") is None or im.get("REF_B") is None:
        return False, 0.0
    return ac.over_sharp(after, im["REF_A"], im["REF_B"])


# ── 맞춰 보기 ──────────────────────────────────────────────
def judge(c, r, over=False):
    """사례 하나와 읽은 답(r, 읽지 못했으면 None) → 판정. over: NFC가 잰 과선명.
    verdict: right | miss(놓침) | false(잘못 찾음) | code(문제는 맞췄지만 항목이 다름) | wrong(틀림) | unsure(모르겠음) | unread."""
    g, t = c["group"], c["truth"]
    scored = t.get("tag") == "clear" if g == "gen" else not t.get("amb")
    if r is None:
        return {"read": False, "verdict": "unread", "scored": scored, "got": None}
    out = {"read": True, "got": r, "scored": scored}
    if g == "kind":
        out["verdict"] = "unsure" if r["kind"] == "unsure" else ("right" if r["kind"] == t["kind"] else "wrong")
        return out
    want = set(t.get("codes") or t.get("defects") or [])
    f = {i["code"] for i in (ac.problems(r["issues"]) if g == "seam" else ac.found(r["defects"], MIN_SEV))}
    if over:
        f.add("sharp")
    out["codes"] = sorted(f)
    if want and not f:
        out["verdict"] = "miss"
    elif not want and f:
        out["verdict"] = "false"
    elif want and not (f & want):
        out["verdict"] = "code"
    else:
        out["verdict"] = "right"
    return out


def summarize(rows, whos):
    """판정 모음 → {모델: {묶음: 숫자들}}."""
    out = {}
    for w in whos:
        out[w] = {}
        for g in GROUPS:
            rs = [r for r in rows if r["group"] == g and w in r["ans"]]
            if not rs:
                continue
            s = {k: 0 for k in ("cases", "scored", "right", "miss", "false", "code", "wrong", "unsure", "unread", "error", "dropped")}
            s["by_code"] = {}
            for r in rs:
                s["cases"] += 1
                a = r["ans"][w]
                if a.get("error"):
                    s["error"] += 1
                    continue
                s["dropped"] += len((a["judge"].get("got") or {}).get("dropped") or [])
                j = a["judge"]
                if not j["scored"]:
                    continue
                s["scored"] += 1
                s[j["verdict"]] += 1
                for code in r["truth"].get("codes") or r["truth"].get("defects") or []:
                    b = s["by_code"].setdefault(code, [0, 0])
                    b[1] += 1
                    b[0] += j["verdict"] == "right"
            out[w][g] = s
    return out


# ── 돌리기 ─────────────────────────────────────────────────
def ask_case(ev, c, ai, model, over, ctx=None, use_cache=True):
    """사례 하나를 모델 하나에게 (실제 기능과 같은 순서로) → 답 칸."""
    usd, cost, cached, texts = [0.0], [0.0], [True], []

    def send(kind, pp, system, schema):
        a = ai.send("AI 검사 시험", parts=pp, system=system, schema=schema, model=model, ctx=ctx, use_cache=use_cache,
                    max_tokens=MAX_TOK.get(kind, 400))
        usd[0] += a["usd"]
        cost[0] += a.get("cost", a["usd"])
        cached[0] = cached[0] and a["cached"]
        texts.append(a["text"][:900])
        return a["text"]
    g = c["group"]
    try:
        if g == "gen":
            fs = [(float(l[2:]), im) for l, im in _pairs(layout(ev, c))]
            r = ac.gen_check(send, fs, dense_of(ev, c))
            r.pop("texts", None)
        else:
            t = send(g, layout(ev, c) + question(c), SYS[g], SCHEMA[g])
            r = ac.read_seam(t) if g == "seam" else ac.read_kind(t)
    except aiapi.AIOff as e:
        return {"error": str(e)}
    except aiapi.AILimit as e:
        return {"error": str(e), "limit": True}
    except aiapi.AIError as e:
        if not texts:
            return {"error": str(e)}
        r = None                              # 답은 왔지만 읽지 못함
    return {"texts": texts, "usd": round(usd[0], 5), "cost": round(cost[0], 5), "cached": cached[0], "judge": judge(c, r, over)}


def _pairs(lay):
    return [(lay[i], lay[i + 1]) for i in range(0, len(lay) - 1, 2)]


def run(ev, targets, ctx=None, progress=None, use_cache=True):
    """모든 사례를 묻는다. targets: [(AI, 모델 이름, 화면에 보일 이름)]. 같은 사례를 모델마다 따로 묻는다."""
    whos = [f"{ai.pv}|{m}" for ai, m, _n in targets]
    jobs = [(i, k) for i in range(len(ev["cases"])) for k in range(len(targets))]
    rows = [{"id": c["id"], "group": c["group"], "note": c.get("note", ""), "truth": c["truth"], "kind": c.get("kind"),
             "over": measure(ev, c) if c["group"] == "seam" else None, "ans": {}} for c in ev["cases"]]
    lock, nxt, done, stop, t0 = threading.Lock(), [0], [0], [], time.time()

    def work():
        while not stop:
            with lock:
                j = nxt[0]
                nxt[0] += 1
            if j >= len(jobs):
                return
            i, k = jobs[j]
            ai, m, _n = targets[k]
            try:
                a = ask_case(ev, ev["cases"][i], ai, m, bool(rows[i]["over"] and rows[i]["over"][0]), ctx, use_cache)
            except BaseException as e:     # noqa: BLE001  취소 — 다른 일꾼도 멈춘다
                stop.append(e)
                return
            with lock:
                rows[i]["ans"][whos[k]] = a
                done[0] += 1
                n = done[0]
            if progress:
                progress(n, len(jobs))
    th = [threading.Thread(target=work, daemon=True) for _ in range(min(WORKERS, len(jobs)))]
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
    tot = {w: {k: round(sum(r["ans"][w].get(k, 0) for r in rows), 4) for k in ("usd", "cost")} for w in whos}
    return {"ver": ac.VER, "name": ev.get("name", ""), "whos": whos, "names": {w: t[2] for w, t in zip(whos, targets)},
            "rows": rows, "summary": summarize(rows, whos), "money": tot, "usd": round(sum(t["usd"] for t in tot.values()), 4),
            "sec": round(time.time() - t0, 1), "when": time.strftime("%Y-%m-%d %H:%M")}


# ── 보고서 ─────────────────────────────────────────────────
VERDICT = {"right": "맞힘", "miss": "놓침", "false": "잘못 찾음", "code": "항목 다름", "wrong": "틀림",
           "unsure": "모르겠다고 함", "unread": "답을 읽지 못함"}


def table(res):
    """나란히 비교하는 표: {"head": [모델 이름…], "rows": [[줄 이름, 칸…, 굵게?]…]}."""
    ws, S = res["whos"], res["summary"]
    rows = []
    for g, gname in GROUPS.items():
        if not any(g in S[w] for w in ws):
            continue
        rows.append([gname] + [f"{S[w][g]['right']} / {S[w][g]['scored']}" if g in S[w] else "" for w in ws] + [True])
        for k in ("miss", "false", "code", "wrong", "unsure", "unread", "error"):
            v = [S[w][g][k] if g in S[w] else 0 for w in ws]
            if any(v):
                rows.append([VERDICT.get(k, "보내지 못함")] + [str(x) for x in v] + [False])
        if g == "gen" and any(S[w][g]["dropped"] for w in ws if g in S[w]):
            rows.append(["다시 보고 뺀 의심"] + [str(S[w][g]["dropped"]) if g in S[w] else "" for w in ws] + [False])
        names = ac.SEAM_CODES if g == "seam" else ac.GEN_CODES
        for code in names if g != "kind" else ():
            v = [S[w][g]["by_code"].get(code) if g in S[w] else None for w in ws]
            if any(v):
                rows.append([names[code] + (" (NFC가 잼)" if g == "seam" and code in ac.NOT_BY_AI else "")]
                            + [f"{x[0]} / {x[1]}" if x else "" for x in v] + [False])
    rows.append(["비용"] + [f"약 ${res['money'][w]['cost']:.2f}" for w in ws] + [True])
    return {"head": [res["names"][w] for w in ws], "rows": rows}


def misses(res):
    """틀린 사례 줄들 (화면용)."""
    out = []
    for r in res["rows"]:
        for w in res["whos"]:
            a = r["ans"].get(w) or {}
            n = res["names"][w]
            if a.get("error"):
                out.append(f"{r['id']} · {n}: 보내지 못함 — {a['error']}")
                continue
            j = a.get("judge") or {}
            if j.get("scored") and j["verdict"] != "right":
                what = (j.get("got") or {}).get("kind", "") if r["group"] == "kind" else ", ".join(j.get("codes") or [])
                out.append(f"{r['id']} · {n}: {VERDICT.get(j['verdict'], j['verdict'])} — 답: {what or '문제 없음'}")
    return out


def report_text(res):
    L = [f"NO FRAME CAT · AI 검사 시험 보고서 ({res['when']})", f"시험 묶음: {res['name']} · 묻는 글 판 {res['ver']}",
         f"모델: {', '.join(res['names'][w] for w in res['whos'])} · 이번에 든 비용 약 ${res['usd']:.3f} · {res['sec']:.0f}초", ""]
    t = table(res)
    L.append(" | ".join(["항목"] + t["head"]))
    L += [" | ".join(r[:-1]) for r in t["rows"]]
    L += ["", "틀린 곳"] + (misses(res) or ["없음"]) + ["", "----- 자료 (Claude가 읽는 부분) -----",
                                                   json.dumps(res, ensure_ascii=False)]
    return "\n".join(L)
