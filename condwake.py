"""condwake — 기다림의 「깨울 대상」 표지(이슈 #20348).

다른 이슈의 닫힘·판 착지나 머지 요청의 착지를 기다리는 기다림은 조건 글(판 상태 줄 `기다림 <날짜> — <조건>` 또는 이슈 행
`resv_cond`)이 사람 글이라 기계가 못 읽는다. 그래서 조건 글 끝에 기계가 읽는 표지 하나를 붙인다.

    <사람 글 조건> [깨울 대상: #20179 판 4 · 큐 2707]

항목은 `#N`(이슈 N 닫힘)·`#N 판 k`(N 의 판 k 착지)·`큐 R`(머지 요청 R 이나 같은 일로 다시 올린 요청의 착지) 셋이다.
모두 채워지면 깨운다(`batch.wake_cond_met`).
표지를 못 읽으면 대상 없음이고 날짜 깨우기는 그대로다. 스키마를 늘리지 않으므로 두 자리가 한 규칙으로 읽힌다.
`pan_ledger`·`tracker` 만 import 한다 — `issues`·`batch` 가 이 모듈을 부른다(순환 없음)."""
import re
from dataclasses import dataclass

import pan_ledger
import tracker

MARK = "깨울 대상"
SEP = " · "
_MARK_RE = re.compile(rf"\s*\[{MARK}:\s*([^\[\]]*)\]\s*$")
_ISSUE_RE = re.compile(r"#(\d+)(?:\s*판\s*(\d+))?")
_MERGE_RE = re.compile(r"큐\s*(\d+)")
# 표지 없이 사람 글에 든 `#숫자` — 안내 줄(`hint`)을 낼지 가른다
_BARE_RE = re.compile(r"#\d+")

# 발사문·거절문·깨우기 글이 같이 싣는 안내 — 기다리는 것이 이슈·머지 요청이면 표지를 달라는 한 문장(정본은 pan_ledger — 이 모듈이 그쪽을 읽는다)
GUIDE, GUIDE_SHORT = pan_ledger.WAIT_GUIDE, pan_ledger.WAIT_GUIDE_SHORT

MET, FAILED, PENDING, MISSING = "met", "failed", "pending", "missing"
_PAN_DONE = ("끝남", "안 함")


@dataclass(frozen=True)
class Target:
    kind: str          # "issue" | "merge"
    n: int             # 이슈 번호 또는 머지 요청 번호
    k: int = 0         # issue 일 때 판 번호(0 이면 이슈 닫힘)


def parse(cond: str) -> list[Target]:
    """조건 글 끝의 표지를 읽는다 — 없거나 항목 하나라도 꼴이 틀리면 []. 같은 항목은 한 번만."""
    m = _MARK_RE.search(cond or "")
    if m is None:
        return []
    out: list[Target] = []
    for raw in m.group(1).split("·"):
        item = raw.strip()
        if im := _ISSUE_RE.fullmatch(item):
            t = Target("issue", int(im.group(1)), int(im.group(2) or 0))
        elif mm := _MERGE_RE.fullmatch(item):
            t = Target("merge", int(mm.group(1)))
        else:
            return []
        if t not in out:
            out.append(t)
    return out


def _item(t: Target) -> str:
    if t.kind == "merge":
        return f"큐 {t.n}"
    return f"#{t.n} 판 {t.k}" if t.k else f"#{t.n}"


def fmt(targets) -> str:
    """표지 글(` [깨울 대상: …]` 앞 공백 없이). 대상이 없으면 ''."""
    items: list[str] = []
    for t in targets:
        s = _item(t)
        if s not in items:
            items.append(s)
    return f"[{MARK}: {SEP.join(items)}]" if items else ""


def strip(cond: str) -> str:
    """조건 글에서 표지를 뗀 사람 글."""
    return _MARK_RE.sub("", cond or "").rstrip()


def attach(cond: str, targets) -> str:
    """조건 글 끝에 표지를 붙인다 — 있던 표지는 갈아 끼운다. 대상이 없으면 조건 글 그대로(있던 표지도 뗀다)."""
    base = strip(cond)
    mark = fmt(targets)
    return f"{base} {mark}" if mark and base else (mark or base)


_ITEM_RE = re.compile(r"#\s*(\d+)(?:\s*판\s*(\d+))?|큐\s*(\d+)")


def parse_items(text: str) -> list[Target] | None:
    """창의 조건 칸 글 → 대상 목록(이슈 #20485 3-2 판단 15). 쉼표·「·」·띄어쓰기로 잇는다. 빈 글은 [], 항목 밖 글이 남으면 None."""
    out = []

    def take(m):
        out.append(Target("merge", int(m.group(3))) if m.group(3) else Target("issue", int(m.group(1)), int(m.group(2) or 0)))
        return " "
    rest = _ITEM_RE.sub(take, text or "")
    if re.sub(r"[\s,·]+", "", rest):
        return None
    return list(dict.fromkeys(out))


def mark_body(cond: str) -> str:
    """조건 글 끝 표지 안 글(문법 밖이어도 그대로), 없으면 ""."""
    m = _MARK_RE.search(cond or "")
    return m.group(1).strip() if m else ""


def describe(t: Target) -> str:
    if t.kind == "merge":
        return f"큐 {t.n} 머지"
    return f"#{t.n} 판 {t.k} 착지" if t.k else f"#{t.n} 닫힘"


def describe_all(targets) -> str:
    return SEP.join(describe(t) for t in targets)


def last_try(conn, t: Target):
    """머지 대상 `t` 와 같은 일(저장소·가지·PC·base, `merge_queue._same_work`)의 가장 늦은 요청 행. 없는 요청이면 None. 다시 올린 것이 없으면
    `t` 자신이다(이슈 #20837)."""
    r = conn.execute("SELECT n.id FROM merge_request o JOIN merge_request n ON n.repo=o.repo AND n.branch=o.branch AND n.base=o.base"
                     " AND COALESCE(n.pc,'')=COALESCE(o.pc,'') AND n.id>=o.id WHERE o.id=? ORDER BY n.id DESC LIMIT 1",
                     (t.n,)).fetchone()
    return tracker.merge_req(conn, r[0]) if r else None


def _raised_again(conn, t: Target) -> str:
    """실패·취소로 끝난 요청 `t` 의 지금 — 같은 일의 뒤 요청이 하나라도 착지했으면 MET, 열려 있으면 PENDING, 없거나 모두 실패·취소면 FAILED.
    고쳐서 다시 올린 요청은 번호가 달라, 옛 번호만 보면 들어가도 못 깨운다(이슈 #20837)."""
    got = {s for (s,) in conn.execute(
        "SELECT n.state FROM merge_request o JOIN merge_request n ON n.repo=o.repo AND n.branch=o.branch AND n.base=o.base"
        " AND COALESCE(n.pc,'')=COALESCE(o.pc,'') AND n.id>o.id WHERE o.id=?", (t.n,))}
    if "merged" in got:
        return MET
    return PENDING if got.intersection(tracker.MERGE_OPEN_STATES) else FAILED


def state(conn, t: Target) -> str:
    """`met`(채워짐)·`failed`(머지 요청이 실패·취소로 끝남)·`pending`(아직)·`missing`(없는 이슈·판·요청). 실패·취소로 끝난 머지 요청은
    같은 일로 다시 올린 것까지 본다(`_raised_again`)."""
    if t.kind == "merge":
        req = tracker.merge_req(conn, t.n)
        if req is None:
            return MISSING
        if req["state"] == "merged":
            return MET
        return _raised_again(conn, t) if req["state"] in ("failed", "canceled") else PENDING
    row = tracker.get(conn, t.n)
    if row is None:
        return MISSING
    if row["state"] == "done":
        return MET
    if not t.k:
        return PENDING
    pan = next((p for p in (pan_ledger.parse_ledger(row["body"] or "") or []) if p.k == t.k), None)
    if pan is None:
        return MISSING
    return MET if pan.state in _PAN_DONE else PENDING


def left(conn, cond: str) -> tuple[Target | None, list[Target]]:
    """조건 글의 깨울 대상 가운데 화면이 말할 것 — (실패로 끝난 머지 요청, 아직 안 온 것들). 판정은 깨우기와 같은 `state` 라, 다시 올려
    착지한 실패는 채워진 것이라 빠지고 다시 올려 열려 있으면 안 온 것에 든다."""
    got = [(state(conn, t), t) for t in parse(cond)]
    failed = next((t for s, t in got if s == FAILED), None)
    return failed, [t for s, t in got if s == PENDING]


def waiting_text(conn, cond: str) -> str:
    """조건 글의 깨울 대상 가운데 아직 안 온 것 → 「#20485 판 3 착지 기다림」·「#7 닫힘 외 2 기다림」(이슈 #20537). 실패로 끝난 머지 요청은 깨우지
    않으므로 먼저 「큐 9 머지 실패」라고 한다. 표지가 없거나 남은 대상이 없으면 "" — 부르는 쪽이 조건 글로 말한다."""
    return left_text(*left(conn, cond))


def left_text(failed: Target | None, wait: list[Target]) -> str:
    """`left` 의 답 → `waiting_text` 의 글."""
    if failed is not None:
        return f"{describe(failed)} 실패"
    if not wait:
        return ""
    return describe(wait[0]) + (f" 외 {len(wait) - 1}" if len(wait) > 1 else "") + " 기다림"


def hint(cond: str) -> str:
    """표지 없이 조건 글에 `#숫자` 가 들면 안내 한 줄, 아니면 ''. 거절하지 않는다."""
    if parse(cond) or not _BARE_RE.search(cond or ""):
        return ""
    return ("조건 대상이 이슈·머지면 `--cond-issue <번호>[:<판>]`·`--cond-merge <요청번호>` 를 달아라 — "
            "안 달면 날짜까지 잔다")


def check_new(conn, iid: int, cond: str) -> tuple[int, str]:
    """새로 거는 기다림의 표지 검사 — `(200, "")` 이면 통과(표지가 없어도 통과). 없는 이슈·판·요청은 400, 자기 이슈를 판 없이
    걸면 400(닫히면 깨울 일이 없다), 이미 실패한 요청도 400, 대상이 이미 다 채워졌으면 409(기다리지 말고 이어라).
    하나라도 남았으면 받는다. 거절문은 쓰기 앞에서 낸다 — 아무것도 남기지 않았다."""
    targets = parse(cond)
    if not targets:
        if f"[{MARK}" in (cond or ""):
            return 400, (f"`[{MARK}: …]` 표지를 못 읽는다 — 조건 글 끝에 `[{MARK}: #번호 · #번호 판 k · 큐 번호]` 꼴로 두거나 "
                         "`--cond-issue`·`--cond-merge` 로 달아라. 아무것도 남기지 않았다")
        return 200, ""
    states = []
    for t in targets:
        if t.kind == "issue" and t.n == iid and not t.k:
            return 400, f"자기 이슈(#{iid})를 판 없이 걸 수 없다 — 닫히면 깨울 일이 없다. 아무것도 남기지 않았다"
        s = state(conn, t)
        if s == MISSING:
            if t.kind == "merge":
                what = "머지 요청"
            else:
                what = "이슈" if tracker.get(conn, t.n) is None else "판"
            return 400, f"깨울 대상 {_item(t)} 의 {what}이 없다 — 번호를 확인하라. 아무것도 남기지 않았다"
        if s == FAILED:
            return 400, (f"깨울 대상 {_item(t)} 는 이미 실패·취소로 끝났다 — 착지하지 않는 요청을 기다리지 마라. "
                         "아무것도 남기지 않았다")
        states.append(s)
    if all(s == MET for s in states):
        return 409, (f"깨울 대상({describe_all(targets)})은 이미 모두 끝났다 — 사람 글로 적은 남은 조건이 있으면 "
                     "`--cond-issue`·`--cond-merge` 를 빼고 날짜로만 다시 걸고, 없으면 이어라. 아무것도 남기지 않았다")
    return 200, ""
