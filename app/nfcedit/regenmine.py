"""비슷한 컷에서 성공한 내 프롬프트를 사전보다 먼저 참고한다 (중간본 60-1). 파일을 모르는 글·규칙만 둔다.

사전은 다른 영화에서 성공한 것이고, 이것은 이 사용자가 만들어 이 영화에 넣은 것이다. 인물·장소·옷·카메라 말투가 가장 가깝다.
AI가 찾을 말을 정할 때 목록에서 번호로 고른다(따로 묻지 않는다). 사전을 끄면 낱말로 가린다.
"""
from __future__ import annotations

from functools import lru_cache

from .lessons import _words
from .regen import carry, web

SHOW, USE, ROOM = 12, 2, 3600        # AI에게 보일 수, 본문을 보낼 수, 하나의 글자 수
NEAR = 5                             # 낱말로만 가릴 때: 같은 낱말이 이만큼

NOTE = """성공한 내 프롬프트 (이 사용자가 만들어 영화에 넣은 비슷한 컷. 사전 항목보다 먼저 참고한다)
- 동작과 카메라를 못박은 방식, 문장의 길이와 순서를 배운다. 잘 통한 문장은 이 컷의 일에 맞게 고쳐 써도 된다.
- 그 컷에서만 일어난 일, 초, 그 컷의 인물 자리와 소품은 가져오지 않는다. [원래 첨부 …]는 이번 첨부가 아니다.
- 앞의 규칙, '만들기 전에 정한 것', 사용자의 교훈과 부딪치면 그쪽을 따른다.
- 실제로 참고했으면 used에 번호(내 1)와 무엇을 가져왔는지 적는다."""


@lru_cache(2000)
def _carry(text):
    return carry(text).strip()


def body(row):
    return _carry(row.get("prompt") or "")


def gist(row):
    """목록에 보일 한 줄: 무슨 일이 있는 컷인지."""
    a = " ".join([str(row.get("action") or ""), *(str(q.get("a") or "") for q in row.get("qa") or [] if isinstance(q, dict))]).strip()
    return " ".join((a[:90] + " / " if a else "").split()) + " " + " ".join(body(row).split())[:170]


def near(rows, topic, model, skip="", was=""):
    """[(점수, 기록)] 비슷한 것부터. 같은 모델만, 지금 다시 만드는 그 컷(skip, was)은 뺀다."""
    t, out, was = _words(topic), [], " ".join(web(was).split())
    for i, r in enumerate(rows):
        if r.get("model") != model or r.get("id") == skip or len(body(r)) < 60 or (was and " ".join(web(r["prompt"]).split()) == was):
            continue
        out.append((len(t & _words(" ".join([str(r.get("action") or ""), body(r)]))), i, r))
    out.sort(key=lambda x: (-x[0], -x[1]))
    return [(s, r) for s, _i, r in out[:SHOW]]


def menu(got):
    return "\n".join(f"{i}. [{'연결 컷' if r.get('kind') == 'link' else '한 컷'} · {r.get('sec')}초] {gist(r)}" for i, (_s, r) in enumerate(got, 1))


def auto(got):
    return [r for s, r in got if s >= NEAR][:USE]


def mark(rows):
    """고른 것을 기억할 모양."""
    return [{"id": f"내 {i}", "root": r.get("id"), "title": gist(r)[:120], "at": str(r.get("at") or "")[:10]} for i, r in enumerate(rows, 1)]


def sheet(marks, rows):
    by = {r.get("id"): r for r in rows}
    out = [f"\n내 {k['id'][2:]} ({by[k['root']].get('sec')}초)\n" + body(by[k["root"]])[:ROOM] for k in marks if k["root"] in by]
    return NOTE + "\n" + "\n".join(out) if out else ""
