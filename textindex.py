"""본문 색인 질의(이슈 #1382, 설계 `specs/2026-10-30-console-search-everywhere-v2-design.md` 4.3·4.4) —
색인 파일 `config.SEARCH_DIR/search.db` 를 **읽기만** 한다.

색인을 짓고 맞추는 것은 색인기 모듈(`indexer` — 이 파일은 그 이름을 import 하지 않는다)의 몫이다. 검색
경로는 무거운 일을 하지 않는다(설계 9.2) — 이 모듈은 파일이 없으면 만들지 않고 `missing` 을, 원천의 첫
동기화가 끝나지 않았으면 `asof` 없음을 낸다. 연결은 `mode=ro` + `query_only` 다.

**매칭(설계 4.3, 계획 결정 8).** 질의는 공백으로 덩어리를 가르고(`parse_chunks`), 덩어리마다 따옴표로
감싼 FTS5 구에 접두 `*` 를 붙여 `AND` 로 잇는다 — 사용자가 친 `"`·`AND`·`OR`·`NEAR`·`*`·`(`·`-` 는
문법이 아니라 글자다(9.3 그물). 낱말 경로(`fts_word`, `unicode61` + `_` 토큰 글자, 접두 색인 2~6자)가
뼈대다. 한 글자 덩어리는 FTS 에 걸지 않고 다른 덩어리가 찾은 후보에서 글자 그대로 본다(`_grade_short`),
덩어리 안 마지막 낱말이 한 글자면 접두를 걸지 않는다(`_phrase`) — 접두 색인 밖의 한 글자 접두는 어휘를
통째로 병합한다. `%`·`_` 밖 글자가 3자 이상 이어진 덩어리가 있으면 trigram 경로(`fts_tri`, 세 칸을 이은 한
열)가 낱말 속 부분문자열을 더한다(`_trigram`). trigram 은 `LIKE` 로 치지 않는다 — `LIKE` 는 trigram 이 다 든
후보 전부의 글을 다시 읽어 말뭉치에 비례했다. 덩어리의 trigram 모두를 `MATCH` 로 받은 후보를 SQLite 안에서
글자 그대로(`doc` 칸에 `LIKE … ESCAPE`) 묶음씩 확인하고 보일 행을 채우면 멈춘다. 사용자가 친 `%`·`_` 는 어느 경로에서든
글자다(9.3 그물).

**등급과 상한(결정 8).** 0 = 제목에서 여러 덩어리가 구로 맞음(제목 맞음 안에서 파이썬이 본다), 1 = 제목에
모든 덩어리, 2 = 요약·본문에 모든 덩어리, 3 = 그 밖의 낱말 맞음, 4 = trigram 으로만 맞음. 같은 등급 안은
bm25(8, 2, 0.3)(전체 질의 후보에만 — 밖이면 그 등급의 끝), `at` 최신, 키 순이다. 맞은 것 전부를 모으거나 정렬하는 길은 두지 않는다 — 제목 열은
`rowid DESC LIMIT TITLE_K`, 전체·본문은 `rowid DESC LIMIT BODY_K`(rowid = 마지막으로 바뀐 순서)로 후보를 받아 여기서
매기고(bm25 는 받은 행에만 셈한다), 한 무리(관제소 종류 또는 대화)만 물으면 rowid 범위로 다른 무리를
건너뛴다. 등급 4 는 늘 낱말 경로 행 밑이라 낱말 경로가 보일 행을 채웠으면 trigram 을 돌지 않는다. 전체 질의가 상한에 닿았거나, trigram 을 건너뛰었거나
그 후보가 남았거나, 마감·취소로 끊기면 `cut` 이다(계획 결정 이력 30).
"""
import json
import os
import re
import sqlite3
import threading
import time
import typing
import unicodedata
import urllib.parse

import codecache
import config
import plugin_registry
import searchq

DB_NAME = "search.db"
TITLE_K = 200
BODY_K = 150
TRI_SCAN = 400                   # trigram 후보(trigram 이 다 든 문서)를 받는 상한 — 최근 바뀐 순
TRI_CHECK = 100                  # 그 가운데 글을 읽어 확인하는 상한(비용은 후보 글의 바이트 — 큰 리포트 100장 9MB)
TRI_GRAMS_ALL = 12               # trigram 이 이보다 많은 긴 덩어리는 두 칸 걸러 덮는 것만 MATCH 에 건다
TRI_BATCH = 25                   # 확인 한 번의 후보 수 — 보일 행을 채우면 멈춘다. 묶음 사이에서는 늘 마감을 보고,
                                 # 묶음 안은 큰 글 한 행이 끊기지 않는 한 덩어리라 작을수록 넘는 폭이 준다(이슈 #20443)
SHORT_K = 200                    # 한 글자 덩어리를 원문에서 확인하는 후보 상한(지금 순위 앞쪽부터)
MAX_CHUNKS = 12
PROGRESS_STEPS = 1000            # progress handler 가 마감·취소를 보는 VM 단계 간격
ROW_STEPS = 50                   # 글을 읽는 단계(trigram 확인·한 글자 확인·`%` 확인·발췌)의 간격 — 행 하나가 큰 글이라
                                 # 한 질의가 1000 단계 안에 끝나 끊기지 않았다(실측 발췌 86ms, 이슈 #20443)
TAIL_MS = 25                     # 찾기는 마감보다 이만큼 앞에서 멈춘다 — 그 뒤 한 글자 확인·순위·발췌가 마감 안에
                                 # 행을 낸다. 찾기가 마감까지 돌면 뒤 단계가 마감을 넘겨 부르는 쪽이 행을 통째 잃었다(이슈 #20443)
WEIGHTS = (8.0, 2.0, 0.3)        # bm25 열 가중 — 제목, 요약·본문, diff(결정 7)
TRI_MIN = 3                      # trigram 하한 — `%`·`_` 밖 글자가 이만큼 이어진 덩어리라야 trigram 경로를 돈다(결정 이력 2)
WORD_MIN = 2                     # 한 글자뿐인 질의는 본문을 돌지 않는다(설계 4.5)

# 문서 종류. 색인기가 이 이름으로 쓰고 질의 쪽이 `kinds` 로 고른다.
KIND_ISSUE = "issue"
KIND_LOG = "log"
KIND_PROJECT = "project"
KIND_REPORT = "report"
KIND_TALK = "talk"
PLUGIN_KIND_PREFIX = "plugin:"   # 플러그인 파일 갈래(회의록·메모) — `plugin:<갈래>`
CONSOLE_KINDS = (KIND_ISSUE, KIND_LOG, KIND_PROJECT, KIND_REPORT)
TITLELESS_KINDS = (KIND_TALK,)   # 제목 칸이 늘 빈 종류(색인기 결정 이력 11) — 제목 열 질의를 돌지 않는다
# 문서 종류(이슈 #2203, 설계 `specs/2026-11-10-console-docs-1611-design.md` 6·10절) — `doc:<묶음>`. 관제소 문서는
# `docs/index.toml` 의 묶음 키(guide·ops·canon·record …), 매뉴얼은 `doc:manual` 이다(문서 제공자가 넘긴다).
DOC_KIND_PREFIX = "doc:"
KIND_MANUAL = DOC_KIND_PREFIX + "manual"
# rowid 무리 — 대화 문서는 `TALK_ID_BASE` 부터, 문서 종류(`doc:*`)는 `DOC_ID_BASE` 부터, 그 밖(관제소 종류)은 1부터
# 센다(색인기 `upsert_doc`). 한 무리만 묻는 질의는 FTS 에 rowid 범위를 걸어 다른 무리의 맞음을 건너뛴다 — 종류는
# `doc` 를 이어야 알아 FTS 가 거르지 못한다
DOC_ID_BASE = 1 << 39
TALK_ID_BASE = 1 << 40
_SOURCE_OF = {KIND_ISSUE: "tracker", KIND_LOG: "tracker", KIND_PROJECT: "tracker",
              KIND_REPORT: "reports", KIND_TALK: "talk"}

_WORD = re.compile(r"\w")
_WILD = re.compile(r"[%_]")
_clock = time.monotonic          # 시험이 바꾼다(마감 그물)


class Hit(typing.NamedTuple):
    kind: str
    key: str
    title: str                   # 보이는 이름(`doc.label`, 없으면 색인한 제목 칸)
    href: str
    snip: str                    # 매치 중심 스니펫(본문, 없으면 diff) — 보이는 행에만
    when: str                    # `doc.at`
    grade: int                   # 0~4(머리말)
    rank: float                  # 같은 등급 안의 bm25(작을수록 위, trigram 만이면 0)
    copies: int                  # 같은 글이 나온 서로 다른 세션 수(대화), 그 밖은 1
    meta: dict


class Result(typing.NamedTuple):
    hits: list
    asof: dict                   # {종류: 원천의 마지막 성공 시각 또는 None(짓는 중)}
    cut: bool                    # 더 있을 수 있다(상한·마감·취소)
    missing: bool                # 색인 파일이 없다
    error: typing.Optional[str]  # 읽다 실패한 글


def id_range(kind):
    """종류 → 그 무리의 rowid 범위 `[lo, hi)` — 대화, 문서, 그 밖."""
    if kind == KIND_TALK:
        return (TALK_ID_BASE, 1 << 62)
    if is_doc(kind):
        return (DOC_ID_BASE, TALK_ID_BASE)
    return (1, DOC_ID_BASE)


def _rowid_range(kinds):
    """묻는 종류들이 한 무리면 그 rowid 범위, 두 무리에 걸치면 None."""
    got = {id_range(k) for k in kinds}
    return got.pop() if len(got) == 1 else None


def plugin_kind(branch):
    return PLUGIN_KIND_PREFIX + branch


def doc_kind(group):
    """문서 묶음 키 → 문서 종류(`doc:<묶음>`)."""
    return DOC_KIND_PREFIX + group


def is_doc(kind):
    return isinstance(kind, str) and kind.startswith(DOC_KIND_PREFIX)


def source_of(kind):
    """문서 종류 → 그 종류를 채우는 색인기 원천 이름(`source_state.name`). 접두 종류(플러그인 갈래, 문서)는
    표가 아니라 여기서 가른다 — 매뉴얼은 원천 `manual`, 그 밖 문서 묶음은 원천 `docs`."""
    if kind.startswith(PLUGIN_KIND_PREFIX):
        return "plugins"
    if kind == KIND_MANUAL:
        return "manual"
    if is_doc(kind):
        return "docs"
    return _SOURCE_OF.get(kind)


def console_kinds():
    """관제소 갈래 종류 — 이슈·로그·프로젝트·리포트와 켠 플러그인의 파일 갈래."""
    return CONSOLE_KINDS + tuple(plugin_kind(b) for b in plugin_registry.SEARCH_SOURCES)


def db_path():
    """부를 때 읽는다 — 시험이 `config.SEARCH_DIR` 를 임시 자리로 돌린다."""
    return os.path.join(config.SEARCH_DIR, DB_NAME)


# 색인기가 develop 의 `git archive` 에서 지은 심볼 색인 자리(T4, 결정 10·결정 이력 31) — `<자리>/<develop sha>.symbols`.
# 이름 탭의 스냅샷 고르기(`search._snapshot_candidates`)가 code-cache 스냅샷과 한 후보 줄로 읽는다.
SYMBOLS_DIR = "symbols"
SYMBOLS_SUFFIX = ".symbols"


def symbols_dir():
    return os.path.join(config.SEARCH_DIR, SYMBOLS_DIR)


# ── 연결 ───────────────────────────────────────────────────────────────────────

_LOCAL = threading.local()


def _conn():
    """이 스레드의 읽기 전용 연결. 파일이 없으면 None(만들지 않는다). 파일이 갈렸으면(색인기가 판을
    다시 지었다 — inode 가 바뀐다) 다시 연다."""
    path = db_path()
    try:
        st = os.stat(path)
    except OSError:
        _drop()
        return None
    ident = (path, st.st_dev, st.st_ino)
    cur = getattr(_LOCAL, "c", None)
    if cur is not None and cur[0] == ident:
        return cur[1]
    _drop()
    conn = sqlite3.connect(f"file:{urllib.parse.quote(path)}?mode=ro", uri=True)
    conn.execute("PRAGMA query_only=1")
    _LOCAL.c = (ident, conn)
    return conn


def _drop():
    cur = getattr(_LOCAL, "c", None)
    _LOCAL.c = None
    if cur is not None:
        try:
            cur[1].close()
        except sqlite3.Error:
            pass


# ── 질의 덩어리 ───────────────────────────────────────────────────────────────

_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def parse_chunks(q, fold=True):
    """질의 → 덩어리 목록: NFKC(호환 자모 제외)·소문자 → 제어 글자(NUL 등 — FTS5 구를 `unterminated string`
    으로 깨뜨린다)를 공백으로 → 공백으로 가름 → 감싼 따옴표 걷기 → 구분자로만 된 것과 `\\w` 가 없는 것 버림 →
    중복 제거 → 12개 상한. `fold` 를 끄면 소문자로 접지 않는다(대소문자를 가리는 원문 훑기)."""
    out = []
    text = _CONTROL.sub(" ", searchq.nfkc_keep_jamo(q or ""))
    for c in (text.lower() if fold else text).split():
        c = c.strip('"')
        if not c or searchq._ONLY_SEP.match(c) or not _WORD.search(c) or c in out:
            continue
        out.append(c)
    return out[:MAX_CHUNKS]


def _phrase(c, star=True):
    """덩어리 → FTS5 구. 마지막 낱말이 한 글자면 접두(`*`)를 걸지 않는다 — 접두 색인(2~6자) 밖의 한 글자
    접두는 그 글자로 시작하는 어휘를 통째로 병합한다(`current s` 의 `s`)."""
    if star:
        toks = _TOK.findall(c)
        star = bool(toks) and len(toks[-1]) >= WORD_MIN
    return '"' + c.replace('"', '""') + '"' + ("*" if star else "")


def _longest_run(c):
    """`%`·`_` 밖 글자가 가장 길게 이어진 길이 — trigram 이 쓸 글자 셋을 얻는지."""
    return max((len(p) for p in _WILD.split(c)), default=0)


def _eff_len(c):
    return len(_WILD.sub("", c))


# ── 검색 ───────────────────────────────────────────────────────────────────────

class _Stop(Exception):
    pass


def _asof(conn, kinds):
    try:
        got = dict(conn.execute("SELECT name, asof FROM source_state"))
    except sqlite3.Error:
        got = {}
    return {k: got.get(source_of(k)) for k in kinds}


def search(q, *, kinds, limit=50, per_kind=None, injected=False, exact=False,
           deadline=None, cancel=None, grades=None, body_k=None):
    """본문 색인에서 `q` 를 찾는다 → `Result`. `kinds` 는 모드가 허용한 문서 종류다(부르는 쪽이 고른다).
    `deadline` 은 `time.monotonic()` 기준 절대 시각, `cancel` 은 `threading.Event` 꼴(`is_set()`).
    `exact` 면 질의 전체를 접두 없는 구 하나로 친다. 기본은 주입 표식이 선 대화 문서를 뺀다.
    `grades` 는 (하한, 상한) 등급 — 순위를 매기기 전에 그 밖의 맞음을 뺀다. 상위 `limit` 을 자른 뒤 거르면
    제목 맞음이 많은 말에서 본문 맞음이 0행이 된다(이슈 #1449 리뷰).
    `body_k` 는 최근 것부터 받는 본문 후보 수다(기본 `BODY_K`). 여러 행을 하나로 접는 쪽(이슈 탭)은 크게 준다 — 최근 기록이
    몇 이슈에 몰리면 나머지 이슈가 후보에 못 든다."""
    kinds = tuple(dict.fromkeys(kinds or ()))
    conn = _conn()
    if conn is None:
        return Result([], {k: None for k in kinds}, False, True, None)
    try:
        asof = _asof(conn, kinds)
        chunks = parse_chunks(q)
        if exact and chunks:
            chunks = [" ".join(chunks)]
        if not kinds or not chunks or max(_eff_len(c) for c in chunks) < WORD_MIN:
            return Result([], asof, False, False, None)
        return _search(conn, chunks, kinds, asof, limit=limit, per_kind=per_kind,
                       injected=injected, exact=exact, deadline=deadline, cancel=cancel, grades=grades,
                       phrase=searchq.phrase(q), body_k=BODY_K if body_k is None else body_k)
    except sqlite3.Error as e:
        return Result([], {k: None for k in kinds}, False, False, f"{type(e).__name__}: {e}")
    finally:
        conn.set_progress_handler(None, 0)


def _search(conn, chunks, kinds, asof, *, limit, per_kind, injected, exact, deadline, cancel, grades=None,
            phrase=None, body_k):
    def halt(tail):
        return bool((cancel is not None and cancel.is_set())
                    or (deadline is not None and _clock() > deadline - tail))

    def stop():                                 # 찾기 — 마감보다 `TAIL_MS` 앞
        return halt(TAIL_MS / 1000)

    def late():                                 # 뒤 단계(한 글자 확인·발췌) — 마감
        return halt(0)

    def each(sql, args, fn, until=stop):
        """질의 행을 하나씩 `fn` 에 — 끊겨도 받은 데까지는 반영돼 있다. 받은 행 수를 낸다. progress handler 는
        부르는 쪽이 같은 `until` 로 건다."""
        if until():
            raise _Stop()
        n = 0
        try:
            for r in conn.execute(sql, args):
                fn(r)
                n += 1
        except sqlite3.OperationalError as e:
            if "interrupt" not in str(e):
                raise
            raise _Stop() from None
        return n

    conn.set_progress_handler(lambda: 1 if stop() else 0, PROGRESS_STEPS)
    where = (f"d.kind IN ({','.join('?' * len(kinds))})"
             + ("" if injected else " AND d.injected = 0"))
    w = ", ".join(str(x) for x in WEIGHTS)
    # 한 글자 덩어리는 FTS 에 걸지 않는다 — `"s"*` 는 접두 색인(2~6자) 밖이라 어휘를 통째로 돈다. 다른
    # 덩어리가 찾은 후보 안에서 글자 그대로 있는지만 본다(`_short_fields`). 질의가 한 글자뿐이면 앞에서 빈 결과다
    words = [c for c in chunks if _eff_len(c) >= WORD_MIN]
    short = [c for c in chunks if _eff_len(c) < WORD_MIN]
    expr = (_phrase(words[0], star=False) if exact
            else " AND ".join(_phrase(c) for c in words))
    rng = _rowid_range(kinds)
    if rng is not None:                         # 한 무리만 — FTS 가 다른 무리의 맞음을 건너뛴다
        where += f" AND fts_word.rowid >= {int(rng[0])} AND fts_word.rowid < {int(rng[1])}"
    # bm25 는 전체 질의에만 건다 — bm25 의 idf 는 구마다 맞은 문서 수를 세느라 doclist 를 끝까지 돈다(말뭉치에
    # 비례). 제목·본문 열 질의는 등급만 정하니 id 만 받는다
    # `CROSS JOIN` 은 색인부터 훑으라고 차례를 못 박는 것이다. SQLite 3.55 의 계획기는 무리 하나만 물으면 종류(`idx_doc_kind`)부터
    # 훑고 행마다 색인을 다시 뒤져 끝나지 않았다(이슈 #20670)
    frm = f" FROM fts_word CROSS JOIN doc d ON d.id = fts_word.rowid WHERE fts_word MATCH ? AND {where}"
    sel = f"SELECT d.id, bm25(fts_word, {w})" + frm
    only = "SELECT d.id" + frm
    recent = f" ORDER BY fts_word.rowid DESC LIMIT {int(body_k)}"
    grade, score = {}, {}                       # id → 등급 / 전체 질의의 bm25
    in_title, in_body = set(), set()            # 그 열에 FTS 덩어리가 모두 있는 id
    cut = stopped = False

    def title_hit(r):
        grade[r[0]] = 1
        in_title.add(r[0])

    def any_hit(r):
        grade.setdefault(r[0], 3)
        score[r[0]] = r[1]

    def body_hit(r):
        in_body.add(r[0])
        if grade.get(r[0], 9) > 2:
            grade[r[0]] = 2

    titled = any(k not in TITLELESS_KINDS for k in kinds)
    try:
        if len(words) == 1:
            # FTS 구가 하나면 열마다 맞았는지를 bm25 열 가중으로 한 문장에서 안다 — 가중 0 인 열의 맞음은 점수에 안
            # 들어가 0 이 된다. idf(맞은 문서 수 세기)도 한 번이다. 전체 질의가 맞음을 다 받았으면(상한 밑) 제목·본문
            # 열 질의는 돌지 않는다
            def one_hit(r):
                any_hit(r)
                if r[2]:
                    title_hit(r)
                if r[3]:
                    body_hit(r)
            n = each(f"SELECT d.id, bm25(fts_word, {w}), bm25(fts_word, 1, 0, 0), bm25(fts_word, 0, 1, 0)" + frm
                     + recent, (expr, *kinds), one_hit)
            cut = n >= body_k
            if cut:
                if titled:
                    each(only + f" ORDER BY fts_word.rowid DESC LIMIT {TITLE_K}",
                         ("{title} : (" + expr + ")", *kinds), title_hit)
                each(only + recent, ("{body} : (" + expr + ")", *kinds), body_hit)
        else:
            # 제목 열 — 최근 바뀐 순 상위 TITLE_K(등급 1). bm25 순으로 자르면 제목에 맞은 행 전부의 bm25 를 셈해
            # 정렬한다(맞은 수에 비례). 제목이 없는 종류(대화)만 물으면 돌지 않는다
            if titled:
                each(only + f" ORDER BY fts_word.rowid DESC LIMIT {TITLE_K}", ("{title} : (" + expr + ")", *kinds),
                     title_hit)
            # 전체 — 최근 바뀐 순 상위 `body_k`(등급 3). 여기가 상한에 닿아야 「더 있다」 다 — 제목·본문 열
            # 질의의 상한은 등급만 낮출 뿐 문서를 잃지 않는다(전체가 그 문서를 이미 받는다)
            cut = each(sel + recent, (expr, *kinds), any_hit) >= body_k
            # 요약·본문 열(등급 2)
            each(only + recent, ("{body} : (" + expr + ")", *kinds), body_hit)
    except _Stop:
        cut = stopped = True
    conn.set_progress_handler(None, 0)
    capped = False
    if short and grade:
        conn.set_progress_handler(lambda: 1 if late() else 0, ROW_STEPS)
        capped = _grade_short(grade, score, short, in_title, in_body, lambda *a: each(*a, until=late))
        conn.set_progress_handler(None, 0)
        cut = cut or capped
    # 제목에서 여러 덩어리가 구로(등급 0) — 제목 맞음(등급 1) 안에서만 본다. FTS 구 질의로 돌리면 제목에
    # 맞는 행이 없을 때(대화) 일찍 못 끝난다
    if len(chunks) > 1 and not exact:
        for i in _title_phrase_ids(conn, [i for i, g in grade.items() if g == 1], chunks):
            grade[i] = 0
    # `%` 는 낱말 경로에서도 글자로 다시 본다 — `"%a%"*` 는 토큰 `a*` 라 넓어진다. 끊긴 회차의 행도 거른다. 확인은
    # SQL 안에서(`LIKE … ESCAPE`) 마감·취소를 보며 한다 — 확인하지 못한 행은 빼고 `cut` 이다
    wild = [c for c in chunks if "%" in c]
    if wild and grade:
        keep = set()
        conn.set_progress_handler(lambda: 1 if late() else 0, ROW_STEPS)   # 확인은 뒤 단계 — 마감까지
        try:
            _literal(lambda *x: each(*x, until=late), list(grade), wild, keep)
        except _Stop:
            cut = stopped = True
        conn.set_progress_handler(None, 0)
        for i in [i for i in grade if i not in keep]:
            del grade[i]
    # trigram — 낱말 속 부분문자열(등급 4). 등급 4 는 늘 낱말 경로 행 밑이라, 낱말 경로가 이미 보일 행을
    # 다 채웠거나 낱말 경로 후보를 다 확인하지 못했으면 돌지 않는다(그 아래에 있을 수 있으니 `cut`)
    tri = [c for c in chunks if _longest_run(c) >= TRI_MIN]
    # 한쪽 몫만 원하면(grades) 「다 찼나」 도 그 몫의 행으로 센다 — 거르기 전 제목 맞음으로 세면 본문 몫의 등급 4 가 막힌다.
    # 등급 4 를 원하지 않으면(기록만) trigram 은 버릴 행만 찾으니 돌지 않는다(이슈 #1449 재리뷰)
    seen = grade if grades is None else {i: g for i, g in grade.items() if grades[0] <= g <= grades[1]}
    if tri and not stopped and (grades is None or grades[0] <= 4 <= grades[1]):
        if capped or _filled(conn, seen, limit, per_kind):
            cut = True
        else:
            conn.set_progress_handler(lambda: 1 if stop() else 0, ROW_STEPS)
            try:
                cut = _trigram(conn, chunks, max(tri, key=len), kinds, injected, grade, each, limit) or cut
            except _Stop:
                cut = True
            conn.set_progress_handler(None, 0)
    for i in grade:                             # 전체 질의 상한 밖의 제목·본문 맞음은 bm25 가 없다 — 그 등급의 끝
        score.setdefault(i, 0.0)
    if grades is not None:
        lo, hi = grades
        grade = {i: g for i, g in grade.items() if lo <= g <= hi}
    hits = _rank(conn, grade, score, limit=limit, per_kind=per_kind)
    # 발췌는 마감까지만 — 넘으면 발췌 없이 행을 낸다(행이 발췌보다 앞선다, 이슈 #20443)
    conn.set_progress_handler(lambda: 1 if late() else 0, ROW_STEPS)
    try:
        hits = _with_snippets(conn, hits, chunks, phrase, lambda *a: each(*a, until=late))
    except _Stop:
        pass
    conn.set_progress_handler(None, 0)
    return Result(hits, asof, cut, False, None)


def _ids(ids):
    return ",".join(str(int(i)) for i in ids)


def _like_all(chunks):
    """SQL 조건 — 덩어리마다 어느 한 칸(제목·본문·diff)에 글자 그대로 있다. `ESCAPE` 로 `%`·`_` 를 글자로
    묶고, 대소문자는 SQLite `LIKE` 대로 ASCII 만 접는다. → (식, 인자)."""
    cond, args = [], []
    for c in chunks:
        pat = "%" + c.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        cond.append("(" + " OR ".join(f"{col} LIKE ? ESCAPE '\\'" for col in ("title", "body", "diff")) + ")")
        args += [pat, pat, pat]
    return " AND ".join(cond), args


def _literal(each, ids, chunks, keep):
    """`ids` 가운데 덩어리 모두를 글자 그대로 가진 문서를 `keep` 에 더한다 — 확인은 SQLite 안에서, 마감·취소를
    보며(`each` — 끊기면 `_Stop`, 그때까지 받은 행은 `keep` 에 있다). 필드 사이에 걸친 맞음은 없다. 예전엔 후보
    전부의 글을 파이썬으로 끌어와 마감 밖에서 봤다(리뷰 지적 4)."""
    if not ids:
        return keep
    cond, args = _like_all(chunks)
    each(f"SELECT id FROM doc WHERE id IN ({_ids(ids)}) AND {cond}", args, lambda r: keep.add(r[0]))
    return keep


def _has_all(col, chunks):
    """SQL 조건 — 열 `col` 에 덩어리 모두가 글자 그대로(소문자·대문자 꼴 둘 다 — 한 글자 덩어리라 둘이면
    대소문자를 다 덮는다) 있다. → (식, 인자)."""
    parts, args = [], []
    for c in chunks:
        vs = sorted({c, c.upper()})
        parts.append("(" + " OR ".join(f"instr({col}, ?) > 0" for _ in vs) + ")")
        args += vs
    return " AND ".join(parts), args


def _short_fields(each, ids, chunks):
    """`ids` 마다 (제목에 있음, 본문에 있음, 어디든 있음) — 한 글자 덩어리 `chunks` 를 글자 그대로. 계산은
    SQLite 안에서 하고, 제목·본문에 있으면 diff 는 읽지 않는다. 마감에 끊기면(`each` 가 `_Stop`) 받은 데까지를 낸다
    → (결과, 끊겼나)."""
    t, ta = _has_all("title", chunks)
    b, ba = _has_all("body", chunks)
    d, da = _has_all("diff", chunks)
    sql = (f"SELECT id, {t}, {b}, CASE WHEN ({t}) OR ({b}) THEN 1 ELSE {d} END"
           f" FROM doc WHERE id IN ({_ids(ids)})")
    got = {}
    try:
        each(sql, (*ta, *ba, *ta, *ba, *da), lambda r: got.__setitem__(r[0], (bool(r[1]), bool(r[2]), bool(r[3]))))
    except _Stop:
        return got, True
    return got, False


def _grade_short(grade, score, short, in_title, in_body, each):
    """한 글자 덩어리로 등급을 다시 매긴다 — 그 열에 FTS 덩어리와 한 글자 덩어리가 모두 있어야 그 열의 등급이다.
    어디에도 없으면 뺀다. 원문을 읽는 일이라 지금 순위로 앞선 `SHORT_K` 개만 보고 나머지는 뺀다. 마감에 끊기면 확인하지
    못한 것도 뺀다 → 뺐으면 참."""
    order = sorted(grade, key=lambda i: (grade[i], score.get(i) or 0.0, -i))
    look, rest = order[:SHORT_K], order[SHORT_K:]
    for i in rest:
        del grade[i]
    got, broke = _short_fields(each, look, short)
    for i in look:
        t, b, a = got.get(i, (False, False, False))
        if i in in_title and t:
            grade[i] = 1
        elif i in in_body and b:
            grade[i] = 2
        elif a:
            grade[i] = 3
        else:
            del grade[i]
    return bool(rest) or broke


_TOK = re.compile(r"\w+")


def _fold(tok):
    """`unicode61 remove_diacritics 2` 의 근사 — 소문자, 결합 부호를 뗀 바탕 글자(한글 음절은 그대로)."""
    tok = tok.lower()
    if tok.isascii():
        return tok
    out = []
    for ch in tok:
        d = unicodedata.normalize("NFD", ch)
        out.append(d[0] if len(d) > 1 and unicodedata.combining(d[1]) else ch)
    return "".join(out)


def _title_phrase_ids(conn, ids, chunks):
    """`ids` 가운데 제목에 덩어리들이 이어진 구로 있는 것(마지막 낱말은 접두) — 옛 FTS 질의
    `{title} : "a b"*` 와 같은 맞음을 파이썬에서 제목(짧다)만 읽어 잰다."""
    want = [_fold(t) for t in _TOK.findall(" ".join(chunks))]
    if len(want) < 2 or not ids:
        return []
    head, last, n = want[:-1], want[-1], len(want)
    out = []
    for i, title in conn.execute(f"SELECT id, title FROM doc WHERE id IN ({_ids(ids)})"):
        toks = [_fold(t) for t in _TOK.findall(title or "")]
        if any(toks[k:k + n - 1] == head and toks[k + n - 1].startswith(last)
               for k in range(len(toks) - n + 1)):
            out.append(i)
    return out


def _filled(conn, grade, limit, per_kind):
    """낱말 경로 행만으로 보일 행(`_rank` 의 `limit`·`per_kind`)이 다 차는가 — 그러면 등급 4 는 안 보인다."""
    if len(grade) < limit:
        return False
    if per_kind is None:
        return True
    per = dict(conn.execute(f"SELECT kind, count(*) FROM doc WHERE id IN ({_ids(grade)}) GROUP BY kind"))
    return sum(min(n, per_kind) for n in per.values()) >= limit


def _grams(probe):
    """후보를 받을 trigram — 짧으면 전부, 길면 두 칸 걸러 덮는 것(+ 마지막). 넘겨 짚은 후보는 글자 그대로 확인이
    거르니 맞음을 잃지 않는다. trigram 마다 doclist 를 읽으므로(질의 비용이 말뭉치에 비례) 수를 줄인다."""
    every = list(dict.fromkeys(probe[i:i + 3] for i in range(len(probe) - 2)))
    if len(every) <= TRI_GRAMS_ALL:
        return every
    return list(dict.fromkeys([probe[i:i + 3] for i in range(0, len(probe) - 2, 2)] + [probe[-3:]]))


_ASCII_SEP = re.compile(r"[\x00-\x7f]")


def _tail_phrase(probe):
    """여러 낱말로 된 탐침(`edgesquare-cap-push.html`)의 「첫 낱말 뒤」 FTS 구 — 탐침이 글에 글자 그대로 있으면 첫
    낱말은 더 긴 낱말의 꼬리일 수 있어도 그 뒤 낱말들은 낱말 색인에 이어진 구로 있다(가운데는 낱말 전체, 마지막은
    접두). trigram 후보의 거짓 양성을 글을 읽기 전에 거르는 필요조건이다 → 구 또는 None. 낱말 사이 글자가 ASCII
    가 아니면(토크나이저와 파이썬의 낱말 경계가 어긋날 수 있다) 쓰지 않는다. 마지막 낱말이 한 글자면 뺀다(한
    글자 접두는 어휘를 통째로 병합한다)."""
    toks = [m for m in _TOK.finditer(probe)]
    if len(toks) < 2:
        return None
    seps = [probe[a.end():b.start()] for a, b in zip(toks, toks[1:])]
    if not all(sp and _ASCII_SEP.fullmatch(ch) for sp in seps for ch in sp):
        return None
    middle = [t.group() for t in toks[1:-1]]
    last = toks[-1].group()
    if len(last) >= WORD_MIN:
        return '"' + " ".join(middle + [last]).replace('"', '""') + '"*'
    return '"' + " ".join(middle).replace('"', '""') + '"' if middle else None


def _trigram(conn, chunks, probe, kinds, injected, grade, each, need):
    """낱말 경로에 없던 문서 가운데 `probe` 를 낱말 속 부분문자열로 가진 것을 등급 4 로 더한다 → 더 있을 수
    있으면 참.

    후보는 `probe` 의 trigram 모두를 가진 문서(`MATCH` — 위치가 없는 `detail=none` 이라 이어져 있는지는 모른다)를
    최근 바뀐 순으로 `TRI_SCAN` 까지 받는다. 여러 낱말로 된 탐침은 먼저 「첫 낱말 뒤」 구(`_tail_phrase`)를 낱말
    색인에서 받아, 상한 밑이면 그것을 후보로 쓰고 trigram 은 묻지 않는다(긴 탐침의 trigram 수십 개 AND 가 말뭉치에
    비례했다). `LIKE` 로 묻지 않는다 — `LIKE` 는 trigram 이 다 든 후보 **전부**의 글을
    읽어 다시 맞춰 보느라 맞음이 드문 질의(`cses` 후보 1,530 중 맞음 174)에서 말뭉치에 비례했다. 대신 후보를
    `TRI_BATCH` 씩 SQLite 안에서 글자 그대로(`doc` 칸에 `LIKE … ESCAPE`, 필드마다) 확인하고 `need` 개를 채우거나 `TRI_CHECK` 개를
    보면 멈춘다. 사용자가 친 `%`·`_` 는 여기서 늘 글자다. 나머지 덩어리도 같은 자리에서 확인한다."""
    rng = _rowid_range(kinds)
    span = "" if rng is None else f" AND rowid >= {int(rng[0])} AND rowid < {int(rng[1])}"
    tail = _tail_phrase(probe)
    got, more = None, False
    if tail:
        # 여러 낱말로 된 탐침이 글자 그대로 있으면 첫 낱말 뒤는 낱말 색인에도 구로 있다(필요조건). 그 구의 문서가
        # 상한 밑이면 그것이 후보 전부다 — trigram 수십 개의 doclist 를 AND 하지 않는다
        tg = []
        n = each(f"SELECT rowid FROM fts_word WHERE fts_word MATCH ?{span} ORDER BY rowid DESC LIMIT {TRI_SCAN}",
                 (tail,), lambda r: tg.append(r[0]))
        if n < TRI_SCAN:
            got = tg
    if got is None:
        grams = _grams(probe)
        expr = " AND ".join('"' + g.replace('"', '""') + '"' for g in grams)
        got = []
        each(f"SELECT rowid FROM fts_tri WHERE fts_tri MATCH ?{span} ORDER BY rowid DESC LIMIT {TRI_SCAN}",
             (expr,), lambda r: got.append(r[0]))
        more = len(got) >= TRI_SCAN
        # 구가 흔해서(상한에 닿았다) 여기 왔으면 그 구로 다시 거르지 않는다 — 후보의 rowid 범위가 말뭉치를 덮어 그
        # 구의 doclist 를 거의 다 읽는다(실측 `aync-mo` 의 `"mo"*` 1만 행)
    cand = [i for i in got if i not in grade]
    # 글자 그대로 볼 덩어리(탐침, 한 글자, 3자 이상 이어진 것, `%`·`_` 가 든 것)와 낱말 경로로 볼 덩어리(그 밖 — 2자
    # 접두). `%`·`_` 든 덩어리를 여기서 함께 보므로 뒤에 따로 글을 다시 읽지 않는다(리뷰 지적 3 — 그 확인이 `each`
    # 밖에서 끊기면 결과 전체가 오류였다)
    lit = [probe] + [c for c in chunks if c != probe and (_eff_len(c) < WORD_MIN or _longest_run(c) >= TRI_MIN
                                                          or _WILD.search(c))]
    words = [c for c in chunks if c != probe and c not in lit]
    # 여기 `LIKE` 는 FTS 가 아니라 `doc` 의 칸에 건다 — `ESCAPE` 로 `%`·`_` 를 글자로 묶는다(FTS 의 `LIKE` 와 달리
    # 색인을 잃을 것이 없다). 대소문자는 ASCII 만 접는다. `instr(lower(…))` 보다 세 배 빠르다(실측 큰 리포트 100장
    # 19ms → 6.4ms) — 비용은 후보 글의 바이트다
    cond, args = _like_all(lit)
    where = (f"kind IN ({','.join('?' * len(kinds))})" + ("" if injected else " AND injected = 0"))
    found, checked = 0, 0
    while checked < len(cand) and found < need and checked < TRI_CHECK:
        batch = cand[checked:checked + TRI_BATCH]
        checked += len(batch)
        ok = set()
        each(f"SELECT id FROM doc WHERE id IN ({_ids(batch)}) AND {where} AND {cond}",
             (*kinds, *args), lambda r: ok.add(r[0]))
        for c in words:
            if not ok:
                break
            # rowid 범위 하나로 — `rowid IN (…)` 은 FTS 가 행마다 질의를 다시 세운다(접두면 행마다 병합)
            hit = set()
            each("SELECT rowid FROM fts_word WHERE fts_word MATCH ? AND rowid BETWEEN ? AND ?",
                 (_phrase(c), min(ok), max(ok)), lambda r: hit.add(r[0]))
            ok &= hit
        # 묶음마다 바로 적는다 — 다음 묶음에서 끊기면(`_Stop`) 이미 확인한 행을 잃지 않게(이슈 #20443 리뷰)
        for i in batch:
            if i in ok:
                grade[i] = 4
                found += 1
    return more or checked < len(cand)


def _rank(conn, grade, score, *, limit, per_kind):
    if not grade:
        return []
    meta = {}
    for i, kind, key, label, title, href, at, copies, m in conn.execute(
            "SELECT id, kind, key, label, title, href, at, copies, meta FROM doc"
            f" WHERE id IN ({_ids(grade)})"):
        meta[i] = (kind, key, label or title or key, href or "", at or "", copies or 1, m)
    order = [i for i in grade if i in meta]
    order.sort(key=lambda i: meta[i][1])                        # 키
    order.sort(key=lambda i: meta[i][4], reverse=True)          # 최신
    order.sort(key=lambda i: (grade[i], score.get(i) or 0.0))   # 등급, bm25
    out, per = [], {}
    for i in order:
        kind = meta[i][0]
        if per_kind is not None and per.get(kind, 0) >= per_kind:
            continue
        per[kind] = per.get(kind, 0) + 1
        k, key, title, href, at, copies, m = meta[i]
        try:
            md = json.loads(m) if m else {}
        except ValueError:
            md = {}
        out.append(Hit(k, key, title, href, "", at, grade[i], float(score.get(i) or 0.0),
                       int(copies), md if isinstance(md, dict) else {}))
        if len(out) >= limit:
            break
    return out


SNIP_BEFORE = 200                # 스니펫 창 — 첫 맞음 앞뒤로 SQLite 안에서 잘라 온다(긴 리포트 본문을 다 읽지 않게)
SNIP_SPAN = 700
SNIP_SCAN = 10_000               # 맞은 자리를 찾는 앞부분 — 그 뒤에만 있으면 글 머리 창이다


def _probes(chunks, phrase=None):
    """스니펫이 짚을 글 — 앞에서부터 처음 찾은 것이 이긴다. 질의 전체의 구(`searchq.phrase`, 이슈 #1720 ②)가 맨 앞이다 —
    글에 구가 그대로 있으면 발췌가 그 자리를 담아, 흘려보내기가 발췌만으로 「구가 든 행」 을 잰다(따로 읽지 않는다)."""
    return ([phrase] if phrase else []) + list(chunks) + [t for c in chunks for t in re.findall(r"\w+", c)]


def _with_snippets(conn, hits, chunks, phrase=None, each=None):
    """보이는 행에만 스니펫 — 본문(없으면 diff)에서 구(있으면), 그다음 첫 덩어리의 자리. 맞은 자리 둘레의 창만 SQLite 가
    잘라 준다(`instr(lower(…))` — 대소문자는 ASCII 만 접으니, 못 찾으면 글 머리 창이다)."""
    if not hits:
        return hits
    probes = _probes(chunks, phrase)
    pos = "COALESCE(" + ", ".join("NULLIF(instr(lt, ?), 0)" for _ in probes) + ", 0)"
    # 글은 행마다 한 번, 앞 `SNIP_SCAN` 자만 읽는다(MATERIALIZED) — 수 MB 짜리 리포트 본문이 있다(실측 3.3MB). 빈 칸
    # 판정은 `octet_length`(내용을 읽지 않는다). 맞은 자리와 창은 그 앞부분 안에서 잡는다
    src = "CASE WHEN octet_length(body) > 0 THEN body ELSE diff END"
    sql = (f"WITH y AS MATERIALIZED (SELECT key, substr({src}, 1, {SNIP_SCAN}) AS h FROM doc"
           f" WHERE key IN ({','.join('?' * len(hits))})),"
           " z AS MATERIALIZED (SELECT key, h, lower(h) AS lt FROM y)"
           f" SELECT key, substr(h, max(1, p - {SNIP_BEFORE}), {SNIP_SPAN}) FROM (SELECT key, h, {pos} AS p FROM z)")
    args = (*[h.key for h in hits], *probes)
    texts = {}
    if each is None:
        texts = dict(conn.execute(sql, args))
    else:                                       # 마감을 보며 — 끊기면 `_Stop` 이 부르는 쪽으로 간다
        each(sql, args, lambda r: texts.__setitem__(r[0], r[1]))
    out = []
    for h in hits:
        text = texts.get(h.key) or ""
        out.append(h._replace(snip=_snippet(text, chunks, phrase)) if text else h)
    return out


def _snippet(text, chunks, phrase=None):
    low = text.lower()
    for p in _probes(chunks, phrase):
        i = low.find(p)
        if i >= 0:
            return codecache.snippet(text, ((i, i + len(p)),))[0]
    return codecache.snippet(text, ())[0]


def lookup(keys, *, kinds, injected=False):
    """키로 고른 문서 → `Hit` 목록(키 순서, 등급 0, 스니펫 없음). 번호 정확 일치(`search._id_hits`)처럼
    매칭이 아니라 식별자로 찾는 자리가 쓴다. 파일이 없거나 못 읽으면 빈 목록이다."""
    keys = [k for k in dict.fromkeys(keys or ())]
    kinds = tuple(kinds or ())
    conn = _conn()
    if conn is None or not keys or not kinds:
        return []
    try:
        rows = conn.execute(
            "SELECT key, kind, label, title, href, at, copies, meta FROM doc"
            f" WHERE key IN ({','.join('?' * len(keys))}) AND kind IN ({','.join('?' * len(kinds))})"
            + ("" if injected else " AND injected = 0"), (*keys, *kinds)).fetchall()
    except sqlite3.Error:
        return []
    got = {}
    for key, kind, label, title, href, at, copies, m in rows:
        try:
            md = json.loads(m) if m else {}
        except ValueError:
            md = {}
        got[key] = Hit(kind, key, label or title or key, href or "", "", at or "", 0, 0.0,
                       int(copies or 1), md if isinstance(md, dict) else {})
    return [got[k] for k in keys if k in got]


def talk_in(rels, word, *, skip=()):
    """대화 기록 `rels`(캐시 상대경로, `talk.cache_rel`) 가운데 `word` 가 글자 그대로 든 것 → `{rel: (역할, 글)}` — 기록마다 가장 최근 글
    하나. `search` 는 최근에 바뀐 문서 몇백 개까지만 보므로, 정해진 기록 몇 개 안에서 빠짐없이 찾는 자리(대화 목록의 거르기, 이슈
    #20544)가 쓴다. `skip` 의 글자가 든 사람 글은 뺀다. 색인이 없거나 못 읽으면 빈 사전이다."""
    conn, out = _conn(), {}
    if conn is None or not word:
        return out
    like = "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    plain = "".join(" AND instr(d.body, ?)=0" for _ in skip)
    try:
        for k in range(0, len(rels), 500):
            part = rels[k:k + 500]
            for rel, role, body, _at in conn.execute(
                    "SELECT o.rel, o.role, d.body, MAX(COALESCE(o.at,'')) FROM talk_occ o JOIN doc d ON d.key='t:'||o.hash"
                    f" WHERE o.rel IN ({','.join('?' * len(part))}) AND d.injected=0 AND d.body LIKE ? ESCAPE '\\'"
                    f" AND (o.role<>'user' OR (1{plain})) GROUP BY o.rel", (*part, like, *skip)):
                out[rel] = ("나" if role == "user" else "답", body)
    except sqlite3.Error:
        return {}
    return out


# ── 상태 ───────────────────────────────────────────────────────────────────────

def status():
    """원천마다 `{asof, error}` 와 대화 세션 수. 파일이 없으면 `missing`. 세션 수는 색인기가 talk 회차 끝에
    `source_state.note` 에 남긴 값이다 — 검색 경로(옛 대화 카드 머리)가 부르므로 `talk_occ` 를 세지 않는다
    (말뭉치에 비례한다)."""
    conn = _conn()
    if conn is None:
        return {"missing": True, "sources": {}, "talk_sessions": 0}
    try:
        rows = conn.execute("SELECT name, asof, error, note FROM source_state").fetchall()
    except sqlite3.Error as e:
        return {"missing": False, "sources": {}, "talk_sessions": 0,
                "error": f"{type(e).__name__}: {e}"}
    src, n = {}, 0
    for name, asof, err, note in rows:
        src[name] = {"asof": asof, "error": err}
        if name == source_of(KIND_TALK) and note:
            try:
                n = int(json.loads(note).get("sessions") or 0)
            except (ValueError, TypeError, AttributeError):
                n = 0
    return {"missing": False, "sources": src, "talk_sessions": n}


# ── 문서 종류(이슈 #2203) ──────────────────────────────────────────────────────

class DocState(typing.NamedTuple):
    kinds: tuple                 # 문서 대역 안에 있는 종류(정렬 안 함)
    asof: dict                   # {"docs": …, "manual": …} — 원천의 마지막 성공 시각 또는 None
    note: dict                   # 원천 `manual` 의 `source_state.note`(없으면 {})
    missing: bool                # 색인 파일이 없다
    error: typing.Optional[str]  # 읽다 실패한 글
    failed: dict = {}            # {원천: 마지막 회차의 실패 글} — 실패한 원천만(리뷰 반영: 실패를 「싣는 중」과 가른다)


def doc_state():
    """문서 종류의 지금 상태 — 대역 안의 종류와 두 원천의 시각·매뉴얼 note. 읽기 전용 연결 하나로 묻는다."""
    conn = _conn()
    if conn is None:
        return DocState((), {"docs": None, "manual": None}, {}, True, None)
    try:
        kinds = tuple(k for (k,) in conn.execute("SELECT DISTINCT kind FROM doc WHERE id >= ? AND id < ?",
                                                 (DOC_ID_BASE, TALK_ID_BASE)))
        got = {n: (a, note, err) for n, a, note, err in conn.execute(
            "SELECT name, asof, note, error FROM source_state WHERE name IN ('docs', 'manual')")}
    except sqlite3.Error as e:
        return DocState((), {"docs": None, "manual": None}, {}, False, f"{type(e).__name__}: {e}")
    try:
        note = json.loads(got.get("manual", (None, None, None))[1] or "{}")
    except ValueError:
        note = {}
    return DocState(kinds, {n: got.get(n, (None, None, None))[0] for n in ("docs", "manual")},
                    note if isinstance(note, dict) else {}, False, None,
                    {n: v[2] for n, v in got.items() if v[2]})


def doc_body(key):
    """문서 행 하나의 본문(미리보기) — 없으면 None."""
    conn = _conn()
    if conn is None:
        return None
    try:
        row = conn.execute("SELECT body FROM doc WHERE key = ?", (key,)).fetchone()
    except sqlite3.Error:
        return None
    return row[0] if row else None


def manual_on():
    """이 프로세스에 매뉴얼 제공자(문서 제공자의 선택 메서드 `search_sections`)가 있나. 없는 실행(1회 실행,
    플러그인이 꺼진 콘솔)에서는 색인에 남은 매뉴얼 행을 내지 않는다(설계 10.2 5항)."""
    return plugin_registry.provider_method("docs", "search_sections") is not None
