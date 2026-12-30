"""합격선의 「밖」이 열린 이슈가 이미 하는 일인지 낱말로 맞춘다(이슈 #20836, 설계 9절).

「EdgeSquare 게이트는 이번 일에 넣지 않는다」만 읽은 사람은 그 일이 다른 이슈에서 이미 되고 있는지 알 수 없었다. 그래서 그런
구절이 열린 이슈의 제목과 맞으면, 번호를 글에 적거나 `--not-same` 으로 지나기 전에는 올리지 않는다. 구절과 낱말을 뽑는 법은
최근 2주의 카드를 잰 규칙 그대로다 — 바꾸면 다시 잰다.
"""
import re

import secretary_ledger
import tracker

_JOSA = re.compile(r"(?:은|는|이|가|을|를|의|에|도|와|과|로|으로|까지|만|에서)$")
_WORD = re.compile(r"[A-Za-z0-9가-힣]+")
_STOP = frozenset("이번 일 판 것 넣지 않는다 이슈 관제소 다음 그 밖 기능 화면 고치기 시간 하는 않는 새 설정 자리 시험 바꾸기 있는 때 수".split())
_OUT = re.compile(r"밖|넣지 않|빼고|제외")
_NAMED = re.compile(r"#(\d+)")
# `issue-scope` 가 짓는 「밖」 칸 — 다음 칸 머리나 글 끝까지다
_OUT_FIELD = re.compile(r"^- 밖:(.*?)(?=^- (?:고객 실행 조건|피하고 싶은 방식):|\Z)", re.M | re.S)
TITLE_MAX = 60      # 거절문의 제목 — 옛 `issue-scope` 는 답의 앞 300자만 찍는다
SHOWN = 3           # 제목까지 보이는 수 — 나머지는 번호만 보인다


def words(s):
    return {(_JOSA.sub("", w) if len(w) > 2 else w).lower() for w in _WORD.findall(s)} - _STOP


def same_work(text, issues, *, every=False):
    """`issues` 는 [(번호, 제목)]. `every` 면 글 전체가 「밖」이다(`issue-scope --out`)."""
    named = {int(n) for n in _NAMED.findall(text)}
    titles = [(i, t, words(t)) for i, t in issues if i not in named]
    hits = {}
    for clause in re.split(r" — |(?<=다)\. |\n", text):
        if not every and not _OUT.search(clause):
            continue
        for part in re.split(r",|·|와 |과 ", clause):
            w = words(part)
            for i, t, tw in titles:
                k = len(w & tw)
                if k >= 2 and k / min(len(w), len(tw)) >= .5:
                    hits[i] = t
    return list(hits.items())


def refusal(conn, iid, text, *, every=False, not_same=()):
    """거절문, 겹치는 것이 없으면 ''. 견주는 것은 끝나지 않은 이슈의 번호와 제목이다 — 동료의 팀 이슈도 본다. 자기 자신(팀으로
    올리기 전후의 번호), 일반 대화(`issue_task` 가 가린다), 조수 이슈, `not_same` 의 번호, 글에 적은 번호는 보지 않는다."""
    skip = set(tracker.talk_ids(conn, iid))
    for n in [*not_same, *_NAMED.findall(text)]:
        skip |= {int(n), tracker.forward_sealed(conn, int(n))}      # 올리기 전 번호로 적어도 적은 것이다
    states = [s for s in tracker.STATES if s != "done"]
    rows = conn.execute(f"SELECT id, title, tags FROM issue_task WHERE state IN ({','.join('?' * len(states))})"
                        " ORDER BY id DESC", states)
    hits = same_work(text, [(r["id"], r["title"]) for r in rows
                            if r["id"] not in skip and not secretary_ledger.is_any(r)], every=every)
    if not hits:
        return ""
    flags = " ".join(f"--not-same {i}" for i, _t in hits)
    rest = hits[SHOWN:]
    return "\n".join([
        "합격선의 「밖」이 열린 이슈가 이미 하는 일일 수 있다. 같은 일이면 그 번호를 글에 적고, 아니면 "
        f"issue-ask 나 issue-scope 에 {flags} 를 붙여 다시 올린다.",
        *(f"- #{i} 「{t if len(t) <= TITLE_MAX else t[:TITLE_MAX] + '…'}」 가 이미 하는 일인가" for i, t in hits[:SHOWN]),
        *([f"- 외 {len(rest)}건: {', '.join(f'#{i}' for i, _t in rest)} — 위의 번호를 한 번에 모두 붙여 다시 올릴 수 있다"] if rest else [])])


def scope_refusal(conn, iid, text, *, not_same=()):
    """`issue-scope` 의 합격선 글 → 거절문이나 ''. 「밖」 칸만 맞추고, 번호는 글 어디에 적었든 적은 것이다."""
    out = _OUT_FIELD.search(text)
    if not out:
        return ""
    return refusal(conn, iid, out.group(1), every=True, not_same=(*not_same, *_NAMED.findall(text)))
