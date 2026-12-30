"""secretary_ledger — 조수 원장(조수 이슈 본문의 마커 구획) 읽기·형식 검사(이슈 #20111 설계 3.4).

한 행이 「아직 끝나지 않은 맡은 일」 하나이고, 세대가 바뀌면 새 세대는 이것부터 읽는다. 쓰는 쪽은 조수 하나다
(`bin/secretary-ledger` → `POST /issues/<N>/secretary-ledger`). 순수 함수뿐이고 콘솔 모듈을 싣지 않는다.
조정자의 계획 원장(`ledger`)과 꼴은 같지만 칸 가르기와 마커 판정이 달라 함께 쓰지 않는다."""
import datetime
import re
from typing import NamedTuple

# 화면·알림에 서는 이름의 정본(이슈 #20111 판 3 — 이름을 바꾸면 여기 한 줄). 조사는 글마다 손으로 맞춘다. 콘솔 모듈을 싣지 않는
# 이 모듈에 두어 `sessionchat`·`talkflow` 처럼 `secretary`·`tempsec` 을 못 싣는(순환) 모듈도 같은 값을 읽는다.
NAME = "조수"
TEMP_NAME = "임시 " + NAME
TAG = "조수"
TEMP_TAG = "임시조수"               # 임시 조수 이슈(조수 이슈의 자식) — 조수 태그와 낱말이 달라 둘째 조수로 안 읽힌다
BEGIN = "<!-- 조수원장:시작 -->"
END = "<!-- 조수원장:끝 -->"
HEAD = "## 조수 원장"
ANCHOR = "ledger"                   # 이슈 상세에서 원장 머리글의 닻(`/issues/<N>#ledger`, 이슈 #20640) — web/idhead.js 가 접힌 본문을 편다
LOG_HEAD = "[조수 원장]"
DAY_HEAD = "[조수 하루]"
COLUMNS = ("받은 때", "요청", "상태", "걸린 것", "다음")
STATES = ("진행", "넘김", "답 대기", "배경", "끝")
DONE = "끝"
NONE = "—"
EMPTY = "| " + " | ".join(COLUMNS) + " |\n" + "|---" * len(COLUMNS) + "|"
MAX_ROWS = 40
MAX_CHARS = 6000                    # 원장은 새 세대의 발사문에 통째로 실린다
_AT_RE = re.compile(r"(?:0[1-9]|1[0-2])-(?:0[1-9]|[12][0-9]|3[01]) (?:[01][0-9]|2[0-3]):[0-5][0-9]")
_SEP_CELL_RE = re.compile(r":?-{3,}:?")
_PIPE_RE = re.compile(r"(?<!\\)\|")
# 상태 → 「걸린 것」에 하나 이상 있어야 하는 것과 거절 사유. 다음 세대가 이것으로 일을 되찾는다.
_TIES = {
    "넘김": (re.compile(r"(?<![0-9A-Za-z_#])#[1-9][0-9]*(?![0-9A-Za-z_]|\.[0-9])"),
           "「넘김」 행의 걸린 것에는 띄운 이슈 #번호가 있어야 한다"),
    "답 대기": (re.compile(r"(?<![0-9A-Za-z_.])[1-9][0-9]*\.[1-9][0-9]*(?![0-9A-Za-z_]|\.[0-9])"),
             "「답 대기」 행의 걸린 것에는 올린 결정 <이슈>.<번호>(예: 20111.3)가 있어야 한다"),
    "배경": (re.compile(r"(?<![0-9A-Za-z_.@-])secretary-[0-9A-Za-z]"),
           "「배경」 행의 걸린 것에는 secretary- 로 시작하는 유닛 이름이 있어야 한다"),
}
# 마커는 줄 머리에 홀로 선 줄만이다 — 구획을 갈아 끼우는 `issues._apply_marked` 와 같은 잣대라야, 문장 안에
# 인용한 마커를 한쪽만 구획으로 세어 둘째 쓰기부터 짝이 깨졌다고 거절하는 일이 없다.
_BEGIN_RE, _END_RE = (re.compile(rf"^{re.escape(m)}[ \t]*\r?$", re.M) for m in (BEGIN, END))


class Row(NamedTuple):
    at: str
    ask: str
    state: str
    ties: str
    next: str


def is_secretary(row):
    """조수 이슈인가 — 쉼표로 쪼갠 태그 전체를 비교한다. 행이 없거나 비면(없는 이슈) 거짓."""
    return bool(row) and TAG in (row["tags"] or "").split(",")


def is_temp(row):
    """임시 조수 이슈(조수 이슈의 자식, `tempsec`)인가 — `is_secretary` 와 같은 꼴로 태그 낱말을 비교한다."""
    return bool(row) and TEMP_TAG in (row["tags"] or "").split(",")


def is_any(row):
    """조수나 임시 조수 이슈인가."""
    return is_secretary(row) or is_temp(row)


def _cells(line):
    """표 줄 → 칸 글(`\\|` 는 칸 안의 `|` 로 푼다). 앞뒤가 이스케이프 안 된 `|` 가 아니면 None."""
    parts = _PIPE_RE.split(line.strip())
    if len(parts) < 3 or parts[0] or parts[-1]:
        return None
    return [p.strip().replace("\\|", "|") for p in parts[1:-1]]


def _lines(text):
    """받은 글의 줄들 — 맨 앞 BOM 하나는 뗀다(남으면 첫 줄이 머리로도 표로도 안 읽힌다)."""
    return (text or "").removeprefix("\ufeff").splitlines()


def _head_index(lines):
    """맨 앞 머리 줄의 인덱스 — 첫 비지 않은 줄이 머리일 때만이고, 아니면 None."""
    first = next((i for i, ln in enumerate(lines) if ln.strip()), None)
    return first if first is not None and lines[first].strip() == HEAD else None


def table_text(text):
    """원장 글에서 맨 앞 머리 줄을 뗀 표 글(앞뒤 빈 줄 없음) — 구획에 실을 몫이고 글자 상한도 여기서 잰다."""
    lines = _lines(text)
    head = _head_index(lines)
    return "\n".join(lines if head is None else lines[head + 1:]).strip()


def _row_errors(r):
    """한 행의 거절 사유들 — 칸 차례."""
    if not _AT_RE.fullmatch(r.at):
        yield f"받은 때는 「MM-DD HH:MM」 이다: {r.at!r}"
    if r.ask in ("", NONE):
        yield "요청이 비었다"
    if r.state not in STATES:
        yield f"상태는 {'·'.join(STATES)} 중 하나다: {r.state!r}"
    elif r.state in _TIES:
        pattern, why = _TIES[r.state]
        if not pattern.search(r.ties):
            yield f"{why}: {r.ties!r}"
    if r.state != DONE and r.next in ("", NONE):
        yield "다음이 비었다 — 끝나지 않은 행은 다음 세대가 할 일을 적는다"


def validate(text):
    """원장 글 → (행, 오류). 오류는 (줄 번호, 사유)이고 줄 번호는 받은 글의 것이다(1부터, 머리 줄과 빈 줄도 센다).
    표 전체에 걸린 것은 0 이고 맨 끝에 선다. 행이 없는 표는 맞는 표다(맡은 일 0개).

    표 앞뒤 빈 줄과 맨 앞 머리 말고 표 밖 줄은 거절한다 — 말없이 건너뛰면 맡은 일이 사라진 채 통과한다. 표 안의 빈 줄도
    거절한다 — 그 아래 행이 표에서 떨어져 글자로 보인다."""
    lines = _lines(text)
    head_i = _head_index(lines)
    table, errs, whole = [], [], []
    for i, ln in enumerate(lines):
        s = ln.strip()
        if not s or i == head_i:
            continue
        if not s.startswith("|"):
            shown = s if len(s) <= 40 else s[:40] + "…"
            errs.append((i + 1, f"표 밖 줄이다 — 표 줄은 반각 「|」 로 시작해야 한다(표 앞뒤 빈 줄과 맨 앞 「{HEAD}」 "
                                f"머리만 예외): {shown!r}"))
            continue
        table.append((i + 1, s))
        if "<!--" in s:
            errs.append((i + 1, "표 줄에 HTML 주석 표지(<!--)가 있다 — 다른 구획의 마커를 깨므로 못 싣는다"))
    if len(table) < 2:
        return [], errs + [(0, "표가 없다 — 머리 줄과 구분 줄이 있어야 한다")]
    errs += [(n, "표 안에 빈 줄이 있다 — 지워라") for n in range(table[0][0], table[-1][0]) if not lines[n - 1].strip()]
    (hn, head_ln), (sn, sep) = table[:2]
    if tuple(_cells(head_ln) or ()) != COLUMNS:
        errs.append((hn, "머리 줄은 「| " + " | ".join(COLUMNS) + " |」 여야 한다"))
    sc = _cells(sep) or []
    if len(sc) != len(COLUMNS) or not all(_SEP_CELL_RE.fullmatch(c) for c in sc):
        errs.append((sn, f"구분 줄은 칸 {len(COLUMNS)}개의 「|---|」 여야 한다"))
    rows = []
    for n, ln in table[2:]:
        c = _cells(ln)
        if c is None or len(c) != len(COLUMNS):
            errs.append((n, f"칸이 {len(COLUMNS)}개가 아니다 — 칸 안의 「|」 는 「\\|」 로 적는다"))
            continue
        rows.append(Row(*c))
        errs += [(n, why) for why in _row_errors(rows[-1])]
    if len(rows) > MAX_ROWS:
        whole.append((0, f"행이 {len(rows)}개다 — {MAX_ROWS}개까지(「{DONE}」 행을 지워라)"))
    size = len(table_text(text))
    if size > MAX_CHARS:
        whole.append((0, f"원장이 {size:,}자다 — {MAX_CHARS:,}자까지(원장은 발사문에 실린다)"))
    return rows, sorted(errs, key=lambda e: e[0]) + whole


def markers_ok(body):
    """두 마커가 짝인가 — 둘 다 없거나, 하나씩 있고 시작이 앞이다. 깨진 본문에 쓰면 구획이 둘이 된다."""
    begins, ends = (list(p.finditer(body or "")) for p in (_BEGIN_RE, _END_RE))
    if not begins and not ends:
        return True
    return len(begins) == len(ends) == 1 and begins[0].start() < ends[0].start()


def section(body):
    """본문의 원장 구획 안 표 글(머리 제외) — 구획이 없거나 짝이 깨졌으면 ''."""
    begin = _BEGIN_RE.search(body or "")
    if begin is None or not markers_ok(body):
        return ""
    return table_text(body[begin.end():_END_RE.search(body).start()])


def anchored(html):
    """그린 본문 HTML 의 원장 머리글에 닻(`ANCHOR`)을 단다 — 대화 면 인계 이음매의 「조수 원장 보기」가 여기로 온다. 본문 절의
    id(`issuesec`)가 이미 있으면 그 값은 `data-sec` 로 남긴다."""
    title = HEAD.removeprefix("## ")
    return re.sub(rf'<(h[1-6])(?: id="([^"]*)"([^>]*))?>{re.escape(title)}</\1>',
                  lambda m: f'<{m[1]} id="{ANCHOR}"' + (f' data-sec="{m[2]}"{m[3]}' if m[2] else "") + f'>{title}</{m[1]}>', html, count=1)


def open_count(rows):
    """열린 일 수 — 「끝」 아닌 행."""
    return sum(r.state != DONE for r in rows)


def without_done(text):
    """원장 글에서 「끝」 행을 뺀 표 글 — 하루를 접을 때 쓴다(형식이 맞는 글이어야 한다)."""
    return "\n".join(ln for ln in table_text(text).splitlines() if (_cells(ln) or [""] * 3)[2] != DONE)


def day_line(rows, now=None):
    """하루를 접은 기록 한 줄 — `[조수 하루] MM-DD 끝 n · 넘김 m · 열린 일 k`. 정오 전이면 어제를 접은 것이다(새벽 교체)."""
    day = (now or datetime.datetime.now()) - datetime.timedelta(hours=12)
    n = {s: sum(r.state == s for r in rows) for s in (DONE, "넘김")}
    return f"{DAY_HEAD} {day:%m-%d} 끝 {n[DONE]} · 넘김 {n['넘김']} · 열린 일 {open_count(rows)}"
