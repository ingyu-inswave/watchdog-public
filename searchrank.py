"""통합검색 순위 열쇠(이슈 #1409 T5, 계획 결정 6·이력 16·17, UX 결정 12·48).

행 칸만으로 정하는 사전식 열쇠다 — 화면(`web/search.js` 의 `rankKey`)이 같은 열쇠를 따로 갖고, 두 구현은 고정 표
`tests/fixtures/search_rank_cases.json` 하나로 맞춘다(한쪽을 고치면 다른 쪽과 그 표를 같이 고친다).

열쇠: (바로 가기 아님, 고른 항목 아님, 이름 정확 일치 아님, 정확 일치면 질의 꼴 종류 순, grade, gap, -mru,
질의 꼴 종류 순, 시험·증적 경로, -when, 이름 길이, key).
종류 순 칸의 문서 묶음 자리(설계 10.2절 3항, 결정 14): `kind_order` 가 질의 꼴 순서의 `rec` 앞에 안내서·매뉴얼·운영 문서,
뒤에 정본·감사 기록(과 그 밖 문서)을 끼운다 — 다른 열쇠(등급·최근 연 것 …)가 같을 때만 가른다.

고른 항목은 행 `picked` 가 아니라 창이 열릴 때 받은 고름 사본의 `searchrecent.promoted` 키다(결정 이력 9) — 문턱
`searchrecent.PICKED_MIN` 은 그 모듈 한 곳에 있다. 검색 경로 모듈이다(읽기만, 짓지 않는다 — 설계 9.2).
"""
import datetime
import math
import re

import searchrecent

PICKED_MIN = searchrecent.PICKED_MIN          # 다시 정하지 않는다 — 시험·화면이 같은 값을 본다

NAME_KINDS = frozenset({"name", "type", "symbol", "screen", "method", "func", "table", "config"})
REC_KINDS = frozenset({"issue", "decision", "report", "meeting", "memo", "project", "nightly"})
SHAPES = {
    "jump": ("rec", "act", "name", "file"),
    "file": ("file", "name", "rec", "act"),
    "name": ("name", "file", "rec", "act"),
    "hangul": ("act", "rec", "name", "file"),
    "plain": ("name", "file", "rec", "act"),
}
DOC_GROUPS = ("guide", "manual", "ops", "canon", "record")
DOC_PREFIX = "doc:"
_DOC_BEFORE = ("doc:guide", "doc:manual", "doc:ops")
_DOC_AFTER = ("doc:canon", "doc:record", "doc:other")
_SEP = re.compile(r"[-_./ :#\s]+")
_LINE_TAIL = re.compile(r"(?::|#L)\d+$")
_JUMP = re.compile(r"^(#\d+|[mrq]\d+|\d+(\.\d+)?|리포트\s*\d+)$", re.I)
_EXT = re.compile(r"\.[A-Za-z0-9]{1,8}$")
_CAMEL = re.compile(r"[a-z][A-Z]")
_CAPS = re.compile(r"^[A-Z]{2,}")
_HANGUL = re.compile("[가-힣ㄱ-ㆎ]")
_TEST_PATH = re.compile(r"(^|[/:])(src/test|tests?|__tests__|e2e|evidence)/|\.(spec|test)\.[A-Za-z]+$", re.I)


def class_of(kind):
    """행 종류 → 묶음(jump·file·name·rec·act·talk·body·doc·other)."""
    kind = str(kind or "")
    if kind == "jump":
        return "jump"
    if kind == "file":
        return "file"
    if kind == "act":
        return "act"
    if kind in ("talk", "session"):
        return "talk"
    if kind == "code":
        return "body"
    if kind.startswith(DOC_PREFIX):
        return "doc"
    if kind in NAME_KINDS:
        return "name"
    if kind in REC_KINDS or kind.startswith("plugin:"):
        return "rec"
    return "other"


def kind_order(order):
    """질의 꼴 종류 순 `order` 에 문서 묶음 자리를 끼운 순서 — `rec` 바로 앞에 `doc:guide`·`doc:manual`·`doc:ops`,
    바로 뒤에 `doc:canon`·`doc:record`·`doc:other`(`rec` 가 없으면 끝에 여섯)."""
    order = tuple(order)
    if "rec" not in order:
        return order + _DOC_BEFORE + _DOC_AFTER
    i = order.index("rec")
    return order[:i] + _DOC_BEFORE + ("rec",) + _DOC_AFTER + order[i + 1:]


def _kind_rank(row, order):
    ko = kind_order(order)
    kind = str(row.get("kind") or "")
    if kind.startswith(DOC_PREFIX):
        return ko.index(kind if kind in ko else "doc:other")
    c = class_of(kind)
    return ko.index(c) if c in ko else len(ko)


def squash(s):
    """정확 일치 비교 꼴 — `searchrecent.norm_q` 뒤 구분자·공백을 뺀다."""
    return _SEP.sub("", searchrecent.norm_q(str(s if s is not None else "")))


def qshape(q):
    """질의 꼴(결정 48) → `{"shape", "order", "exact"}`. 줄 꼬리(`:N`·`#LN`)를 떼고, `/` 가 있으면 마지막 마디가
    정확 일치 비교 대상이다."""
    raw = _LINE_TAIL.sub("", str(q if q is not None else "").strip())
    tail = raw[raw.rfind("/") + 1:] if "/" in raw else raw
    if _JUMP.match(raw):
        shape = "jump"
    elif not re.search(r"\s", tail) and _EXT.search(tail):
        shape = "file"
    elif _CAMEL.search(raw) or _CAPS.match(raw):
        shape = "name"
    elif _HANGUL.search(raw):
        shape = "hangul"
    else:
        shape = "plain"
    return {"shape": shape, "order": SHAPES[shape], "exact": squash(tail)}


def promoted(picks, q):
    """고름 사본에서 등급을 건너뛰는 키(많아야 하나) — `searchrecent.promoted` 그대로."""
    return searchrecent.promoted(picks or [], q)


def _num(v, d):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or (isinstance(v, float) and math.isnan(v)):
        return d
    return v


def _when(w):
    if isinstance(w, (int, float)) and not isinstance(w, bool):
        return w
    try:
        return datetime.datetime.fromisoformat(str(w or "").replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0


def is_exact(row, qs):
    return bool(qs["exact"]) and squash(row.get("title")) == qs["exact"]


def key(row, qs, promoted_key=None):
    """결정 12 ①~⑩ 의 사전식 열쇠(작을수록 위). `qs` 는 `qshape(q)`, `promoted_key` 는 `promoted(사본, q)`.
    `gap` 바로 뒤 칸은 자리 행(`places` 가 있는 브랜치·워크트리 행)이면 1 — 같은 등급이면 develop 행이 앞(1722 B9)."""
    exact = is_exact(row, qs)
    kr = _kind_rank(row, qs["order"])
    return (0 if row.get("kind") == "jump" else 1,
            0 if promoted_key is not None and row.get("key") == promoted_key else 1,
            0 if exact else 1,
            kr if exact else 0,
            _num(row.get("grade"), 9),
            _num(row.get("gap"), 0),
            1 if row.get("places") else 0,
            -_num(row.get("mru"), 0),
            kr,
            1 if _TEST_PATH.search(str(row.get("loc") or "")) else 0,
            -_when(row.get("when")),
            len(str(row.get("title") or "")),
            str(row.get("key") or ""))


def shape_query(q, note=None):
    """질의 꼴을 잴 말 — 이름 기여자의 자판 변환이 원 결과를 대신했으면(`note.primary`) 바꾼 말이다(B13: `ㅇㄷㅍ` 의
    상위 5 가 `dev` 의 상위 5 와 같으려면 정확 일치·종류 순도 `dev` 로 잰다). 화면 `addChunk` 가 같은 규칙이다."""
    if isinstance(note, dict) and note.get("kind") == "layout" and note.get("primary") and note.get("to"):
        return note["to"]
    return q


def rank(rows, q, picks=(), note=None):
    """행 목록을 한 순위 배열로(B1 의 서버 몫 — 실측 하네스·수용 시험이 화면과 같은 순서를 본다). 고른 항목은
    친 말 그대로, 질의 꼴은 `shape_query` 로 잰다."""
    qs = qshape(shape_query(q, note))
    pk = promoted(picks, q)
    return sorted(rows, key=lambda r: key(r, qs, pk))
