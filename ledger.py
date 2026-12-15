"""ledger — 계획 원장(조정 이슈 본문의 마커 구획) 읽기·형식 검사(이슈 #841 spec 11.1).

쓰는 쪽은 조정자 하나다(`bin/issue-ledger` → `POST /issues/<N>/ledger`). 관제소는 원장을
고치지 않는다 — 두 쪽이 같은 표를 고치면 서로 덮어써 갱신을 잃는다. 관제소의 몫은
사건 기록(`coord_event`)이다. 이 모듈은 순수 함수뿐이다."""
import re
from typing import NamedTuple

import claude_run

BEGIN = "<!-- 계획원장:시작 -->"
END = "<!-- 계획원장:끝 -->"
HEAD = "## 계획 원장"
COLUMNS = ("조각", "합격선 요약", "의존", "파일 영역", "모델", "상태")
STATES = ("계획", "대기", "발사", "닫힘", "머지", "막힘", "버림")
DRAFT_STATES = ("계획", "버림")      # 이슈를 만들기 전(안N) 행이 가질 수 있는 상태
NO_DEP = "—"
MAX_ROWS = 40
MAX_CHARS = 6000                    # 본문은 발사문마다 붙는다(#494 — 8,000자가 발사문을 잠식)
# 번호는 1부터, 앞자리 0 없이 — `#0901` 이 `#901` 과 같은 이슈로 읽히면서 중복 검사(문자열 비교)를 비껴가면
# `row_of` 가 먼저 나온 행만 본다. `#0`·`안0` 은 번호가 아니다.
_FRAG_RE = re.compile(r"\A(?:#([1-9][0-9]{0,5})|안([1-9][0-9]{0,2}))\Z")
# 파일 영역 한 칸 = 저장소 이름 + `:` + **저장소 안 상대 경로**. 저장소 이름은 영문·숫자로 시작한다(`.`·`..`
# 이 이름이 되지 않게). 절대 경로(`/` 시작)와 홈(`~`)은 이 정규식의 눈앞 부정이 거절하고, `..` 구간은
# `_escapes_repo` 가 거절한다.
_AREA_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._-]*:(?![/~])[A-Za-z0-9._@+/-]+\Z")
_SEP_CELL_RE = re.compile(r"\A:?-{3,}:?\Z")


class Row(NamedTuple):
    frag: str
    issue: object
    summary: str
    deps: tuple
    areas: tuple
    model: str
    effort: str
    state: str


def _escapes_repo(area):
    """`..` 경로 구간이 있나 — 저장소 안 상대 경로가 저장소 밖으로 나가는 길. 구간(`/` 로 쪼갠 한
    조각)이 **정확히** `..` 일 때만이다: `a..b/c`·`.github/x`·`..a/b` 처럼 점이 이름에 들어 있을
    뿐인 것은 괜찮다. 안으로 되돌아오는 `a/../b` 도 거절한다 — 정규형으로 적을 수 있는 것을 `..`
    로 적을 까닭이 없고, 구간 하나만 보면 되는 검사가 우회 여지도 적다. `area` 는 `_AREA_RE` 를
    통과한 값이다(콜론이 하나다)."""
    return ".." in area.split(":", 1)[1].split("/")


def _cells(line):
    s = line.strip()
    if not (s.startswith("|") and s.endswith("|")) or len(s) < 2:
        return None
    return [c.strip() for c in s[1:-1].split("|")]


def _head_index(lines):
    """맨 앞 머리 줄(`## 계획 원장`)의 인덱스 — 첫 비지 않은 줄이 머리일 때만이고, 아니면 None. 머리는
    한 줄뿐이다: 둘째 머리나 표 뒤의 머리는 표 밖 줄이다."""
    for i, ln in enumerate(lines):
        if ln.strip():
            return i if ln.strip() == HEAD else None
    return None


def table_text(text):
    """원장 글에서 맨 앞 머리 줄을 뗀 표 글(앞뒤 빈 줄 없음) — 구획에 실을 몫이다(`_apply_marked` 가 머리를
    다시 두른다). 머리가 없으면 앞뒤 공백만 뗀다. 상한(`MAX_CHARS`)도 이 글에서 잰다 — 같은 표는 머리가
    있든 없든 같은 판정이다."""
    lines = (text or "").splitlines()
    head = _head_index(lines)
    if head is not None:
        lines = lines[head + 1:]
    return "\n".join(lines).strip()


def _by_line(errs):
    """오류를 줄 번호순으로 — 표 전체에 걸린 것(0)은 맨 끝. 같은 줄은 들어온 순서 그대로다."""
    return sorted(errs, key=lambda e: (e[0] == 0, e[0]))


def parse(text):
    """원장 글 → (행, 오류). 오류는 (줄 번호, 사유) — 줄 번호는 **받은 글의 줄 번호**(1부터, 머리 줄과
    빈 줄도 센다)이고 표 전체에 걸린 것은 0.

    글 안의 줄은 셋뿐이다: 빈 줄, 맨 앞의 `## 계획 원장` 머리 한 줄, 표 줄(`|` 로 시작). 그 밖의 줄 —
    앞 파이프가 빠진 행·전각 `｜` 행·설명 글·다른 구획의 마커 줄 — 은 「표 밖 줄이다」 오류다. 말없이 건너뛰면
    행이 사라진 채 쓰기가 통과해 본문에는 보이는데 `counts_line`·`row_of` 는 못 보는 행이 남고, 마커 줄은 뒤의
    `issue-scope` 쓰기가 거기서 잘라 원장 끝 마커를 지운다. 표 줄 안(칸)에 HTML 주석 여는 표지 `<!--` 가
    있어도 같은 까닭으로 오류다."""
    lines = (text or "").splitlines()
    head_i = _head_index(lines)
    table, errs = [], []
    for i, ln in enumerate(lines):
        s = ln.strip()
        if not s or i == head_i:
            continue
        if s.startswith("|"):
            table.append((i + 1, ln))
        else:
            shown = s if len(s) <= 40 else s[:40] + "…"
            errs.append((i + 1, f"표 밖 줄이다 — 표 줄은 반각 「|」 로 시작해야 한다(빈 줄과 맨 앞 「{HEAD}」 "
                                f"머리만 예외): {shown!r}"))
    if len(table) < 2:
        errs.append((0, "표가 없다 — 머리 줄과 구분 줄이 있어야 한다"))
        return [], _by_line(errs)
    for n, ln in table:
        if "<!--" in ln:
            errs.append((n, "표 줄에 HTML 주석 표지(<!--)가 있다 — 다른 구획의 마커를 깨므로 못 싣는다"))
    rows, seen = [], set()
    (hn, head_ln), (sn, sep) = table[0], table[1]
    if tuple(_cells(head_ln) or ()) != COLUMNS:
        errs.append((hn, "머리 줄은 「| " + " | ".join(COLUMNS) + " |」 여야 한다"))
    sc = _cells(sep) or []
    if len(sc) != len(COLUMNS) or not all(_SEP_CELL_RE.match(c) for c in sc):
        errs.append((sn, f"구분 줄은 칸 {len(COLUMNS)}개의 「|---|」 여야 한다"))
    for n, ln in table[2:]:
        c = _cells(ln)
        if c is None or len(c) != len(COLUMNS):
            errs.append((n, f"칸이 {len(COLUMNS)}개가 아니다"))
            continue
        frag, summary, dep, area, model, state = c
        m = _FRAG_RE.match(frag)
        if not m:
            errs.append((n, f"조각 칸은 #번호 또는 안번호다: {frag!r}"))
            continue
        if frag in seen:
            errs.append((n, f"하위 이슈가 두 번 나온다: {frag}"))
            continue
        seen.add(frag)
        issue = int(m.group(1)) if m.group(1) else None
        if not summary:
            errs.append((n, "합격선 요약이 비었다"))
        if state not in STATES:
            errs.append((n, f"상태는 {'·'.join(STATES)} 중 하나다: {state!r}"))
        elif issue is None and state not in DRAFT_STATES:
            errs.append((n, f"이슈를 만들기 전(안번호) 행은 계획·버림만 된다: {state}"))
        deps = ()
        if dep != NO_DEP:
            toks = tuple(t.strip() for t in dep.split(","))
            if not toks or not all(_FRAG_RE.match(t) for t in toks):
                errs.append((n, f"의존 칸은 「{NO_DEP}」 또는 「#a, #b」다: {dep!r}"))
            else:
                deps = toks
        areas = tuple(a.strip() for a in area.split(",") if a.strip())
        bad = [a for a in areas if not _AREA_RE.match(a)] or ([] if areas else ["(빈 칸)"])
        if bad:
            errs.append((n, "파일 영역은 「저장소:상대경로」다(~/·/home/ 같은 절대 경로 금지): "
                            + ", ".join(bad)))
        up = [a for a in areas if _AREA_RE.match(a) and _escapes_repo(a)]
        if up:
            errs.append((n, "파일 영역에 「..」 구간이 있다 — 저장소 안 상대 경로만 받는다: "
                            + ", ".join(up)))
        mm = model.split("·")
        if (len(mm) != 2 or mm[0] not in claude_run.MODELS
                or mm[1] not in claude_run.EFFORT_LEVELS):
            errs.append((n, f"모델 칸은 「모델·effort」({'/'.join(claude_run.MODELS)} · "
                            f"{'/'.join(claude_run.EFFORT_LEVELS)})다 — 기본은 안 받는다: "
                            f"{model!r}"))
            mm = ["", ""]
        rows.append(Row(frag, issue, summary, deps, areas, mm[0], mm[1], state))
    known = {r.frag for r in rows}
    for r in rows:
        for d in r.deps:
            if d == r.frag:
                errs.append((0, f"{r.frag} 가 자기 자신에 의존한다"))
            elif d.startswith("안") and d not in known:
                errs.append((0, f"{r.frag} 의 의존 {d} 가 표에 없다"))
    return rows, _by_line(errs)


def validate(text):
    """쓰기 전 검사 — (행, 오류). 크기 상한을 더한다(표 글에서 잰다 — 머리 줄·앞뒤 빈 줄은 안 센다)."""
    rows, errs = parse(text)
    if len(rows) > MAX_ROWS:
        errs.append((0, f"하위 이슈가 {len(rows)}개다 — {MAX_ROWS}개까지"))
    n = len(table_text(text))
    if n > MAX_CHARS:
        errs.append((0, f"원장이 {n:,}자다 — {MAX_CHARS:,}자까지(본문은 발사문마다 붙는다)"))
    return rows, errs


def section(body):
    """본문의 원장 구획 안 텍스트(머리 제외) — 없거나 짝이 깨졌으면 ''."""
    if not markers_ok(body) or BEGIN not in (body or ""):
        return ""
    inner = body.split(BEGIN, 1)[1].split(END, 1)[0].strip()
    if inner.startswith("## "):
        inner = inner.split("\n", 1)[1] if "\n" in inner else ""
    return inner.strip()


def markers_ok(body):
    """두 마커가 짝인가 — 둘 다 없거나, 하나씩 있고 시작이 앞이다. 한쪽만 지워진
    본문에 `_apply_marked` 를 부르면 두 번째 구획이 붙는다(spec 11.1)."""
    body = body or ""
    b, e = body.count(BEGIN), body.count(END)
    if b == 0 and e == 0:
        return True
    return b == 1 and e == 1 and body.index(BEGIN) < body.index(END)


def counts_line(rows):
    """「조각 k개(계획 a · 대기 b · …)」 — 0인 상태는 뺀다. 순서는 STATES."""
    n = {s: 0 for s in STATES}
    for r in rows:
        if r.state in n:
            n[r.state] += 1
    inner = " · ".join(f"{s} {n[s]}" for s in STATES if n[s])
    return f"하위 이슈 {len(rows)}개({inner})" if inner else f"하위 이슈 {len(rows)}개"


def row_of(rows, iid):
    return next((r for r in rows if r.issue == int(iid)), None)
