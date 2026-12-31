"""프롬프트 사전에서 찾기 (중간본 59). 파일을 모르고, 풀어 놓은 내용(Content)에서만 찾는다.

찾는 방식은 사전 폴더의 도구/찾기.py(2026-12-31판)와 같다: 말을 한영 표로 넓혀 색인·제목·본문에서 낱말로 맞추고,
주된 내용 → 본문 → 관련 → 금지 문구로만 나옴 차례로 놓는다. 표(한영·다른말·주의·주의단어)는 사전에 든 것을 쓴다.
달라진 것: 한 요소의 여러 말을 한 번에 찾고, 장면의 다른 요소도 함께 걸리는 항목을 앞에 놓는다. lab/116_dict_same.py가 찾기.py와 결과를 견준다.
"""
from __future__ import annotations

import functools
import re

SNIP = 45
KIND = ("주된 내용", "본문에 나옴", "관련", "금지 문구로만 나옴")
FORMS = ("실사", "2D", "3D", "스톱모션")
TABLES = ("한영", "다른말", "주의", "주의단어")
NONE = ("", "", "?", [], "실사")
REF = re.compile(r"사전 (\d{2,3}) ([가-힣A-Z]{1,2}-\d+)")

JOSA = ("이 가 은 는 을 를 의 에 에서 에게 에는 에도 에만 에서는 에서만 에서도 에서의 과 와 도 로 으로 로만 으로만 로는 으로는 로도 으로도 만 만은 만을 만이 만으로 까지 까지만 까지의 부터 처럼 보다 마다 "
        "이나 나 이며 며 이고 고 이다 다 이라 라 이라고 라고 이라는 라는 인 일 이란 란 조차 뿐 뿐이고 들 들이 들은 들을 들의 들과 들에 들도 들에게 이든 든 랑 이랑 과의 와의 과는 와는 과도 와도 로의 으로의 으로부터 로부터 "
        "입니다 이었다 였다 이었던 였던 씩").split()
VERB = "(?:하|한|할|함|해|했|되|된|될|됨|돼|됐|시키|시킨|시켜|당하|당한|당해)[가-힣]{0,4}"
IRREG = [x.split() for x in """run ran running|hold held|fall fell fallen|shoot shot shots|bleed bled|light lit|tear tore torn|throw threw thrown|break broke broken|speak spoke spoken|stand stood|sit sat sitting
lie lay lying lies lain|rise rose risen|ride rode ridden riding|drive drove driven driving|take took taken taking|catch caught|fight fought|hide hid hidden hiding|swim swam swum swimming|sink sank sunk|strike struck striking|swing swung|foot feet
tooth teeth|man men|woman women|child children|knife knives|leaf leaves|wolf wolves|wear wore worn|hang hung|shake shook shaken shaking shaky|freeze froze frozen freezing|blow blew blown|fly flew flown flies|dive dove dived diving
creep crept|kneel knelt|weep wept|sleep slept|wake woke woken waking|lean leant|draw drew drawn|stick stuck|bind bound|eat ate eaten|drink drank drunk|sew sewn sewed|spit spat spitting|say said|tell told|write wrote written
steal stole stolen|sing sang sung|ring rang rung|win won winning|flee fled|flip flipped|die dies died dying|tie ties tied tying|leap leapt|burn burnt|smell smelt|sweep swept|cut cutting|put putting|hit hitting|spin spun spinning
blood bloody bloodied|mud muddy|smoke smoky|fog foggy|rain rainy|dust dusty|snow snowy|ice icy|grain grainy|wind windy|sun sunny|sweat sweaty|mist misty|sand sandy|haze hazy|hoof hooves|mouse mice|calf calves|goes go went gone|thief thieves""".replace("\n", "|").split("|")]
NEG = re.compile(r"(?i)\b(?:no|not|never|without|avoid|nothing|none|cannot|can't|don't|doesn't|isn't|free of|zero)\b[^.!?\"\n]{0,60}$")
NEGKO = re.compile(r'^[가-힣]{0,3}[,·/]?\s*(?:[^\s."]+\s+){0,2}(?:없|금지|않|말 것|막는다|빼고|뺀다)')


def norm(s):
    return re.sub(r"\s+", "", s)


def regular(w):
    o = {w, w + "s", w + "'s", w + "es", w + "ed", w + "ing"}
    if len(w) > 2:
        o |= {w + w[-1] + "ed", w + w[-1] + "ing"}
        if w[-1] == "e":
            o |= {w + "d", w[:-1] + "ing"}
        if w[-1] == "y":
            o |= {w[:-1] + "ies", w[:-1] + "ied"}
    return o


def forms(w):
    """영어 낱말의 변화형."""
    w = w.lower()
    g = next((g for g in IRREG if w in g), None)
    return sorted(set(g) | regular(g[0])) if g else sorted(regular(w))


class Pat:
    """낱말 맞추기. w = 그 낱말로 쓰인 곳, c = 합성어(유리창, gunfire)로 쓰인 곳."""

    def __init__(self, ko, en, ex):
        P, W = [], []
        for x in ko:
            c = norm(x)
            if not re.search("[가-힣]", c):
                if c:
                    P.append(r"(?<![A-Za-z0-9])" + re.escape(c) + r"(?![A-Za-z0-9])")
                continue
            w = (r"\s*" if len(c) > 2 else "").join(map(re.escape, c))
            no = ex.get(c, [])
            no = "(?!(?:%s)(?![가-힣]))" % "|".join(map(re.escape, no)) if no else ""
            tail = "(?:%s%s)?" % ("|".join(sorted(JOSA, key=len, reverse=True)), "" if len(c) == 1 else "|" + VERB)
            P.append((r"(?<![가-힣0-9])" if len(c) == 1 else r"(?<![가-힣])") + no + w + tail + "(?![가-힣])")
            if len(c) > 1:
                W += [r"(?<![가-힣])" + no + w + "[가-힣]+", r"(?<![가-힣])[가-힣]{1,3}" + w + tail + "(?![가-힣])"]
        for x in en:
            x = x.strip()
            if x.endswith("*"):
                P.append(r"(?<![A-Za-z])" + re.escape(x[:-1]))
                continue
            t = re.split(r"[\s\-]+", x)
            f = [[y] for y in t]
            f[-1] = forms(t[-1]) if re.fullmatch("[A-Za-z]+", t[-1]) else f[-1]
            if len(t) > 1 and re.fullmatch("[A-Za-z]{3,}", t[0]):
                f[0] = forms(t[0])
            P.append(r"(?<![A-Za-z])" + r"[\s\-]+".join("(?:%s)" % "|".join(map(re.escape, sorted(y, key=len, reverse=True))) if len(y) > 1 else re.escape(y[0]) for y in f) + r"(?![A-Za-z])")
            if len(t) == 1 and re.fullmatch("[a-z]{3,}", x):
                W.append(r"(?<![A-Za-z])%s(?:way|man|men|fire|shot|shots|light|line|lines|lid|lids|brow|brows|ball|work|held|hold|wood|place|stain|stains|stained|soaked|drop|drops|water|storm|fall|flake|flakes|coat|frame|step|bell|side|room|board|screen|print|fight|smith|smoke|steps|rail|bed|cloth|top)(?![A-Za-z])" % x)
        self.core = sorted({c[:2] for c in map(norm, map(str.lower, ko)) if c} | {f"{c[0]} {c[1]}" for c in map(norm, map(str.lower, ko)) if len(c) > 2} | {re.split(r"[\s\-]+", f)[0][:3].lower() for x in en if x.strip() for f in forms(x.rstrip("*").split()[0])})
        self.w = re.compile("|".join(P), re.I) if P else None
        self.c = re.compile("|".join(W), re.I) if W else None

    def hits(self, t, low):
        """그 낱말로 쓰인 곳 모두. 첫머리가 있는 자리만 맞춰 보아, 처음부터 훑는 것보다 몇 배 빠르다."""
        if not self.w:
            return []
        if len(t) != len(low):
            return list(self.w.finditer(t))
        out, end = [], 0
        for k in self._at(low):
            m = self.w.match(t, k) if k >= end else None
            if m and m.end() > k:
                out.append(m)
                end = m.end()
        return out

    def _at(self, low):
        at = set()
        for c in self.core:
            k = low.find(c)
            while k >= 0:
                at.add(k)
                k = low.find(c, k + 1)
        return sorted(at)

    def comp(self, t, low):
        """합성어로 쓰인 첫 자리 (앞에 세 글자까지 붙을 수 있다)."""
        if not self.c or len(t) != len(low):
            return self.c.search(t) if self.c else None
        for j in sorted({j for k in self._at(low) for j in range(max(0, k - 3), k + 1)}):
            m = self.c.match(t, j)
            if m:
                return m
        return None

    def may(self, low):
        return any(c in low for c in self.core)

    def any(self, t):
        return bool(self.w and self.w.search(t) or self.c and self.c.search(t))


def negative(t, m):
    """맞은 곳이 "피 없음", "no blood"처럼 금지·없음으로 쓰였는지."""
    if re.match(r"(?i)(?:no|not|never|without)\b", m.group(0)):
        return False
    ls = t.rfind("\n", 0, m.start()) + 1
    return t.startswith(("- 금지할 것", "- 금지"), ls) or bool(NEG.search(t[max(0, m.start() - 90):m.start()])) or bool(NEGKO.match(t[m.end():m.end() + 30]))


def plain(body):
    """찾을 때 빼는 것: 출처·장르·검색어 줄, 인용 뒤의 (영화 이름 #클립)."""
    t = "\n".join(ln for ln in body.split("\n") if not re.match(r"- (?:출처|장르|검색어)", ln))
    return re.sub(r'(?<=["”〉])\s?\([^()"]{0,80}#\d[^()"]*\)', " ", t)


def sortkey(k):
    m = re.match(r"(\d{2,3}) ([가-힣A-Z]{1,2})-(\d+)", k)
    return m.group(1), m.group(2), int(m.group(3))


class Content:
    """풀어 놓은 사전. items {번호: 본문} · lst {번호: (제목, 영화, 모델, 낱말들, 형태)} · idx [(낱말, [같은 뜻], [번호])] · tables {이름: 줄들} · scenes [(글, [번호], 형태)]."""

    def __init__(self, items, lst, idx, tables, scenes=(), meta=None):
        self.items, self.lst, self.meta = items, {k: tuple(v) for k, v in lst.items()}, dict(meta or {})
        self.idx = [(w, list(n), set(i)) for w, n, i in idx]
        self.tables, self.scenes = tables, [tuple(x) for x in scenes]
        self._plain, self._ex = {}, {r[0]: [x.strip() for x in r[1].split(",")] for r in tables.get("다른말", []) if len(r) > 1}
        self.notes = {}
        for r in tables.get("주의", []):
            self.notes.setdefault(r[0], []).append(r[1] if len(r) > 1 else "")
        self.expand = functools.lru_cache(maxsize=400)(self._expand)

    def raw(self):
        return {"items": self.items, "lst": self.lst, "idx": [(w, n, sorted(i)) for w, n, i in self.idx], "tables": self.tables, "scenes": self.scenes, "meta": self.meta}

    def text(self, i):
        t = self._plain.get(i)
        if t is None:
            p = plain(self.items[i])
            t = self._plain[i] = (p, p.lower())
        return t

    # ── 말 넓히기 ──
    def _expand(self, word):
        """말 하나를 한영 표로 넓힌다 → (한글 말들, 영어 말들, 뜻이 갈리는 줄 이름들)."""
        T, nw = self.tables.get("한영", []), norm(word).lower()
        base = lambda x: re.sub(r"\(.*\)$", "", x)                                                              # noqa: E731
        cell = lambda r, i: [x.strip() for x in (r[i] if len(r) > i else "").split(",") if x.strip() and x.strip() != "-"]      # noqa: E731
        rows = [r for r in T if norm(r[0]).lower() == nw]
        many = [] if rows else [r for r in T if base(norm(r[0])).lower() == nw]
        same = [] if rows else [r for r in T if nw in [norm(x).lower() for x in cell(r, 2)]]
        if many:
            many += [r for r in same if r not in many]
        rows = rows or many or same
        if not rows and re.search("[A-Za-z]", word):
            f = set(forms(word.strip()))
            rows = [r for r in T if cell(r, 1) and cell(r, 1)[0].lower() in f]
        ko, en = [], []
        if not rows or "(" not in word:
            (en if re.fullmatch(r"[A-Za-z][A-Za-z \-']*", word.strip()) else ko).append(word.strip())
        for r in rows:
            ko += [x for x in [r[0], *cell(r, 2)] if "(" not in x]
            en += cell(r, 1)
        uniq = lambda L: list({x.lower(): x for x in reversed(L)}.values())[::-1]                                 # noqa: E731
        return tuple(uniq(ko)), tuple(uniq(en)), tuple(r[0] for r in many)

    def pat(self, words):
        ko, en = [], []
        for w in words:
            a, b, _m = self.expand(w)
            ko += [x for x in a if x not in ko]
            en += [x for x in b if x not in en]
        return Pat(ko, en, self._ex), ko, en

    def loose(self, word):
        """표에 '같은 말'로만 적힌 말인지 (트럭 → 차량). 그러면 그 말이 없는 항목은 관련으로 내린다."""
        T, n = self.tables.get("한영", []), norm(word)
        return any(norm(r[0]) != n and n in [norm(x) for x in (r[2] if len(r) > 2 else "").split(",")] for r in T) and not any(norm(r[0]) == n for r in T)

    # ── 찾기 ──
    def find(self, words):
        """한 요소의 말들 → ({번호: (묶음 0~3, 점수, 구절)}, 한글 말들, 영어 말들). 말 하나를 넣으면 찾기.py와 같은 결과다."""
        words = [w for w in (str(x).strip() for x in words) if w]
        hits = {}
        allko, allen = [], []
        for w in words:
            ko, en, many = self.expand(w)
            allko += [x for x in ko if x not in allko]
            allen += [x for x in en if x not in allen]
            for i, h in self._one(w, ko, en, many).items():
                a = hits.get(i)
                hits[i] = h if a is None else (min(a[0], h[0]), a[1] + h[1] + 3, (a if a[0] <= h[0] else h)[2])
        return hits, allko, allen

    @functools.lru_cache(maxsize=120)      # noqa: B019  같은 말을 여러 요소가 쓴다. 창을 닫으면 사전째 버린다
    def _one(self, word, ko, en, many):
        pat = Pat(ko, en, self._ex)
        hits, own, near = {}, set(), set()
        bare = re.sub(r"\(.*\)$", "", word).strip()
        typed = Pat([bare], [], self._ex) if re.search("[가-힣]", bare) else None
        loose = typed is not None and "(" not in word and not many and bool(ko) and self.loose(word)
        nk, me = {norm(x) for x in ko}, norm(bare)
        for w, names, ids in self.idx:
            if norm(w) == me or norm(w) in nk:
                own |= ids
            elif me in [norm(n) for n in names]:
                near |= ids
        for i in self.items:
            t, low = self.text(i)
            if i not in own and i not in near and not pat.may(low):
                continue
            head = t.split("\n", 1)[0]
            ms = pat.hits(t, low)
            pos = [m for m in ms if not negative(t, m)]
            comp = pat.comp(t, low) if not ms else None
            k = 0 if i in own or (ms and ms[0].start() < len(head)) else 1 if pos else 3 if ms else 2 if i in near or comp else None
            if k is None:
                continue
            if k == 1 and "(" in word and typed and typed.w and typed.w.search(head):
                k = 0
            if loose and k < 2 and not typed.w.search(t):
                k = 2
            src = pos or ms or ([comp] if comp else [])
            m = next((x for x in src if x.start() > len(head)), src[0] if src else None)
            s = re.sub(r"\s+", " ", t[max(0, m.start() - SNIP):m.end() + SNIP]) if m else ""
            hits[i] = (k, min(len(pos), 5) + (6 if i in own else 0) + (4 if ms and ms[0].start() < len(head) else 0) + (5 if typed and typed.w and typed.w.search(head) else 0), s)
        return hits

    def scene(self, words, form="실사"):
        """영화별 색인에서 비슷한 장면의 클립 → 그 클립이 쓴 사전 번호들 {번호: 몇 클립}. 말이 모두 걸리는 클립부터, 없으면 하나 모자란 것까지."""
        ps = [self.pat([w])[0] for w in words]
        if not ps:
            return {}
        got = [(sum(p.any(t) for p in ps), refs) for t, refs, fo in self.scenes if form_ok(fo, form)]
        best = max((n for n, _r in got), default=0)
        out = {}
        if best >= max(1, len(ps) - 1) and (best > 1 or len(ps) == 1):
            for n, refs in got:
                if n == best:
                    for r in refs:
                        out[r] = out.get(r, 0) + 1
        return out

    def info(self, i):
        return self.lst.get(i, NONE)

    def title(self, i):
        return self.info(i)[0] or re.sub(r"^\S+\.\s*", "", self.items.get(i, "").split("\n", 1)[0])


def form_ok(fo, form):
    have = fo.split("/")
    return form == "모두" or (form == "애니" and have != ["실사"]) or form in have


# ── 장면의 요소들로 모으기 ─────────────────────────────────────
MODELS = {"seedance": ("S2.5", "S2.5D"), "kling": ("K4.0",)}


NOSTEM = set("evening building clothing lighting ceiling opening morning during nothing something everything anything string wedding red bed naked hundred sacred glasses always across".split())


def stems(w):
    """AI가 변화형으로 적은 영어(limping, drags)의 바탕꼴 후보. 앞이나 끝 낱말 하나만 바꾼다."""
    t, out = w.lower().split(), []
    for k in {0, len(t) - 1} if t else ():
        x = t[k]
        if x in NOSTEM or x.endswith("ss") or len(x) < 5:
            continue
        g = next((g for g in IRREG if x in g), None)
        if g:
            r = [g[0]]
        elif x.endswith("ing"):
            r = [x[:-3], x[:-3] + "e"] + ([x[:-4]] if len(x) > 6 and x[-4] == x[-5] and x[-4] not in "ls" else [])
        elif x.endswith("ied") or x.endswith("ies"):
            r = [x[:-3] + "y"]
        elif x.endswith("ed"):
            r = [x[:-2], x[:-1]] + ([x[:-3]] if len(x) > 5 and x[-3] == x[-4] and x[-3] not in "ls" else [])
        elif x.endswith("s"):
            r = [x[:-1]]
        else:
            continue
        out += [" ".join([*t[:k], y, *t[k + 1:]]) for y in r if len(y) > 2]
    return [x for x in dict.fromkeys(out) if x != w.lower()]


def _ideas(c, e):
    """한 요소의 말들을 뜻이 같은 것끼리 묶는다 (피·blood는 하나, 이마는 따로). → [[말, …], …]"""
    groups = []
    for w in dict.fromkeys([*e.get("ko", []), *e.get("en", [])]):
        ko, en, _m = c.expand(w)
        me = {norm(x).lower() for x in (w, *ko, *en, *(stems(w) if re.search("[A-Za-z]", w) else ()))}
        me |= {norm(x).lower() for p in e.get("pairs", []) if w in p for x in p}                  # AI가 준 한국어·영어 짝은 한 뜻
        if re.fullmatch("[가-힣]+", w):                              # 조사만 붙은 말(뺨에 · 피가)은 그 말(뺨 · 피)과 한 뜻
            me |= {x for x in (norm(y).lower() for y in (*e.get("ko", []),)) if x != w and w.startswith(x) and w[len(x):] in JOSA}
        same = [g for g in groups if g[1] & me]
        for g in same:
            groups.remove(g)
        groups.append(([x for g in same for x in g[0]] + [w, *(stems(w) if re.search("[A-Za-z]", w) else ())], me.union(*(g[1] for g in same))))
    return [list(dict.fromkeys(g[0])) for g in groups]


def _close(c, e, ids):
    """여러 뜻이 한 문장 안팎에서 함께 나오는지 → {번호: 더할 점수}. 긴 항목에 두 말이 따로 흩어져 있으면 그 장면이 아니다."""
    pats = []
    for g in _ideas(c, e):
        ko, en = [], []
        for w in g:
            a, b, _m = ([w], [], ()) if c.loose(w) else c.expand(w)          # 뺨처럼 '같은 말'로만 적힌 말은 넓히지 않는다 (얼굴, 타격)
            ko += [x for x in a if x not in ko]
            en += [x for x in b if x not in en]
        pats.append(Pat(ko, en, c._ex))
    out = {}
    for i in ids:
        t, low = c.text(i)
        at = [[m.start() for m in p.hits(t, low)] for p in pats]
        at = [x for x in at if x]
        gap = min((abs(a - b) for j, x in enumerate(at) for y in at[j + 1:] for a in x for b in y), default=9999)
        out[i] = .9 if gap <= 40 else .5 if gap <= 110 else 0 if gap <= 300 else None
    return out


def gather(c, elements, model="seedance", form="실사", scene=(), top=20):
    """요소들 [{name, ko, en, must}] → [{name, must, ko, en, n(걸린 항목 수), more(다른 형태), ids[앞에서부터], snip, both(여러 뜻이 함께 맞은 수)}].
    차례: 요소의 여러 뜻이 함께 맞는 것 → 같은 모델에서 성공한 것 → 제목에 나오는지·다른 요소와 비슷한 장면도 걸리는지.
    59에서는 낱말마다 점수를 더하기만 해서, '피'가 제목에 있는 항목이 '피'와 '이마'가 함께 나오는 항목보다 앞에 왔다 (59-1에서 고침)."""
    found = []
    for e in elements:
        en = e.get("en", [])
        base = [y for w in en for y in stems(w)]
        hits, ko, more = c.find(list(dict.fromkeys([*e.get("ko", []), *en, *base])))
        known = {x.lower() for w in (*e.get("ko", []), *en) for x in c.expand(w)[1]}
        found.append((e, hits, ko, [x for x in more if x.lower() in known or x not in base], [c.find(g)[0] for g in _ideas(c, e)]))
    near = c.scene(list(scene), form) if scene else {}
    good, out = MODELS.get(model, ()), []
    for k, (e, hits, ko, en, ideas) in enumerate(found):
        ids = [i for i in hits if form_ok(c.info(i)[4], form)]
        near_by = {i: x for i, x in _close(c, e, [i for i in ids if sum(1 for h in ideas if i in h and h[i][0] < 2) > 1]).items() if x is not None}
        others = [f[1] for j, f in enumerate(found) if j != k]

        def rank(i, hits=hits, others=others, ideas=ideas, near_by=near_by):
            has = [h[i][0] for h in ideas if i in h and h[i][0] < 2]
            s = sum(1.0 if x == 0 else .6 for x in has) + near_by.get(i, 0) + .15 * sum(1 for h in others if i in h and h[i][0] < 2) + .1 * min(3, near.get(i, 0)) - (0 if len(c.items[i]) > 160 else .5)
            if len(has) > 1 and i not in near_by:              # 두 말이 멀리 흩어져 있으면 한 말이 나온 것으로 친다
                s -= .6 * (len(has) - 1)
            return len(has) == 0, i not in near_by, not any(m in c.info(i)[2].split("/") for m in good), -round(s, 3), -hits[i][1], sortkey(i)
        ids.sort(key=rank)
        out.append({"name": e["name"], "must": bool(e.get("must")), "ko": ko, "en": en, "n": sum(1 for i in ids if hits[i][0] < 2), "more": len(hits) - len(ids), "ids": [i for i in ids if hits[i][0] < 2][:top] or ids[:top // 2], "both": len(near_by), "snip": {i: hits[i][2] for i in ids[:top]}})
    return out


KEEP = ("쓰임", "쓰는 법", "지정할 것", "금지할 것", "금지", "규칙", "주의", "구성")
ROOM = {"쓰는 법": 1500}


def excerpt(c, i, size=2300):
    """AI에게 보낼 만큼만: 제목과 쓰는 법·지정할 것. 출처·영화 이름·변형은 뺀다."""
    body = plain(c.items[i]).split("\n")
    out = [f"[사전 {i}] {c.title(i)}" + ("" if c.info(i)[4] == "실사" else f" ({c.info(i)[4]})")]
    for ln in body[1:]:
        m = re.match(r"- ([^:]{1,14}):\s*(.*)$", ln)
        if not m:
            if len(out) == 1 and ln.strip():
                out.append(ln.strip()[:600])
            continue
        if any(m[1].startswith(k) for k in KEEP):
            n = ROOM.get(m[1], 420)
            t = re.sub(r"\s*\((?:[^()\"]{0,40}#\d[^()\"]*)\)", "", m[2])
            out.append(f"- {m[1]}: " + (t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + " …"))
    out += [f"! 겪은 일: {x}" for x in c.notes.get(i, []) if x]
    t = "\n".join(out)
    return t if len(t) <= size else t[:size].rsplit(" ", 1)[0] + " …"


def auto(c, text, most=6):
    """AI 없이: 적어 둔 글에서 사전이 아는 말을 골라 요소로 삼는다 (AI에게 넘기기에 쓴다). 흔한 말일수록 뒤로."""
    low, out = " " + text + " ", []
    for r in c.tables.get("한영", []):
        if len(r) < 2 or "(" in r[0]:
            continue
        ko = [x.strip() for x in [r[0], *(r[2].split(",") if len(r) > 2 else [])] if len(norm(x)) > 1 and "(" not in x]
        en = [x.strip() for x in r[1].split(",") if len(x.strip()) > 3]
        p = Pat(ko, en, c._ex)
        n = len(p.w.findall(low)) if p.w else 0
        if n and p.may(low.lower()):
            out.append((r[0], n))
    size = {w: len(ids) for w, _n, ids in c.idx}
    out.sort(key=lambda x: (size.get(x[0], 400) > 900, -x[1], size.get(x[0], 400)))
    return [{"name": w, "ko": [w], "en": []} for w, _n in out[:most]]


ONLY = (("입김", r"\bvisible breath|breath (?:is|shows|fogs|mists|clouds)|vapou?r|exhal|\bfog of\b|(?:white|cold|warm) breath"),
        ("별명", r"mannequin|placeholder|previs|\b(?:the|a) (?:orange|yellow|red|purple|blue|green) (?:man|soldier|figure|one|person)\b"),
        ("수면", r"\b(?:water|lake|pond|river|sea|surface|bubble)"), ("오디오를", r"@오디오"), ("이전 버전의 금지", r"\b(?:run|running|cap)\b(?=.*\b(?:runs?|jog|cap)\b)"))


def words(c, text):
    """주의 단어 표와 대조 → [(걸린 말, 부를 수 있는 결과, 대신 쓰는 방식)]."""
    out = []
    for r in c.tables.get("주의단어", []):
        for term in (x.strip() for x in r[0].split(",") if x.strip()):
            p = re.compile(r"(?<![A-Za-z])" + re.escape(term[1:]) + r"(?![A-Za-z])") if term.startswith("=") else \
                re.compile(r"(?<![A-Za-z])" + r"[\s\-]+".join(map(re.escape, re.split(r"[\s\-]+", term))) + r"(?![A-Za-z])", re.I)
            m = p.search(text)
            if m and any(k in " ".join(r[1:3]) and not re.search(p, text, re.I) for k, p in ONLY):
                continue                                    # 그런 것이 나오는 컷에서만 맞는 주의
            if m:
                out.append((m[0], r[1] if len(r) > 1 else "", r[2] if len(r) > 2 else ""))
    return out
