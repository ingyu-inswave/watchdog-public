"""`/search/stream` — 기여자 흘려보내기(이슈 #1382 T6, 설계 4.5).

질의 하나에 기여자(jump·name·list·text·doc·talk·session·code·branch — 2단계에서 name 이 1단계의 file·symbol 을 대신한다,
이슈 #1409 계획 결정 5. branch 는 develop 보다 앞선 브랜치·워크트리의 변경분이다, 이슈 #1722. doc 은 관제소 문서와 매뉴얼의
절이다, 이슈 #2203. list 는 다른 화면의 목록 — 설정 칸·단축키·배치 — 이다, 이슈 #20485)들을 띄우고 — 빠른 줄(`FIRST`)을 먼저, 나머지는 빠른
줄이 끝나거나 `FIRST_WAIT_MS` 가 지나면(한 프로세스의 GIL 을 나눠 쓴다) — 끝나는 순서대로 조각을
NDJSON 한 줄씩 낸다 — 대화가 1초 걸려도 다른 조각이 먼저 간다(B5). 조각은
`{contrib, gen, asof, done, error, note, items}` 이고 같은 `contrib` 의 조각은 여럿일 수 있다 — 먼저 온 것(`done` 거짓, 행이
늘면 `MORE_SEC` 마다)과 끝(`done` 참, 행 전부를 다시 싣는다) 하나. 기다리는 동안에는 빈 줄도 온다. `note` 는 이름
기여자의 자판 변환·오타 안내(`{"kind": "layout"|"typo", "from", "to"}`, 계획 결정 10), 코드 기여자의 0줄 대안 안내, 브랜치
기여자의 사정(`{"kind": "branch", …}`, `branchsearch.note`), 문서 기여자의 묶음·브랜드(`{"kind": "doc", "groups", "brands"}`)
이고 그 밖은 null 이다. 행 칸은 `ROW_KEYS` 이고 `gap`·`copies_at` 은 이름 기여자 몫, `places`(자리 목록)는 브랜치 기여자
몫, `doc`(묶음·종류 낱말·문서 제목·절 수·브랜드 …)은 문서 행 몫이다(이름 기여자의 문서 제목 행에도 선다).
`src`(원천 열쇠)·`srcn`(그 원천에서 맞은 수)은 화면 목록 행 몫이다.
이슈 목록에서 연 창은 `here=issues` 를 싣는다 — 그때만 `here` 기여자가 그 목록의 이슈를 찾고 `note` 가 `{"kind": "here", "n": 전체 수}`
다(이슈 #20646). 화면은 이 조각을 순위에 섞지 않고 따로 세운다.
`mru`·`picked` 는 질의를 시작할 때 그 사람의 기록을 한 번 읽어
(`searchrecent.query_marks`, UX 결정 59) 모든 조각의 행에 채운다 — 기록이 없는 행은 0 이다. 콘솔은 HTTP/1.0 이라 응답 끝은 연결 닫힘이다
(`console._plugin_stream`).

**끝까지 찾기(이슈 #20646).** 시간이 됐다고 기여자를 세우지 않는다. 기여자마다 먼저 보내는 때(`soft_ms`,
`CONTRIBUTORS`)가 있고, 그때까지 안 끝났으면 `ctx.partial` 에 모인 행을 `done: false` 조각으로 낸다(모은 것이
없으면 생기는 대로, 그 뒤 행이 늘면 `MORE_SEC` 마다). 화면은 같은 갈래의 뒤 조각으로 앞 조각을 통째로 간다.
다 내면 끝 표시(`END_CONTRIB`)를 낸다. 기여자를 세우는 것은 셋이다 — 요청 취소, 연결 끊김, 안전 상한 `STOP_SEC`. 상한이 되면 그
기여자의 표식(`ctx.stop`)을 세운다 — 본문 색인은 progress handler 로, rg 는 감시 스레드(`codecache._watch`)로 멈추고
모은 데까지를 낸다. 표식을 못 보는 기여자(세션 제공자 검색 등)는 상한 뒤 `GRACE_MS` 에서 부르는 쪽이 그때까지
`ctx.partial` 에 모인 행으로 조각을 대신 낸다. 상한에 걸린 조각의 `error` 는 `STOP_ERROR` 다.

**취소(결정 4).** 같은 `cid` 의 더 새 `gen` 이 오면 요청 표식(`search.cancel_begin`)이 선다 — 생성기가 다음
틈(`POLL_SEC`)에 쓰기를 멈추고 끝난다. 끊긴 연결은 써 봐야 알아서, 기여자가 남아 있는 동안 `BEAT_SEC` 마다 빈 줄을
낸다. 쓰기가 실패하면 `_plugin_stream` 이 생성기를 닫는다. 어느 쪽이든 생성기의 `finally` 가 요청 표식과 남은 모든
기여자(먼저 온 조각을 이미 낸 것도) 표식을 세워 rg 자식까지 죽인다.

**단추 셋(이슈 #20646).** 대소문자·낱말 단위·정규식 가운데 하나라도 켜지면(`ctx.buttons`, 동작 탭 밖) 색인과 느슨한
맞춤을 거치지 않고 원문을 찾는다 — 본문 색인 갈래는 `searchscan`(따로 띄운 파이썬), 이름·이슈 제목·세션 이름은 `linegrep`
(rg)이다. 동작·화면 목록 행은 뺀다. 다 꺼져 있으면 두 모듈을 부르지 않는다.

**범위(설계 4.7, 결정 13).** 매뉴얼 묶음은 이 프로세스에 매뉴얼 제공자가 있을 때만 낸다.

검색 경로다 — 색인·스냅샷·심볼을 짓거나 갱신을 부르지 않는다(설계 9.2, `tests/test_talk.py` 그물).
"""
import collections
import contextvars
import json
import os
import queue
import re
import sqlite3
import sys
import threading
import time
import urllib.parse

import auth
import branchsearch
import codecache
import codeview
import config
import docs_page
import findlist
import flow_view
import jump
import linegrep
import nameindex
import nearfind
import search
import searchq
import searchrank
import searchrecent
import searchscan
import sessionref
import textindex
import tracker
import ui
import widefind
import workspan

CTYPE = "application/x-ndjson; charset=utf-8"
LIMIT = 50                     # 기여자 하나가 내는 행 상한(옛 단일 탭 상한 `search.TAB_CAP` 과 같다)
STOP_SEC = 120                 # 안전 상한 — 여기서는 기여자를 세운다. 설정이 아니다(풀면 끝없는 훑기가 스레드를 붙잡는다)
BEAT_SEC = 0.5                 # 기다리는 동안 빈 줄을 내는 간격 — 끊긴 연결은 써 봐야 안다
GRACE_MS = 30                  # 상한 뒤 표식을 못 본 기여자를 기다려 주는 틈
POLL_SEC = 0.01                # 요청 표식을 보는 간격(B3 의 100ms 안쪽)
MORE_SEC = 1.0                 # 먼저 보낸 갈래에 행이 늘었을 때 다시 보내는 간격 — 원문 훑기는 8초까지 간다
STOP_ERROR = "2분까지만 찾았다 — 일부만"
NO_EDGE = "edge 저장소를 못 찾았다 — 코드 쪽을 못 봤다"
ROW_KEYS = ("kind", "key", "title", "hl", "loc", "tail", "href", "ref", "line", "grade", "gap",
            "stale", "copies", "when", "mru", "picked", "copies_at", "phrase", "loose", "places", "doc",
            "src", "srcn")
NAME_BUILDING = "이름 색인을 짓는 중이다 — 몇 초"
DOC_BUILDING = "문서의 절과 본문을 색인에 싣는 중이다 — 처음 한 번, 몇 초. 문서 제목은 지금도 나온다"
# 한 번도 끝까지 못 돈 원천이 마지막 회차에 실패했으면 「싣는 중」 대신 이것이다(제공자가 매번 던지면 「처음 한 번」이 영영 붙는다)
DOC_FAILED = "문서 색인을 싣지 못했다 — {error}"
# 화면 목록 조각의 두 안내(이슈 #20485 6-1, 판단 40·51·96) — 낱말 사이에 「 · 」 를 쓰지 않는다(창이 그 글자로 가른다)
LIST_BUILDING = "색인을 다시 짓는 중 — 방금 켠 화면은 곧 나온다"
LIST_FAILED = ("색인을 다시 짓지 못했다 — {at}에 지은 색인으로 찾았다. 그 뒤에 켠 화면은 아직 안 나온다. "
               "「검색 창에 싣기」 카드를 저장하면 다시 짓는다")
DOC_ALL_MAX = 5                # 전체 탭에서 문서 기여자가 내는 행 상한(문서 설계 10.3 — 위 15줄의 문서 행 5줄 이하)
# 덧붙인 다른 해석(자판 변환·초성 가운데 원 결과가 아닌 쪽)의 행 등급 — 오타(6) 뒤. 「원 결과가 위, 바꾼 말의 결과는 그
# 아래 따로」(설계 4.3 한국어 3, B13)를 행 칸만 보는 순위 열쇠가 지키게 한다(결정 이력 34).
ALT_GRADE = 7
LOOSE_GRADE = 1                # 코드 낱말 줄(이슈 #1720 ①) — `_code` 주석
URL_TITLE = "이 주소 새 탭에서 열기"

Contributor = collections.namedtuple("Contributor", "name soft_ms fn")


def row(**kw):
    """행 하나 — 계약 칸 전부를 채운다(없는 칸은 `null`)."""
    out = dict.fromkeys(ROW_KEYS)
    out.update(kw)
    return out


def _hl(title, chunks):
    """제목 안 덩어리 자리 `[[시작, 끝], …]` — **원래 제목**의 글자 자리다. 소문자 꼴에서 찾되 글자마다 원래 자리를
    짝지어 둔다 — `İ`.lower() 처럼 길이가 바뀌는 글자가 앞에 있으면 소문자 꼴의 자리가 밀린다(리뷰 지적 13)."""
    title = title or ""
    low, back = [], []
    for k, ch in enumerate(title):
        lc = ch.lower()
        low.append(lc)
        back += [k] * len(lc)
    low, out = "".join(low), []
    for c in chunks:
        i = low.find(c) if c else -1
        if i >= 0:
            out.append([back[i], back[i + len(c) - 1] + 1])
    return sorted(out)


def _literal_text(query):
    """단추가 켜졌을 때 원문에서 찾을 글 — 파서가 줄 번호로 뗀 꼬리(`port:8097` 의 `:8097`)를 친 그대로 되붙인다. 떼인 채 찾으면
    정규식 `\\d\\d:30` 이 `\\d\\d` 로 줄어 엉뚱한 줄이 선다. 정확히 `"…"` 는 파서가 꼬리를 떼지 않는다."""
    if query.line is None:
        return query.text
    raw = (query.raw or "").strip()
    return query.text + raw[searchq._LINE.match(raw).end(1):]


class _Ctx:
    """기여자 하나의 실행 문맥. `stop` 은 상한·취소 표식, `partial` 은 끝나기 전에 낼 수 있게 모은 행. `deadline` 은
    안전 상한의 시각, `soft` 는 다음에 먼저 보낼 시각이다(`sent` 는 먼저 보낸 행 수, `finished` 는 결과를 냈나)."""

    def __init__(self, query, tab, injected, shared, deadline, cid=None, inc=False, drop=frozenset(), opts=None, here=None):
        self.query, self.tab, self.injected, self.shared = query, tab, injected, shared
        self.here = here                               # 창을 연 이슈 목록의 거르기(`_HereAsk`) — 없으면 None
        self.cid, self.inc = cid, inc
        self.drop, self.opts = drop, opts
        self.scope = codecache.path_scope((opts or {}).get("globs"))      # 경로 칸(이슈 #1720) — 없으면 None
        # 원문을 찾을 손잡이(동작 탭은 단추가 안 닿는다). 정확히 `"…"` 는 정규식 단추가 켜져 있어도 글자 그대로다
        self.buttons = None
        if tab != "act" and opts_on(opts):
            self.buttons = {**opts, "regex": opts["regex"] and not query.exact}
        self.literal = _literal_text(query) if self.buttons else query.text      # 원문에서 찾을 글
        self.tabs = eff_tabs(query, tab, drop, self.scope, self.buttons is not None)
        self.deadline = self.soft = deadline
        self.sent = 0
        self.finished = False
        self.stop = threading.Event()
        self.partial = []
        self.timed_out = False
        self.cut = None                    # 상한 표식을 세운 뒤 기다려 줄 끝 시각
        self.chunks = textindex.parse_chunks(query.text)
        self.phrase = searchq.phrase(query.text)       # 구 비교 꼴(이슈 #1720 ②) — 낱말이 하나면 None


class _Shared:
    """기여자들이 같이 쓰는 코드 원천 — git resolve 자식 프로세스는 요청마다 한 번."""

    def __init__(self):
        self._lock = threading.Lock()
        self._src = None
        self._done = False

    def code_source(self):
        with self._lock:
            if not self._done:
                self._src = search._code_source()
                self._done = True
            return self._src


# ── 기여자 ─────────────────────────────────────────────────────────────────────

_URL = re.compile(r"^https?://[^\s<>\"']+$", re.I)
_ISSUE_PATH = re.compile(r"^(?:/[\w.\-]+)?/issues/(\d{1,9})(?:/.*)?$")


def _url_rows(raw):
    """붙여 넣은 주소(B24, UX 결정 15) — 「이 주소 새 탭에서 열기」 행, 관제소 이슈 주소면 그 이슈 행도. 관제소 주소는
    포트가 콘솔 포트(`config.CONSOLE_PORT`)인 것으로 가린다."""
    u = raw.strip()
    if not _URL.match(u):
        return []
    out = [row(kind="jump", key=f"jump:url:{u}", title=URL_TITLE, loc=u, href=u, grade=0)]
    try:
        parts = urllib.parse.urlsplit(u)
        port = parts.port
    except ValueError:
        return out
    m = _ISSUE_PATH.match(parts.path or "")
    if m and port == config.CONSOLE_PORT:
        targets, _uniq = jump.lookup(f"#{m.group(1)}")
        out += [row(kind="jump", key=f"jump:{t.kind}:{t.label}", title=f"{t.label} {t.title}", loc=t.detail,
                    href=t.href, grade=0) for t in targets]
    return out


def _jump(ctx):
    targets, _uniq = jump.lookup(ctx.query.raw)
    rows = [row(kind="jump", key=f"jump:{t.kind}:{t.label}", title=f"{t.label} {t.title}",
                loc=t.detail, href=t.href, grade=0) for t in targets]
    return rows + _url_rows(ctx.query.raw or ""), None, None


# ── 이름(이슈 #1409 T5, 계획 결정 1·2·5) ──────────────────────────────────────────
#
# 색인기가 내건 이름 색인(`nameindex.current()`)을 읽기만 한다 — 짓지도 내걸지도 않는다(설계 9.2). 같은 창(cid)의
# 직전 결과 메모를 들고 있다가 다음 글쇠의 `prev` 로 넘긴다(점진 좁히기, 계획 T3) — 상한은 낡은 요청 표식과 같은
# `search.CANCEL_KEEP` 개.
_NAME_MEMO = collections.OrderedDict()
_NAME_LOCK = threading.Lock()
# 이름 항목 갈래(`Item.sub`) → 행 종류(화면 `classOf`·아이콘 표가 읽는 이름)
_SUB_KIND = {"T": "type", "M": "method", "F": "func", "D": "func", "S": "screen", "screen": "screen",
             "table": "table", "config": "config"}
# 접두의 종류 글자(`#` TMFD, `@` SX) → 이름 항목 갈래
_LETTER_SUB = {"T": {"T"}, "M": {"M"}, "F": {"F"}, "D": {"D"}, "S": {"S"}, "X": {"screen"}}


def _memo_get(cid):
    if not cid:
        return None
    with _NAME_LOCK:
        return _NAME_MEMO.get(cid)


def _memo_put(cid, memo):
    if not cid or memo is None:
        return
    with _NAME_LOCK:
        _NAME_MEMO[cid] = memo
        _NAME_MEMO.move_to_end(cid)
        while len(_NAME_MEMO) > search.CANCEL_KEEP:
            _NAME_MEMO.popitem(last=False)


def _abs_path_query(query):
    """붙여 넣은 절대 경로(B12) → 이름 색인의 경로 꼴(저장소 상대 경로, 홈 아래면 `~/…`). 아니면 None."""
    if not query.path or "/" not in (query.text or ""):
        return None
    full = "/" + query.text
    for key in list(config.MERGE_REPOS):
        root = ((config.merge_repo(key) or {}).get("path") or "").rstrip("/")
        if root and full.startswith(root + "/"):
            return full[len(root) + 1:]
    home = os.path.expanduser("~").rstrip("/")
    if home and full.startswith(home + "/"):
        return "~" + full[len(home):]
    return None


def _row_kind(it):
    if it.kind == "name":
        return _SUB_KIND.get(it.sub, "name")
    if it.kind == "rec":
        return it.sub or "issue"
    if it.kind == "doc":
        return textindex.doc_kind(it.sub)
    return it.kind


def doc_src(name):
    """관제소 문서 파일 → 이름 색인에서 같은 파일의 파일 행 키(문서 설계 결정 13 — 화면이 한 행으로 접는다)."""
    return docs_page.src_key(name)


def doc_field(group, word, title, *, file=None, parent=None, n=None, brands=None, of=None):
    """문서 행의 `doc` 칸 — 묶음 키, 종류 낱말, 문서 제목, 파일, 윗 절, 절 수, 브랜드, 펼친 절이면 그 문서 행 키."""
    return {"group": group, "word": word, "title": title, "file": file, "parent": parent or None, "n": n,
            "brands": brands, "src": doc_src(file), "of": of}


def _name_row(h, line, stale_ref, secondary=False):
    it = h.item
    href, row_line, stale, tail = it.href, it.line, False, None
    if line and (it.kind == "file" or h.folded is not None):
        # 줄 꼬리(`이름:40`, B12)는 그 파일의 그 줄로 — 파일 행이 타입 행으로 접혔으면 접힌 파일의 줄이다
        href, row_line = (h.folded.href if h.folded is not None else href).split("#", 1)[0] + f"#L{line}", line
    if stale_ref and it.key.startswith("s:edge:") and f"/{stale_ref}/" in href:
        stale, tail = True, f"옛 심볼 색인 {stale_ref[:8]} 기준"
    if h.copies:
        tail = " · ".join(t for t in (tail, f"사본 {h.copies}곳 더") if t)
    if it.kind == "act" and it.loc:
        tail = it.loc
    return row(kind=_row_kind(it), key=it.key, title=it.name, hl=[list(s) for s in h.spans],
               loc=(it.path if it.kind == "act" else (it.loc or it.path)) or None, tail=tail, href=href,
               ref=stale_ref if stale else None, line=row_line, grade=ALT_GRADE if secondary else h.grade,
               gap=h.gap, stale=stale,
               copies=h.copies, when=it.when,
               copies_at=[{"place": c.place or c.sub, "loc": c.loc or c.path, "href": c.href}
                          for c in h.copies_at] or None,
               places=list(it.places) if it.places else None,
               doc=_name_doc(it))


def _name_doc(it):
    """이름 색인의 문서 제목 항목(키 `doc:<파일>`) → `doc` 칸. 그 밖 항목은 None."""
    if it.kind != "doc":
        return None
    name = it.key[len(textindex.DOC_KIND_PREFIX):]
    return doc_field(it.sub, it.loc, it.name, file=name)


def _name_drop(ix, tab, drop, tabs):
    """거르기 칸(`drop`) → 이름 색인의 (허용 갈래 또는 None, 뺄 (종류, 갈래) 쌍들). 코드 이름 탭은 허용 갈래로,
    파일 탭은 저장소·자리 쌍으로 뺀다 — 모두 색인 안에서다(이슈 #1449). 브랜치·워크트리 새
    파일(갈래 `edge-changes`)은 「저장소 밖 자리」가 아니라 열쇠 `branch` 로 빠진다 — 파일 탭과 전체 탭 모두(#1722 D8).
    이슈 제목은 이름 색인에서 기록의 한 갈래지만 창에서는 따로 선다(이슈 #20646) — 찾는 종류(`tabs`)에 「이슈」와 「기록」
    가운데 하나만 있으면 나머지를 뺀다."""
    if tab == "name" and drop:
        return set().union(*(v for k, v in NAME_KEYS.items() if k not in drop)), None
    pairs = set()
    if tab == "file":
        for k in drop & set(FILE_REPO_SUB):
            pairs.add(("file", FILE_REPO_SUB[k]))
        if "place" in drop:
            pairs |= {("file", s) for s in ix.subs_of("file") - set(FILE_REPO_SUB.values())}
    elif tab == "all" and "branch" in drop:
        pairs.add(("file", branchsearch.BRANCH_SUB))
    elif tab == "doc":
        pairs |= {("doc", k) for k in drop if not k.startswith(BRAND_DROP)}
    if "rec" in tabs and "issue" not in tabs:
        pairs.add(("rec", "issue"))
    elif "issue" in tabs and "rec" not in tabs:
        pairs |= {("rec", s) for s in ix.subs_of("rec") - {"issue"}}
    return None, pairs or None


def _name(ctx):
    ix = nameindex.current()
    if ix is None:
        return [], None, NAME_BUILDING
    want = (ctx.tabs | ({"rec"} if "issue" in ctx.tabs else set())) & set(search.NAME_TABS)
    if not want:
        return [], ix.asof, None
    kinds = None if want == set(search.NAME_TABS) else frozenset(want)
    subs = None
    letters = ctx.query.kinds
    if letters and letters not in searchq.NAMED_KINDS:
        subs = set().union(*(_LETTER_SUB.get(c, set()) for c in letters))
    allow, drop = _name_drop(ix, ctx.tab, ctx.drop, ctx.tabs)
    if allow is not None:
        subs = allow if subs is None else subs & allow
    text = _abs_path_query(ctx.query)
    if text is not None:
        kinds = frozenset({"file"})          # 붙여 넣은 경로는 그 파일 — 같은 파일의 심볼 행이 경로로 같이 맞지 않게
    else:
        # `파일:줄` 은 이름 갈래의 말이다 — 정규식일 때만 글 전체가 식이다
        text = ctx.literal if ctx.buttons and ctx.buttons["regex"] else ctx.query.text
    # 접두 종류 글자는 색인 안에서 거른다 — 상위 LIMIT 에서 자른 뒤 거르면 그 아래의 맞는 행이 사라진다(#1409 결정 이력 59)
    # 경로 범위도 색인 안에서 — 상위 LIMIT 을 자르기 전에 건다(이슈 #1720 후보 3, 위와 같은 논거)
    scope = ctx.scope if ctx.tab != "act" else None
    info = getattr(ix, "info", None) or {}
    stale_ref = (info.get("edge-symbols") or {}).get("ref")
    if ctx.buttons:
        return _literal_name(ctx, ix, text, stale_ref, kinds=kinds, subs=subs, drop=drop, scope=scope)
    res = ix.search(text, kinds=kinds, subs=subs, limit=LIMIT, deadline=ctx.deadline, cancel=ctx.stop,
                    prev=_memo_get(ctx.cid), inc=ctx.inc, drop=drop, scope=scope)
    _memo_put(ctx.cid, res.memo)
    line = ctx.query.line or res.line
    note = res.note
    layout = isinstance(note, dict) and note.get("kind") == "layout"
    primary = layout and note.get("primary")
    items = []
    for h in res.rows:
        secondary = layout and ((h.alt is None) if primary else (h.alt is not None))
        items.append(_name_row(h, line, stale_ref, secondary))
        ctx.partial.append(items[-1])
    return items, ix.asof, None, res.note


def _lit_grade(spans, text):
    """원문으로 맞은 이름의 등급(설계 5절) — 이름 전체면 0, 앞머리면 1, 그 밖 4."""
    if list(spans[:1]) == [(0, len(text))]:
        return 0
    return 1 if spans and spans[0][0] == 0 else 4


def _literal_name(ctx, ix, text, stale_ref, **filters):
    """단추가 켜진 이름 갈래 — 거른 이름(질의에 `/` 가 있으면 경로)을 `linegrep` 에 보낸다. 자판 변환·오타 안내는 없다."""
    by_path = "/" in text
    ids, lines = ix.lines(inc=ctx.inc, by_path=by_path, **filters)
    got, error = linegrep.match(lines, text, ctx.buttons, cancel=ctx.stop, exact=ctx.query.exact)
    found = {}
    for n, spans in got:
        i, line = ids[n], lines[n]
        grade = _lit_grade(spans, line)
        if by_path:                  # 경로 안 자리를 이름 안 자리로 옮긴다 — 칠하는 글은 이름이다
            name = ix.items[i].name
            off = len(line) - len(name) if line.endswith(name) else len(line)
            spans = [(max(a - off, 0), b - off) for a, b in spans if b > off]
        found[i] = (grade, 0, tuple(spans))
    items = [_name_row(h, ctx.query.line, stale_ref) for h in ix.literal(found, LIMIT, inc=ctx.inc, **filters)]
    ctx.partial.extend(items)
    return items, ix.asof, error


def list_rows(text, table):
    """화면 목록 행(이슈 #20485 6-1, 판단 31·33·34) — 원천마다 앞 `search.MAX_PER_KIND` 행, 넘으면 끝에 「모두 보기」 행. 여는 주소는
    그 화면을 친 글(`q`)로 거르고 행 열쇠(`at`)로 닿는다. 제 주소가 있는 원천(`Source.open`, 고객)은 거르기 없이 그 주소다."""
    def enc(s):
        return urllib.parse.quote(s, safe="")
    ws, out = findlist.words(text), []
    for key, hits, n in findlist.search(text, table=table, per=search.MAX_PER_KIND):
        src = findlist.SOURCES[key]
        href = src.screen if src.open else f"{src.screen}{'&' if '?' in src.screen else '?'}q={enc(text)}"
        out += [row(kind="act", key=f"l:{key}:{e.at}", title=e.title, hl=_hl(e.title, ws), loc=e.sub,
                    href=src.open(e.at) if src.open else f"{href}&at={enc(e.at)}", grade=grade, src=key, srcn=n) for e, grade in hits]
        if n > len(hits):
            name = ui.screen_name(src.screen.partition("?")[0], src.screen_name)
            out.append(row(kind="act", key=f"l:{key}:all", title=f"{src.label} {n:,}건 모두 보기",
                           loc=f"{name} 화면을 연다" if src.open else f"{name} 화면에 「{text}」 필터를 건 채 연다",
                           href=href, grade=9, src=key, srcn=n))
    return out


COUNT_KEEP_S = 5.0                 # 고객의 수를 메모리에 두는 시간 — 글쇠마다 다시 세지 않는다
_COUNTED = {}                      # {(DB, 고객 id): (센 시각, [글])}
_COUNT_LOCK = threading.Lock()     # 셈은 한 번에 하나 — 기다린 요청은 앞의 셈을 그대로 쓴다


def _counts(ctx, cids):
    """`{고객 id: [보조 글]}` — `COUNT_KEEP_S` 초 안에 센 것은 다시 세지 않는다. 다음 글쇠에 밀린 요청(`ctx.stop`)은 새로 세지 않는다."""
    import customer_log                                  # 함수 안 — 고객이 맞은 검색만 싣는다
    import projects
    with _COUNT_LOCK:
        at = _clock()
        for key in [k for k, v in _COUNTED.items() if at - v[0] > COUNT_KEEP_S]:
            del _COUNTED[key]
        missing = {cid for cid in cids if (tracker.DB_PATH, cid) not in _COUNTED}
        if missing and not ctx.stop.is_set():
            conn = tracker.connect_ro()
            try:
                now = tracker._now()
                for c in customer_log.overview(conn, now, cids=missing):
                    _COUNTED[tracker.DB_PATH, c["id"]] = (at, [text for _kind, text in projects.customer_sum(c, now)])
            finally:
                conn.close()
        return {cid: _COUNTED[tracker.DB_PATH, cid][1] for cid in cids if (tracker.DB_PATH, cid) in _COUNTED}


def _counted(ctx, rows):
    """고객 행의 보조 글 「고객 · 안 끝났다 2 · …」 — 수는 바뀌므로 표에 싣지 않고 그릴 때 센다(`_counts`). 셈이 늦으면 행은 보조 글 없이
    먼저 나가고(`ctx.partial`) 끝 조각이 채운다. 못 세면 「고객」 만 남는다."""
    want = {r["key"]: int(r["key"].rpartition(":")[2]) for r in rows if r["src"] == "customers" and not r["key"].endswith(":all")}
    if not want:
        return rows
    ctx.partial[:] = [{**r, "loc": None} if r["key"] in want else r for r in rows]
    said = {}
    try:
        said = _counts(ctx, set(want.values()))
    except Exception as e:  # noqa: BLE001 — 수를 못 세도 고객으로 가는 행은 선다. 글에 고객 이름이 들 수 있어 종류만 적는다
        print(f"[searchstream] customers: {type(e).__name__}", file=sys.stderr)
    return [{**r, "loc": " · ".join(("고객", *said.get(want[r["key"]], ())))} if r["key"] in want else r for r in rows]


def _list(ctx):
    if ctx.tab not in ("all", "act"):
        return [], None, None
    table = findlist.current()
    if table is None:
        return [], None, LIST_BUILDING
    error = None
    if findlist.stale():
        error = LIST_BUILDING
    elif table.error:
        error = LIST_FAILED.format(at=time.strftime("%m-%d %H:%M", time.localtime(table.built_at)))
    return _counted(ctx, list_rows(ctx.query.text, table)), table.built_at, error


def _index_asof(res, kinds):
    """기여자 조각의 기준 시각 — 그 종류들 원천의 마지막 성공 가운데 가장 오래된 것(하나라도 짓는 중이면 None)."""
    vals = [res.asof.get(k) for k in kinds]
    return None if not vals or any(not v for v in vals) else min(vals)


def _rec_kinds(kinds, drop):
    """기록 탭 거르기 칸 → 본문 색인에 물을 종류(색인 안에서 거른다 — 이슈 #1449)."""
    out = []
    for k in kinds:
        key = "plugin" if k.startswith(textindex.PLUGIN_KIND_PREFIX) else k
        if key not in drop:
            out.append(k)
    return tuple(out)


def _scan_error(ctx, error):
    """원문 훑기의 오류 → 화면 글. 식 자체가 틀렸으면 이름·코드 갈래와 같은 rg 의 글로 바꿔 화면에 한 번만 서게 하고,
    rg 는 읽는데 파이썬만 못 읽는 식은 `searchscan.BAD_REGEX` 그대로다."""
    if error == searchscan.BAD_REGEX:
        return linegrep.match([""], ctx.literal, ctx.buttons, cancel=ctx.stop)[1] or error
    return error


def _scan(ctx, kinds, limit, *, grades=None, per_kind=None, on_hits=None):
    """본문 색인 갈래의 원문 훑기 → `textindex.Result`. `on_hits(지금까지의 행)` 는 새 행이 올 때마다 부른다."""
    got = []

    def more(new):
        got.extend(new)
        on_hits(got)
    return searchscan.scan(kinds, ctx.literal, ctx.buttons, limit=limit, grades=grades, per_kind=per_kind,
                           injected=ctx.injected, exact=ctx.query.exact, cancel=ctx.stop,
                           on_rows=more if on_hits else None)


def _index_rows(ctx, kinds, grades=None, limit=None, body_k=None, on_hits=None):
    """본문 색인 갈래의 하나뿐인 문 → `(Result, 낼 수 있는 행, 안내 글)`. 단추가 켜지면 색인 대신 원문을 훑는다 —
    그때만 `on_hits` 를 부른다."""
    if ctx.buttons:
        res = _scan(ctx, kinds, limit or LIMIT, grades=grades, on_hits=on_hits)
        # 훑기의 오류는 그때까지 찾은 행을 버리지 않는다 — 안내만 더한다
        notes, hits = search.index_notes(res._replace(error=None), kinds)
        if res.error:
            notes.append(_scan_error(ctx, res.error))
    else:
        res = textindex.search(ctx.query.text, kinds=kinds, limit=limit or LIMIT, injected=ctx.injected,
                               exact=ctx.query.exact, deadline=ctx.deadline, cancel=ctx.stop, grades=grades,
                               body_k=body_k)
        notes, hits = search.index_notes(res, kinds)
    return res, hits, (" · ".join(notes) or None)


def _text_tail(h, words):
    """관제소 행의 상세 — 이슈는 상태 낱말(`search.issue_words`), 리포트는 그 이슈 번호, 플러그인 파일 갈래는 갈래 이름."""
    if h.kind == textindex.KIND_ISSUE:
        return words.get(h.key) or None
    if h.kind == textindex.KIND_REPORT:
        pair = search._report_pair(h)
        return f"이슈 #{pair[0]}" if pair else None
    if h.kind.startswith(textindex.PLUGIN_KIND_PREFIX):
        return search._kind_label(h.kind)
    return None


ISSUE_KINDS = (textindex.KIND_ISSUE, textindex.KIND_LOG)      # 이슈 탭의 종류 — 기록 탭과 전체 탭 「기록」에서는 빠진다


def _text_plan(ctx):
    """본문 색인에 물을 것 `[(종류들, 등급 범위 또는 None)]` — 종류끼리 겹치지 않는다. 기록 탭은 이슈·이슈 기록을 뺀 것의 제목과
    본문이다. 전체 탭은 제목 맞음(등급 0·1)을 「이슈」「기록」이, 본문 맞음(2~4)을 「본문」이 켜고 끈다(이슈 #20646).
    한쪽 몫만 원하면 색인이 순위 전에 등급으로 거른다 — 상위 50 을 자른 뒤 거르면 제목 맞음이 많은 말에서 본문 몫이 0행이
    된다(이슈 #1449 리뷰)."""
    kinds = textindex.console_kinds()
    recs = tuple(k for k in kinds if k not in ISSUE_KINDS)
    if ctx.tab == "rec" or ctx.query.kinds == "console":
        plan = [(_rec_kinds(recs, ctx.drop), None)] if "rec" in ctx.tabs else []
    else:
        body = "body" in ctx.tabs
        titled = tuple(k for k in kinds if ("issue" if k in ISSUE_KINDS else "rec") in ctx.tabs)
        plan = [(titled, None if body else (0, 1))]
        if body:
            plan.append((tuple(k for k in kinds if k not in titled), (2, 4)))
    return [(ks, g) for ks, g in plan if ks]


def _text(ctx):
    """관제소 본문 색인 행(전체·기록 탭). 종류는 그 기록의 종류 그대로다(화면은 조각 `contrib` 와 `grade` 로 가른다)."""
    hits, asof, errors = [], [], []

    def lay(found, words):
        return [row(kind=h.kind, key=h.key, title=h.title, hl=_hl(h.title, ctx.chunks), loc=h.snip,
                    tail=_text_tail(h, words), href=h.href, grade=h.grade, copies=h.copies, when=h.when or None)
                for h in found]

    def early(got):
        ctx.partial[:] = lay(hits + got, {})
    for kinds, grades in _text_plan(ctx):
        res, got, error = _index_rows(ctx, kinds, grades, on_hits=early)
        hits += got
        asof.append(_index_asof(res, kinds))
        errors += [e for e in (error or "").split(" · ") if e and e not in errors]
    if not asof:
        return [], None, None
    if len(asof) > 1:                                     # 둘로 나눠 물었다 — 상한에서 자르기 전에 한 순위로 잇는다
        hits.sort(key=lambda h: (h.grade, h.rank))
    asof, error = (None if None in asof else min(asof)), (" · ".join(errors) or None)
    # 찾은 행을 리포트 살아 있음 확인·상태 낱말보다 먼저 올린다 — 둘이 부하 때 수십 ms 라 그사이 먼저 보내는 때가 되면
    # 이 행부터 간다(이슈 #20443). 먼저 온 조각에는 지운 리포트 행이 섞일 수 있고, 끝 조각이 통째로 갈음한다
    ctx.partial[:] = lay(hits, {})
    alive = search._existing_reports(
        [p for p in (search._report_pair(h) for h in hits if h.kind == textindex.KIND_REPORT) if p])
    hits = [h for h in hits if h.kind != textindex.KIND_REPORT or search._report_pair(h) in alive]
    ctx.partial[:] = lay(hits, {})
    return lay(hits, search.issue_words(hits)), asof, error


# ── 이슈(이슈 #20646) ─────────────────────────────────────────────────────────
#
# 이슈 탭에서만 돈다. 제목 맞음(`nearfind` — 조사·띄어쓰기·내가 쓴 글까지)이 먼저이고, 본문이나 기록에서 맞은 이슈가 그 뒤다.
# 한 이슈는 한 줄이다. 전체 탭의 이슈 행은 지금처럼 이름·본문 기여자가 낸다.
ISSUE_BODY = 10                # 본문 맞음의 등급 = 이 값 + 본문 색인 등급. 화면이 이 값으로 두 무리를 가른다
ISSUE_HITS = 400               # 본문 색인에서 받는 맞음 수 — 한 이슈의 기록 여럿이 한 줄로 접히므로 행 상한보다 넉넉히 받는다
ISSUE_BODY_K = 2000            # 본문 색인의 후보 수(`textindex.BODY_K` 대신)
NAMED_GRADE = 4                # 이름 색인만 맞힌 제목의 가장 앞 등급 — `nearfind` 의 가장 느슨한 급(3) 뒤
_IssueRef = collections.namedtuple("_IssueRef", "kind key meta")     # `search.issue_words` 가 읽는 세 칸


def _hit_issue(h):
    """본문 색인의 이슈·이슈 기록 행 → 이슈 번호(못 읽으면 None)."""
    return widefind._issue_of_key(h.key) if h.kind == textindex.KIND_ISSUE else (h.meta or {}).get("iid")


def issue_rows(near, hits, words, chunks, skip=()):
    """제목이 맞은 이슈(`nearfind.Near`)와 본문 색인의 맞음(`textindex.Hit`, 잘 맞은 차례) → 행. 한 이슈에 한 줄이고 제목 쪽이
    이긴다. `words` 는 상태 낱말 {행 키: 낱말}, `chunks` 는 칠할 덩어리, `skip` 은 세우지 않을 이슈 번호다."""
    loose = near.words.lower().split() or chunks
    out, seen = [], set(skip)
    for r in near.rows:
        if r.iid in seen:
            continue
        seen.add(r.iid)
        key = f"i:{r.iid}"
        said = f'{"결정 답" if r.said.kind == "dec" else "내 글"} · {r.said.text}' if r.said is not None else None
        out.append(row(kind="issue", key=key, title=r.title, hl=_hl(r.title, loose if r.grade >= 2 else chunks), loc=said,
                       tail=words.get(key) or r.state or None, href=f"/issues/{r.iid}", grade=r.grade))
    for h in hits:
        iid = _hit_issue(h)
        if iid is None or iid in seen:
            continue
        seen.add(iid)
        key, title = f"i:{iid}", h.title.removeprefix(f"#{iid} ")
        where = "본문" if h.kind == textindex.KIND_ISSUE else "기록"
        out.append(row(kind="issue", key=key, title=title, hl=_hl(title, chunks), loc=" · ".join(x for x in (where, h.snip) if x),
                       tail=words.get(key) or None, href=f"/issues/{iid}", grade=ISSUE_BODY + h.grade, when=h.when or None))
    return out


def _title_near(conn, ctx, info):
    """제목이 맞은 이슈. 정확히 `"…"` 는 그 구가 제목에 글자 그대로 든 것만이라 느슨한 맞춤을 거치지 않는다."""
    q = ctx.query.text
    if not ctx.query.exact:
        return nearfind.find(conn, q, widefind.load_said(conn, q))
    low = " ".join(q.split()).casefold()
    return nearfind.Near(tuple(nearfind.NearRow(i, r["title"] or "", tracker.STATE_LABEL.get(r["state"], ""), 0, None)
                               for i, r in sorted(info.items(), reverse=True) if low in (r["title"] or "").casefold()), "", ())


def _title_named(ctx, info, near):
    """`nearfind` 는 못 맞히고 이름 색인만 맞히는 제목(초성·자판 변환)을 제목 맞음 뒤에 잇는다 — 전체 탭의 이슈 행(이름
    기여자)이 여기도 서게. → `(Near, {번호: 칠할 자리})`. 색인을 아직 안 내걸었으면 그대로다. 하나 더 받아, 상한에서
    잘린 것을 `_issue` 가 안다."""
    ix = nameindex.current()
    if ix is None:
        return near, {}
    res = ix.search(ctx.query.text, kinds=frozenset({"rec"}), drop={("rec", s) for s in ix.subs_of("rec") - {"issue"}},
                    limit=LIMIT + 1, deadline=ctx.deadline, cancel=ctx.stop)
    have = {r.iid for r in near.rows}
    rows, spans = [], {}
    for h in res.rows:
        i = int(h.item.key.partition(":")[2])
        if i not in info or i in have:
            continue
        title = info[i]["title"] or ""
        rows.append(nearfind.NearRow(i, title, tracker.STATE_LABEL.get(info[i]["state"], ""),
                                     max(NAMED_GRADE, h.grade), None))
        if title == h.item.name:            # 색인이 옛 제목이면 자리가 어긋난다
            spans[i] = [list(s) for s in h.spans]
    return near._replace(rows=near.rows + tuple(rows)), spans


def _title_literal(ctx, info):
    """단추가 켜진 제목 맞음 → `(Near, {번호: 칠할 자리}, 오류)`. 느슨한 맞춤·내가 쓴 글 없이 제목 원문만 본다."""
    ids = sorted(info, reverse=True)
    titles = [info[i]["title"] or "" for i in ids]
    got, error = linegrep.match(titles, ctx.literal, ctx.buttons, cancel=ctx.stop, exact=ctx.query.exact)
    rows = sorted((nearfind.NearRow(ids[n], titles[n], tracker.STATE_LABEL.get(info[ids[n]]["state"], ""),
                                    _lit_grade(spans, titles[n]), None) for n, spans in got),
                  key=lambda r: (r.grade, -r.iid))
    return nearfind.Near(tuple(rows), "", ()), {ids[n]: [list(s) for s in spans] for n, spans in got}, error


def _tracker_ro():
    conn = sqlite3.connect(f"file:{urllib.parse.quote(tracker.DB_PATH)}?mode=ro", uri=True, timeout=tracker.BUSY_TIMEOUT_SEC)
    conn.row_factory = sqlite3.Row
    return conn


def _state_words(rows, info):
    """이슈 행들의 상태 낱말 `{행 키: 낱말}`(`search.issue_words`). `info` 는 `{번호: 제목 행}`."""
    return search.issue_words([_IssueRef(textindex.KIND_ISSUE, r["key"], {"state": info[i]["state"]}) for r in rows
                               if (i := widefind._issue_of_key(r["key"])) in info])


def _paint(rows, near, spans):
    """앞쪽 제목 행에, 칠할 자리를 따로 아는 것은 그 자리를 넣는다. `issue_rows` 가 제목 행을 `near.rows` 차례로 맨 앞에 낸다."""
    for r, t in zip(rows, near.rows):
        if t.iid in spans:
            r["hl"] = spans[t.iid]
    return rows


def _issue(ctx):
    conn = _tracker_ro()
    spans, said = {}, None
    try:
        info = {r["id"]: r for r in tracker.title_rows(conn)}
        if ctx.stop.is_set():                              # 다음 글쇠에 밀렸다 — 제목 찾기는 중간에 끊을 길이 없어 앞에서 본다
            return [], None, None
        if ctx.buttons:
            near, spans, said = _title_literal(ctx, info)
        else:
            near = _title_near(conn, ctx, info)
            if not ctx.query.exact:
                near, spans = _title_named(ctx, info, near)
    finally:
        conn.close()
    over = {r.iid for r in near.rows[LIMIT:]}             # 상한 밖 제목 맞음 — 본문 묶음에 다시 서지 않게
    near = near._replace(rows=near.rows[:LIMIT])

    def lay(hits, words):
        # 지운 이슈와 팀으로 올려 봉한 옛 번호는 모집단(`tracker.title_rows`)에 없다 — 색인에만 남은 줄은 세우지 않는다
        skip = over | {_hit_issue(h) for h in hits if _hit_issue(h) not in info}
        rows = _paint(issue_rows(near, hits, words, ctx.chunks, skip), near, spans)
        n = len(near.rows)
        return rows[:n] + rows[n:n + LIMIT], len(rows) - n > LIMIT

    def early(got):
        ctx.partial[:] = lay(got, {})[0]
    early([])
    res, hits, error = _index_rows(ctx, ISSUE_KINDS, limit=ISSUE_HITS, body_k=ISSUE_BODY_K, on_hits=early)
    ctx.partial[:] = rows = lay(hits, {})[0]
    rows, cut = lay(hits, _state_words(rows, info))
    cut = cut or bool(over) or len(hits) >= ISSUE_HITS     # 색인은 `limit` 에서 자른 것을 스스로 말하지 않는다
    if cut and search.INDEX_CUT_NOTICE not in (error or ""):
        error = " · ".join(x for x in (error, search.INDEX_CUT_NOTICE) if x)
    if said:
        error = " · ".join(dict.fromkeys([said, *(error.split(" · ") if error else [])]))
    return rows, _index_asof(res, ISSUE_KINDS), error


# ── 화면 안 — 지금 목록의 이슈(이슈 #20646) ───────────────────────────────────────
#
# 이슈 목록에서 연 창의 요청(`here=issues`)에서만 돈다. 끝 줄을 누르면 친 글이 그 목록의 필터 칸에 그대로 들어가므로, 수가
# 어긋나지 않게 **목록이 거르는 대로** 찾는다 — 이슈 탭과 달리 초성·자판 변환(이름 색인)이 없고, 접두와 따옴표도 떼지 않은
# 글을 본다. 상태·리포트·날짜 거르기와 일부 낱말 층(`Near.part`)은 세지 않는다.
HERE_LISTS = frozenset({"issues"})
PAGE_TAB = "page"              # 화면의 「화면 안」 탭 — 서버 탭 표(`search.WINDOW_TABS`)에는 없고 `here` 만 띄운다
_HereAsk = collections.namedtuple("_HereAsk", "scope asked")     # 보는 저장소(범위 키, 전체면 None), 「내 요청」 칩


def _list_near(conn, q, ids):
    """이슈 목록이 그 글로 거르는 이슈 → `nearfind.Near`. 번호꼴 낱말이 섞였으면 목록은 그 번호가 처음 이슈인 일의 이슈를 모두
    거는데(`tracker._filter_sql`) `nearfind` 는 그 규칙을 모른다 — 빠진 것을 여기서 잇는다."""
    said = widefind.load_said(conn, q)
    near = nearfind.find(conn, q, said, ids=ids)
    if not any(tracker._FILTER_NUM.fullmatch(w) for w in q.split()):
        return near
    works = workspan.safe_index(conn, "searchstream._list_near")
    have, more = {r.iid for r in near.rows}, []
    for r in tracker.title_rows(conn, ids=ids):
        i, title = r["id"], r["title"] or ""
        if i in have or i not in works:
            continue
        first = workspan.brief_first(works[i])
        if tracker.filter_match(q, title, (i,), first, said.words_for([i])):
            line = said.line_for(q, [i], title, first)
            more.append(nearfind.NearRow(i, title, tracker.STATE_LABEL.get(r["state"], ""), 0 if line is None else 1, line))
    return near._replace(rows=tuple(sorted((*near.rows, *more), key=lambda r: (r.grade, -r.iid))))


def _here(ctx):
    q, note = ctx.query.raw, {"kind": "here", "n": 0}
    if jump.parse(q) or not widefind.said_words(q):
        return [], None, None, note                    # 번호만 친 글은 바로 가기 몫이다 — 맨숫자는 목록이 거르지만 띠는 세우지 않는다(설계 3절)
    ui.set_scope(ctx.here.scope, None)                 # 보는 저장소는 요청 스레드에만 심긴다 — 이 스레드에도 심어야 `_both_ids` 가 읽는다
    conn = _tracker_ro()
    try:
        chip = flow_view.read_asked(ctx.here.asked, conn)
        if chip is not None and not chip.ok:
            return [], None, flow_view.ASKED_OFF, note
        ids = flow_view._both_ids(conn, chip)
        info = {r["id"]: r for r in tracker.title_rows(conn, ids=ids)}
        if ctx.stop.is_set():                              # 다음 글쇠에 밀렸다(`_issue` 와 같다)
            return [], None, None
        near, spans, error = _title_literal(ctx, info) if ctx.buttons else (_list_near(conn, q, ids), {}, None)
    finally:
        conn.close()
    note["n"] = len(near.rows)
    near = near._replace(rows=near.rows[:LIMIT])
    words = _state_words(issue_rows(near, (), {}, ctx.chunks), info)
    return _paint(issue_rows(near, (), words, ctx.chunks), near, spans), None, error, note


# ── 문서(이슈 #2203, 문서 설계 6·10절) ─────────────────────────────────────────────
#
# 관제소 문서(원천 `docs`)와 매뉴얼(원천 `manual`)의 문서·절 행이다. 종류는 `doc:<묶음>` 이고 rowid 대역 하나를 같이
# 쓴다. 묶음마다 따로 묻는다 — 한 묶음(정본 절 수백)의 맞음이 다른 묶음의 후보를 덮지 않게(설계 10.3). 매뉴얼 행은
# 이 프로세스에 매뉴얼 제공자가 있을 때만 낸다(1회 실행이 남긴 행이 꺼진 콘솔에 새지 않게, 설계 10.2 5항).
BRAND_DROP = "brand:"
_BRAND_KEY = re.compile(r"^brand:[a-z0-9][a-z0-9_-]{0,39}$")


def _group_order(kind):
    g = kind[len(textindex.DOC_KIND_PREFIX):]
    return (searchrank.DOC_GROUPS.index(g), "") if g in searchrank.DOC_GROUPS else (len(searchrank.DOC_GROUPS), g)


def _doc_groups(kinds):
    """색인에 있는 문서 종류 → 묶음 키, 읽는 순서(`searchrank.DOC_GROUPS`, 나머지는 이름 순)."""
    return [k[len(textindex.DOC_KIND_PREFIX):] for k in sorted(kinds, key=_group_order)]


def _doc_row(ctx, h):
    meta = h.meta or {}
    group = h.kind[len(textindex.DOC_KIND_PREFIX):]
    n = meta.get("n") if isinstance(meta.get("n"), int) else None
    manual = h.kind == textindex.KIND_MANUAL
    return row(kind=h.kind, key=h.key, title=h.title, hl=_hl(h.title, ctx.chunks),
               loc=h.snip if h.grade >= 2 else None, tail=f"절 {n}" if n is not None else None, href=h.href,
               grade=h.grade, copies=h.copies, when=h.when or None,
               doc=doc_field(group, meta.get("word"), meta.get("doc"),
                             file=None if manual else (meta.get("file") or None), parent=meta.get("parent"), n=n,
                             brands=(meta.get("brands") or []) if manual else None))


def _doc_sections(ctx, head, secs, have):
    """문서 탭에서 제목이 맞은 안내서 문서 행 아래에 그 문서의 절을 모두 세운다(판단 기록 결정 24). 이미 맞은 절
    행은 그 행에 `of` 만 단다. 순서는 문서의 절 순서다."""
    meta, out = head["doc"], []
    file = meta["file"]
    for sec in secs if isinstance(secs, list) else ():
        if not (isinstance(sec, (list, tuple)) and len(sec) >= 2 and sec[1]):
            continue
        heading, anchor = str(sec[0] or ""), str(sec[1])
        parent = sec[2] if len(sec) > 2 else None
        key = f"{head['key']}#{anchor}"
        r = have.pop(key, None)
        if r is None:
            r = row(kind=head["kind"], key=key, title=heading, hl=_hl(heading, ctx.chunks),
                    href=docs_page.doc_href(file, anchor), grade=head["grade"],
                    doc=doc_field(meta["group"], meta["word"], meta["title"], file=file, parent=parent))
        r["doc"] = {**r["doc"], "of": head["key"]}
        out.append(r)
    return out


def _doc(ctx):
    """문서 행 — `(행, 기준 시각, 오류, note)`. 흐름은 계획 Task 5(`_doc` 흐름 ①~⑨)."""
    st = textindex.doc_state()
    manual = textindex.manual_on()
    kinds = tuple(k for k in st.kinds if manual or k != textindex.KIND_MANUAL)
    note = {"kind": "doc", "groups": _doc_groups(kinds), "brands": (st.note.get("brands") or []) if manual else []}
    if st.missing:
        return [], None, search.INDEX_MISSING_NOTICE, note
    if st.error:
        return [], None, f"{search.INDEX_ERROR_NOTICE} — {st.error}", note
    errors = []
    srcs = ("docs", "manual") if manual else ("docs",)
    building = {s for s in srcs if not st.asof.get(s)}
    failed = [s for s in srcs if s in building and st.failed.get(s)]
    if len(failed) < len(building):
        errors.append(DOC_BUILDING)
    errors += [DOC_FAILED.format(error=st.failed[s]) for s in failed]
    asof = None if building else min(st.asof[s] for s in srcs)
    doc_tab = ctx.tab == "doc"
    drop = ctx.drop if doc_tab else frozenset()
    ask = sorted((k for k in kinds if textindex.source_of(k) not in building
                  and k[len(textindex.DOC_KIND_PREFIX):] not in drop), key=_group_order)
    brands_off = {k[len(BRAND_DROP):] for k in drop if k.startswith(BRAND_DROP)}
    hits, cut = [], False
    if ctx.buttons and ask:
        # 훑기는 프로세스 하나다 — 묶음 몫은 훑는 쪽이 종류마다 상한을 걸어 지킨다
        def shown(found):
            return [h for h in found if not (h.kind == textindex.KIND_MANUAL and _brands_all_off(h, brands_off))]

        def early(got):
            ctx.partial[:] = _doc_pick(ctx, shown(got), doc_tab)[0]
        res = _scan(ctx, ask, LIMIT * len(ask), per_kind=LIMIT, on_hits=early)
        if res.missing:
            return [], None, search.INDEX_MISSING_NOTICE, note
        if res.error:
            errors.append(_scan_error(ctx, res.error))
        hits = shown(res.hits)
        cut = res.cut
        ask = []
    for kind in ask:
        if ctx.stop.is_set() or _clock() > ctx.deadline:
            cut = True                                   # 남은 묶음은 묻지 않는다
            break
        res = textindex.search(ctx.query.text, kinds=(kind,), limit=LIMIT, injected=False, exact=ctx.query.exact,
                               deadline=ctx.deadline, cancel=ctx.stop)
        if res.missing:
            return [], None, search.INDEX_MISSING_NOTICE, note
        if res.error:
            errors.append(f"{search.INDEX_ERROR_NOTICE} — {res.error}")
            continue
        got = list(res.hits)
        if kind == textindex.KIND_MANUAL and brands_off:
            # 색인 밖 거르기(계획 결정 6) — 걸러 낸 만큼 상한 밖의 행이 남았을 수 있다
            keep = [h for h in got if not _brands_all_off(h, brands_off)]
            if len(keep) < len(got) and (res.cut or len(got) >= LIMIT):
                cut = True
            got = keep
        cut = cut or res.cut
        hits += got
        ctx.partial[:] = _doc_pick(ctx, hits, doc_tab)[0]
    items, shared = _doc_pick(ctx, hits, doc_tab)
    cut = cut or shared
    if cut:
        errors.append(search.INDEX_CUT_NOTICE)
    ctx.partial[:] = items
    return items, asof, (" · ".join(dict.fromkeys(errors)) or None), note


def _doc_pick(ctx, hits, doc_tab):
    """조각에 실을 행 → `(행, 묶음 몫으로 잘랐나)`. 전체 탭은 `_doc_lay` 가 이미 `DOC_ALL_MAX` 로 자른다."""
    rows = _doc_lay(ctx, hits, doc_tab)
    return _doc_share(rows, LIMIT) if doc_tab else (rows, False)


def _doc_share(rows, budget):
    """문서 탭 조각의 행 몫을 묶음끼리 나눈다 → `(고른 행, 잘렸나)`. 조각은 `_line` 이 `LIMIT` 에서 자르는데, 묶음을
    순위 순으로 이어 붙인 채 자르면 앞 묶음이 다 먹고 뒤 묶음은 0이 된다(실측 「로그」: 103행 → 50, 감사 기록 0).
    맞음이 있는 묶음마다 차례로 한 줄씩 받고(묶음 안은 지금 순서), 다 못 쓴 몫은 남은 묶음이 이어 받는다. 펼친 절
    (`doc.of`)은 제 문서와 같은 묶음 몫이다. 고른 행은 들어온 순서 그대로 둔다 — 묶음마다 앞쪽만 고르므로 절은 제
    문서 행 바로 뒤에 남는다."""
    if len(rows) <= budget:
        return rows, False
    lanes = {}
    for i, r in enumerate(rows):
        lanes.setdefault(r["kind"], []).append(i)
    queues = [lanes[k] for k in sorted(lanes, key=_group_order)]
    picked, depth = set(), 0
    while len(picked) < budget:
        took = False
        for q in queues:
            if depth < len(q) and len(picked) < budget:
                picked.add(q[depth])
                took = True
        if not took:
            break
        depth += 1
    return [r for i, r in enumerate(rows) if i in picked], True


def _brands_all_off(h, off):
    keys = {str(b.get("key")) for b in ((h.meta or {}).get("brands") or []) if isinstance(b, dict)}
    return bool(keys) and keys <= off


def _doc_lay(ctx, hits, doc_tab):
    """맞음을 (등급, 묶음 자리, 순위)로 줄 세워 행으로 — 전체 탭은 앞 `DOC_ALL_MAX` 행만, 문서 탭은 제목이 맞은
    안내서 문서 행 아래에 절을 펼친다. 조각은 `_line` 이 `LIMIT` 에서 자르므로 절 행은 제 문서 행 바로 뒤에 둔다."""
    hits = sorted(hits, key=lambda h: (h.grade, _group_order(h.kind), h.rank))
    if not doc_tab:
        return [_doc_row(ctx, h) for h in hits[:DOC_ALL_MAX]]
    rows = [_doc_row(ctx, h) for h in hits]
    heads = {r["key"]: (r, h) for r, h in zip(rows, hits)
             if r["kind"] == textindex.doc_kind(docs_page.GUIDE_KEY) and r["doc"]["n"] is not None
             and r["grade"] <= 1 and r["doc"]["file"]}
    if not heads:
        return rows
    kids = {}
    for key, (r, h) in heads.items():
        have = {x["key"]: x for x in rows if x["key"].startswith(key + "#")}
        kids[key] = _doc_sections(ctx, r, (h.meta or {}).get("secs"), have)
    taken = {k["key"] for ks in kids.values() for k in ks}
    out = []
    for r in rows:
        if r["key"] in taken:
            continue
        out.append(r)
        out += kids.get(r["key"], [])
    return out


# 대화 행의 세션 행(이름·링크) 기억(계획 결정 이력 34). 타자가 이어지는 동안 같은 세션을 다시 묻지 않는다. 읽기는 하위
# 에이전트 합이 없는 `sessionref.names_by_id` 다 — 합까지 세는 `by_id` 는 세션이 쌓이면서 10ms 에서 58ms 가 되어, 처음
# 치는 말마다 마감 30ms 를 넘겼다(이슈 #20443). 세션 이름이 바뀌면 이만큼 늦게 보인다. 제공자가 바뀌면(시험의 대역) 따로 센다.
SESSION_MEMO_SEC = 60
_SESSION_MEMO = {}               # (제공자, sid) → (만료 시각, 행 또는 None)
_SESSION_LOCK = threading.Lock()
_memo_clock = time.monotonic


def _session_rows(provider, sids):
    owner = getattr(provider, "_provider", provider)   # 객체 그대로 — id() 는 GC 뒤 다시 쓰여 대역끼리 섞인다
    now = _memo_clock()
    got, miss = {}, []
    with _SESSION_LOCK:
        for sid in sids:
            hit = _SESSION_MEMO.get((owner, sid))
            if hit is not None and hit[0] > now:
                if hit[1] is not None:
                    got[sid] = hit[1]
            else:
                miss.append(sid)
    if miss:
        fresh = sessionref.names_by_id(miss)
        with _SESSION_LOCK:
            if len(_SESSION_MEMO) > 5000:
                _SESSION_MEMO.clear()
            for sid in miss:
                _SESSION_MEMO[(owner, sid)] = (now + SESSION_MEMO_SEC, fresh.get(sid))
        got.update({sid: row for sid, row in fresh.items() if sid in miss})
    return got


def _talk(ctx):
    kinds = (textindex.KIND_TALK,)
    provider = sessionref.get()

    def lay(found, known):
        items = []
        for h in found:
            sid = str(h.meta.get("sid") or "")
            meta = known.get(sid)
            bits = [(provider.label(meta) if meta else "") or sid[:8]]
            if h.copies > 1:
                bits.append(f"같은 글 {h.copies}개 세션")
            items.append(row(kind="talk", key=h.key, title=h.title, hl=_hl(h.title, ctx.chunks), loc=h.snip,
                             tail=" · ".join(b for b in bits if b) or None,
                             href=provider.href(sid) if meta else "", grade=h.grade, copies=h.copies,
                             when=h.when or None))
        return items

    def early(got):
        ctx.partial[:] = lay(got, {})
    res, hits, error = _index_rows(ctx, kinds, on_hits=early)
    sids = sorted({str(h.meta.get("sid") or "") for h in hits} - {""})
    # 찾은 행을 이름보다 먼저 올린다 — 이름을 읽는 동안 행이 sid 앞자리로 먼저 나간다(이슈 #20443)
    ctx.partial[:] = lay(hits, {})
    items = lay(hits, _session_rows(provider, sids) if sids else {})
    return items, _index_asof(res, kinds), error


PLAIN = {"regex": False, "word": False, "case": "i"}      # 단추 없이 글자 그대로 — 대소문자는 안 가린다


def _session(ctx):
    provider = sessionref.get()
    buttons = ctx.buttons
    # 정규식이면 이름은 안 찾는다 — 세션 전체 목록을 주는 길이 없다(대화 글은 `_talk` 이 찾는다)
    found = [] if buttons and buttons["regex"] else provider.search(ctx.query.text)
    found = [(sid, r) for r in found if (sid := str(r.get("session_id") or ""))]
    titles = [provider.label(r) or sid[:8] for sid, r in found]
    spans = None
    if (buttons or ctx.query.exact) and found:          # 제공자는 낱말로 찾는다 — 정확히 `"…"` 도 이름에 글자 그대로 든 것만 남긴다
        spans = dict(linegrep.match(titles, ctx.literal, buttons or PLAIN, cancel=ctx.stop, exact=ctx.query.exact)[0])
    items = []
    for n, (sid, r) in enumerate(found):
        if spans is not None and n not in spans:
            continue
        title = titles[n]
        items.append(row(kind="session", key=f"session:{sid}", title=title,
                         hl=_hl(title, ctx.chunks) if spans is None else [list(s) for s in spans[n]],
                         href=provider.href(sid), when=str(r.get("last_activity_at") or "") or None))
        ctx.partial.append(items[-1])
        if len(items) >= LIMIT:
            break
    return items, provider.index_seen() or None, None


def _code(ctx):
    src = ctx.shared.code_source()
    if src is None:
        return [], None, NO_EDGE
    if src.text_root is None:
        return [], None, search._NO_LATEST
    head = src.text_head()
    ref = head if head and head != src.sha else None
    base = ref or src.spec["base"]
    o = ctx.opts or {}
    errs = []
    # 애너테이션 꼴(`@Scheduled`)은 접두 `@` 를 되붙여 찾는다 — 파서가 화면 이름 갈래 몫으로 뗐다(이슈 #1435 D5)
    q = "@" + ctx.literal if ctx.query.anno else ctx.literal
    # 0줄이면 끝 문장부호를 떼고, 그래도 0줄이면 낱말이 모두 든 줄로 다시 찾는다(이슈 #1720 ①) — 찾은 말(`hq`)이 None 이면
    # 낱말 줄이다. 그 줄은 질의가 글자 그대로 없으니 `q=` 를 싣지 않는다(코드 화면이 줄 전체를 고른다)
    hits, hq, note = search.code_grep(src.text_root, q, LIMIT, head, partial=True, err=errs,
                                      exact=ctx.query.exact, **o)
    loose = hq is None
    # 코드 화면으로 손잡이를 그대로 넘긴다 — 빠지면 연 화면의 강조가 창과 다른 말을 찾는다(`search._continue_link` 와 같은 논거)
    # 경로 칸은 rg glob 으로 읽은 꼴로 넘긴다 — 코드 화면의 좁힘 칸은 rg glob 그대로 읽는다(`codecache.path_globs`, 이슈 #1720)
    scope = codecache.path_scope(o.get("globs"))
    extra = {"mode": "re" if o.get("regex") else "", "g": ",".join(scope.globs) if scope else "",
             "c": o.get("case") if o.get("case") in ("s", "i") else "", "w": "1" if o.get("word") else ""}
    items = []
    for p, n, t, spans in hits:
        title = f"{search._path_tail(p)}:{n}"
        items.append(row(kind="code", key=f"c:{p}:{n}", title=title, loc=codecache.snippet(t, spans)[0],
                         tail=p, href=codeview.url("edge", base, "blob", p, q=hq or "", **extra) + f"#L{n}",
                         ref=ref, line=n, stale=False, loose=loose or None,
                         # 낱말 줄은 등급 1 — 한 줄에 낱말이 다 든 것이라 본문 색인의 등급 2(본문 어딘가에 다 든)보다
                         # 촘촘하다. 등급이 없으면(9) 본문 묶음 끝에 깔려 「더 보기」 뒤로 숨는다(이슈 #1720 ①)
                         grade=LOOSE_GRADE if loose else None,
                         # 정확히 맞은 줄은 그 자체로 구다 — 정규식이면 질의가 글자가 아니라 구를 따지지 않는다
                         phrase=bool(ctx.phrase) and not loose and not o.get("regex")))
        ctx.partial.append(items[-1])
    return items, head, (errs[0] if errs else None), note


def _branch(ctx):
    """브랜치·워크트리 변경분(이슈 #1722 D7) — 목록에 걸린 슬롯을 한 번의 rg 로 훑어 같은 (저장소 경로, 줄 글자)를 한
    행으로 접고 자리 목록(`places`, 대표가 맨 앞)을 단다. 접기는 행 상한(`LIMIT`)으로 자르기 **전에** 한다 — 찾기의
    상한은 저장소 경로 수다. develop 코드 갈래(`_code`)와 따로 돈다. git 을 부르지 않는다(목록·원천 상태·rg 만).

    본문을 안 찾는 탭(파일 탭, 또는 전체 탭에서 본문을 끔)은 rg 없이 `note` 만 낸다 — 안 본 곳 행(시안 B14)의 재료.
    목록이 아직 없으면(`building`) 행 없이 `note` 만이다. 기준 시각(`asof`)은 목록의 `built` 다."""
    if "body" not in ctx.tabs:
        st = branchsearch.state()
        return [], st.manifest.built if st.manifest else None, None, branchsearch.note(st)
    st, lines, hq, retry, err = branchsearch.find(ctx.literal, limit=LIMIT, opts=ctx.opts,
                                                  exact=ctx.query.exact, anno=ctx.query.anno)
    loose = hq is None
    o = ctx.opts or {}
    items = []
    for L in lines:
        p0 = L.places[0]
        items.append(row(kind="branch", key=branchsearch.line_key(L.path, L.text),
                         title=f"{search._path_tail(L.path)}:{p0['line']}", loc=codecache.snippet(L.text, L.spans)[0],
                         tail=L.path, href=p0["href"], line=p0["line"], when=p0["when"], stale=False,
                         loose=loose or None, grade=LOOSE_GRADE if loose else None,
                         phrase=bool(ctx.phrase) and not loose and not o.get("regex"), places=L.places))
        ctx.partial.append(items[-1])
    return items, st.manifest.built if st.manifest else None, err, branchsearch.note(st, retry)


# 기여자 표(계획 결정 9, #1409 계획 결정 5) — 순서는 화면이 기대하는 빠른 순이지만 실행은 한꺼번에다. 수는 먼저 보내는 때(ms,
# `soft_ms`)다 — 이때까지 안 끝났으면 모은 것부터 한 번 낸다. 멈추는 때가 아니다(`STOP_SEC`).
# 2단계에서 `name`(이름 색인, 20ms)이 1단계의 `file`(20)·`symbol`(90 — 1단계 결정 이력 32 의 옛 심볼 파일 훑기)을
# 대신한다. `branch`(이슈 #1722 D7)는 코드 갈래와 같은 때이고 빠른 줄(`FIRST`)에 넣지 않는다. `doc`(관제소 문서·매뉴얼,
# 이슈 #2203)은 본문 색인을 묶음마다 따로 묻는다 — `text` 와 같은 때다.
# 본문 색인을 읽는 셋(text·doc·talk)의 때. 마감이던 때 30ms 였는데(계획 결정 9) 색인이 3.4GB 로 자라 혼자 돌아도 text 가 p95 46ms,
# 최대 60ms 라 사람이 친 말의 28%에서 행이 빠졌다. 100ms 면 3~5% 이고 목록 완성 p95 는 180ms 다(이슈 #20443 실측, 2026-12-15).
# `list`(화면 목록, 이슈 #20485)는 메모리의 표 하나를 훑는다.
# 먼저 온 조각은 먼저 그려지므로 이 값이 첫 행을 늦추지 않는다. 다시 재는 법은 `tests/live/search_bench.py http`.
INDEX_MS = 100
CONTRIBUTORS = (
    Contributor("jump", 50, _jump),
    Contributor("name", 20, _name),
    Contributor("list", 20, _list),
    Contributor("text", INDEX_MS, _text),
    Contributor("issue", INDEX_MS, _issue),
    Contributor("here", INDEX_MS, _here),
    Contributor("doc", INDEX_MS, _doc),
    Contributor("talk", INDEX_MS, _talk),
    Contributor("session", 150, _session),
    Contributor("code", 250, _code),
    Contributor("branch", 250, _branch),
)


# 빠른 줄(계획 결정 이력 34). 기여자는 한 프로세스의 GIL 을 나눠 쓴다 — 「한꺼번에 시작」 은 CPU 를 고르게 나누는
# 경주라, 무거운 갈래와 함께 돌면 text·talk(CPU 7·16ms)가 30ms 를 넘겼다(실측 85%, 옛 심볼 훑기 시절).
# 이 줄을 먼저 띄우고, 나머지(세션·코드 — 150~250ms)는 이 줄이 다 끝나거나 `FIRST_WAIT_MS` 가 지나면
# 띄운다. 먼저 보내는 때와 상한은 모두 요청 시작 기준이다. 대화가 1초 걸려도 나머지는 `FIRST_WAIT_MS` 뒤에 돈다(B5).
# `here` 도 나머지다 — 제목 전부와 저장소 판정을 읽는 CPU 일이라 첫 행과 다투지 않게 한다.
FIRST = frozenset({"jump", "name", "list", "text", "issue", "doc", "talk"})
FIRST_WAIT_MS = 30
# 빠른 줄 안의 머리(#1409 결정 이력 52, 설계 4.5 「0층 → jump → Name(20ms) → Text(30ms)」 순서). 이름 기여자는 때가 20ms 로
# 가장 짧은데 text·talk 과 한꺼번에 뜨면 GIL 을 넷이 나눠 혼자 돌 때 5~10ms 인 일이 20ms 를 넘겼다(사본 콘솔 230종 타이핑
# 재생에서 이름 조각 2.9% 가 넘겼다). 머리(jump·name)를 먼저 띄우고, 빠른 줄의 나머지(text·talk)는 머리가 다 끝나거나
# `HEAD_WAIT_MS` 가 지나면 띄운다. 그렇게 늦게 뜬 갈래의 때와 상한은 제가 뜬 때부터 센다 — 머리를 기다린 만큼 깎이지 않는다.
HEAD = frozenset({"jump", "name"})
HEAD_WAIT_MS = 12


def contributors():
    """등록하는 기여자."""
    return list(CONTRIBUTORS)


# 새 창의 탭(`search.WINDOW_TABS`) → 기여자. 전체 탭은 번호 바로 가기(jump)를 늘 더한다 — `#12` 는 접두가 이름 갈래를
# 고르지만 이슈 번호이기도 하다. 이슈 탭도 같은 까닭으로 더한다. 기록 탭은 이름 색인과 본문 색인의 이슈 아닌 기록, 본문
# 탭은 코드 본문이다(이슈 #20646). 전체 탭의 이슈·관제소 기록 본문은 이름·본문 색인이 낸다(`_ALL_CONTRIB`). 브랜치 기여자는 본문 탭에서 줄을 찾고, 파일 탭에서는 줄 없이
# 안 본 곳(`note`)만 낸다(이슈 #1722 D10).
_TAB_CONTRIB = {"issue": {"issue"}, "file": {"name", "branch"}, "name": {"name"}, "rec": {"name", "text"},
                "act": {"name", "list"}, "body": {"code", "branch"}, "talk": {"talk", "session"},
                "doc": {"name", "doc"}}       # 문서 제목은 이름 색인, 문서·절 행은 본문 색인(이슈 #2203)
_ALL_CONTRIB = {**_TAB_CONTRIB, "issue": {"name", "text"}, "body": {"text", "code", "branch"}}


# ── 창의 거르기 칸과 본문 손잡이(이슈 #1449) ────────────────────────────────────────
#
# 거르기는 서버가 한다 — 화면이 상위 `LIMIT` 행 안에서 숨기면 그 아래의 맞는 행이 오지 않는다(접두 글자와 같은
# 논거, #1409 결정 이력 59). 창은 끈 칸 열쇠를 `x=` 에 쉼표로 싣고, 서버는 그 탭이 아는 열쇠만 읽는다.
DROP_KEYS = {
    "all": ("issue", "file", "name", "body", "rec", "doc", "talk", "act", "branch"),   # 전체 탭 — 섞을 종류(IntelliJ 전체 탭 깔때기)
    "name": ("type", "method", "func", "screen", "table", "config"),
    "file": ("edge", "claude-home", "watchdog", "place", "branch"),
    "rec": ("report", "project", "plugin"),
    # 문서 탭 — 묶음(`docs/index.toml` 의 키와 「분류 안 됨」). 매뉴얼 브랜드는 `brand:<키>` 로 따로 받는다(`parse_drop`)
    "doc": ("guide", "manual", "ops", "canon", "record", "unsorted"),
}
NAME_KEYS = {"type": {"T"}, "method": {"M"}, "func": {"F", "D"}, "screen": {"S", "screen"},
             "table": {"table"}, "config": {"config"}}
# `watchdog` 칸은 관제소 저장소가 따로 서는 때(이슈 #2294 판 A)의 파일 갈래다 — 없는 동안은 걸러 낼 것도 없다.
# 「브랜치·워크트리」(이슈 #1722 D8) — 이름 항목 갈래 `edge-changes` 는 「저장소 밖 자리」가 아니라 이 열쇠로 거른다.
FILE_REPO_SUB = {"edge": "edge", "claude-home": "claude", "watchdog": "watchdog", "branch": branchsearch.BRANCH_SUB}


def parse_drop(tab, raw):
    """`x=` 값 → 그 탭이 아는 끈 칸 열쇠 집합. 모르는 열쇠·다른 탭의 열쇠는 버린다. 문서 탭은 매뉴얼 브랜드
    `brand:<키>` 도 받는다(브랜드 목록은 색인의 매뉴얼 note 가 정해 열쇠 표에 없다)."""
    tab = search.window_tab(tab)
    known = DROP_KEYS.get(tab, ())
    return frozenset(k for k in str(raw or "").split(",")
                     if k in known or (tab == "doc" and _BRAND_KEY.match(k)))


def parse_opts(q):
    """본문 손잡이(`c`·`w`·`g`·`mode`) → `_grep_latest` 인자. 하나도 안 왔으면 None(옛 기본 — 대소문자 자동).
    이름과 파싱은 `/code`·옛 본문 탭과 같다(`search.code_opts`)."""
    if not any(q.get(k) for k in ("c", "w", "g", "mode")):
        return None
    return search.code_opts(q)


def opts_on(opts):
    """대소문자·낱말 단위·정규식 단추가 하나라도 켜졌나 — 대소문자 「무시」는 끈 상태다(색인도 대소문자를 안 가린다). 경로
    칸(`globs`)은 단추가 아니다."""
    return bool(opts) and bool(opts["regex"] or opts["word"] or opts["case"] == "s")


# 경로가 켜지면 찾지 않는 것(이슈 #1720 시안 D4) — 경로가 없는 종류다. 이슈 탭, 기록 탭(리포트·프로젝트·회의록·메모)과
# 대화 탭은 통째로, 전체 탭의 관제소 기록 본문(본문 색인)도. 문서 탭과 문서 기여자도(문서는 저장소 경로가 없다 — 이슈
# #2203). 번호·주소 바로 가기와 동작은 늘 남는다.
SCOPE_OFF_TABS = frozenset({"issue", "rec", "talk", "doc"})
SCOPE_OFF_CONTRIB = frozenset({"text", "issue", "talk", "session", "doc"})


def eff_tabs(query, tab, drop=frozenset(), scope=None, buttons=False):
    """접두·탭이 고른 새 창의 탭 집합에서 전체 탭 거르기가 끈 종류를 뺀 것. 경로가 켜졌으면 경로 없는 탭도 뺀다. 단추가
    켜졌으면 동작·화면 목록(`act`)을 뺀다 — 메뉴를 고르는 줄이라 단추가 닿지 않는다."""
    tabs = search.stream_tabs(query, tab)
    tabs = tabs - drop if search.window_tab(tab) == "all" else tabs
    tabs = tabs - {"act"} if buttons else tabs
    return tabs - SCOPE_OFF_TABS if scope else tabs


def select(query, tab, drop=frozenset(), scope=None, buttons=False):
    """접두·탭이 고른 기여자 이름 집합. 갈래 고르기는 `search.stream_tabs` 한 곳이다. 옛 탭 이름은 새 이름으로 읽는다.
    전체 탭에서 끈 종류(`drop`)의 기여자는 띄우지 않는다. 경로(`scope`)가 켜졌으면 경로 없는 기여자를 띄우지 않는다
    (동작 탭은 경로와 무관하다)."""
    tab = search.window_tab(tab)
    if tab == "act":
        scope = None
    out = set()
    for slug in eff_tabs(query, tab, drop, scope, buttons and tab != "act"):
        out |= (_ALL_CONTRIB if tab == "all" else _TAB_CONTRIB).get(slug, set())
    if tab in ("all", "issue"):
        out.add("jump")
    if query.anno:
        # 애너테이션 꼴의 본문은 코드 본문만 — 본문 색인(관제소 기록)은 `@` 를 뗀 낱말로 찾아 소음이다(이슈 #1435 D5)
        out.discard("text")
    if query.exact:
        out.discard("name")           # 정확히 「"…"」 는 본문만 — 문서 탭에서도 이름 색인은 묻지 않는다(이슈 #2203)
    if scope:
        out -= SCOPE_OFF_CONTRIB
    if "branch" in drop:
        out.discard("branch")         # 거르기 「브랜치·워크트리」 — 줄도 안 본 곳도 뺀다(이슈 #1722 D10)
    return out


# ── 흘려보내기 ─────────────────────────────────────────────────────────────────

_clock = time.monotonic
# 발췌가 소스 줄인 갈래 — 도메인으로 연 화면에서도 주소를 쓴 대로 보인다. 행의 링크는 관제소 안 경로라 바꿀 주소가 없다
CODE_CONTRIB = frozenset({"code", "branch"})


def _line(name, gen, asof, error, items, marks=None, note=None, phrase=None, done=True):
    """조각 한 줄. 행은 `LIMIT` 에서 자른다 — 끝나기 전에 내는 `ctx.partial` 은 갈래 여럿(심볼)이 쌓아
    상한을 넘을 수 있어, 모든 조각이 지나는 이 자리 한 곳에서 막는다. `marks` 는 질의 시작 때 읽은
    (키 → mru, 키 → picked) — 행의 두 칸을 키로 채운다.

    `phrase` 는 구 비교 꼴(`searchq.phrase`, 이슈 #1720 ②)이다. 행이 스스로 정하지 않았으면(코드 갈래만 정한다) 이름과
    발췌(`loc`)에 구가 글자 그대로 드는지로 `phrase` 칸을 채운다 — 본문 색인 행의 발췌는 구가 든 자리를 먼저 짚는다
    (`textindex._with_snippets`). 따로 읽는 것은 없다. 바로 가기 행은 따지지 않는다."""
    mru, picked = marks or ({}, {})
    rows = []
    for it in items[:LIMIT * 2 if name == "issue" else LIMIT]:      # 이슈는 제목·본문 두 무리가 저마다 `LIMIT` 이다(`_issue`)
        r = {k: it.get(k) for k in ROW_KEYS}
        r["mru"], r["picked"] = mru.get(r["key"], 0.0), picked.get(r["key"], 0)
        if r["phrase"] is None and phrase and name != "jump":
            r["phrase"] = searchq.has_phrase(r["title"], phrase) or searchq.has_phrase(r["loc"], phrase)
        rows.append(r)
    chunk = {"contrib": name, "gen": gen, "asof": asof, "done": done, "error": error, "note": note, "items": rows}
    text = json.dumps(chunk, ensure_ascii=False, separators=(",", ":"), default=str)
    if name in CODE_CONTRIB:
        text = config.json_as_written(text)
    return (text + "\n").encode("utf-8")


def _run(c, ctx, out):
    """기여자 하나 — 자기 스레드에서, 자기 표식을 검색 모듈의 취소 표식으로 물려받아 돈다."""
    try:
        got = search.run_cancellable(ctx.stop, c.fn, ctx)
        items, asof, error = got[:3]
        note = got[3] if len(got) > 3 else None
        items = list(items or [])
    except BaseException as e:                                  # noqa: BLE001 — 그 기여자 조각의 error 다
        items, asof, error, note = list(ctx.partial), None, f"{type(e).__name__}: {e}", None
    if ctx.timed_out or _clock() >= ctx.deadline:              # 색인은 상한을 스스로 보고 먼저 멈춘다
        error = STOP_ERROR if not error else f"{STOP_ERROR} · {error}"
    ctx.finished = True
    out.put((c.name, items, asof, error, note))


def _hard_error(c):
    """기여자가 상한+틈 안에 돌아오지 못했을 때 부르는 쪽이 대신 내는 오류. 이름 기여자가 색인을 내걸기 전이면
    「짓는 중」도 싣는다 — 기동 직후 색인기가 짓는 동안 기여자 스레드가 GIL 을 못 얻어 틈을 넘기면, 상한 글만으로는
    화면이 「이름 색인을 아직 못 봤다」 를 모른다(결정 21, #1409 결정 이력 52)."""
    if c.name == "name" and nameindex.current() is None:
        return f"{STOP_ERROR} · {NAME_BUILDING}"
    return STOP_ERROR


# ── 경로 칸(이슈 #1720 후보 2·3, 시안 D7·D8·D30) ───────────────────────────────────
#
# 경로가 켜진 요청은 맨 앞에 조각 하나(`contrib: "path"`)를 더 낸다 — 행은 없고 `note` 가 `{"kind": "path", "text", "files"}`
# 다. `files` 는 경로가 맞는 파일 수(이름 색인의 파일 행에서 센다, 「사본까지」면 사본도 — 색인이 아직 없으면 None)로 화면의
# 알림 줄(D8)과 빈 화면 둘(D7 가·나)이 읽는다. 경로 말을 못 읽으면 그 조각의 `error` 가 D30 글이다. 서버가 파일 수 0 이나
# 오류를 먼저 알면 검색어는 찾지 않는다(D7 가 — 바로 가기만 남는다).
PATH_CONTRIB = "path"
END_CONTRIB = "end"            # 다 냈다는 마지막 조각(행 없음). 응답 끝이 연결 닫힘이라, 이것 없이 닫히면 화면은 끊긴 것으로 읽는다


def path_note(scope, inc=False):
    """경로 범위 → (조각 note, 기준 시각)."""
    ix = nameindex.current()
    files = None
    if ix is not None and not scope.error:
        files = ix.scope_files(scope, inc)
    return {"kind": "path", "text": scope.text, "files": files}, (ix.asof if ix is not None else None)


def key_path(key, ix=None):
    """행 키 → 저장소·자리 안 상대 경로(경로 없는 키면 None). 이름 색인에 그 항목이 있으면 그 항목의 경로(DB 테이블·설정
    키처럼 키에 경로가 없는 것도), 없으면 키 꼴(`f:저장소:경로`·`x:자리:경로`·`s:저장소:경로:줄:이름`·`c:경로:줄`)에서 읽는다."""
    key = str(key or "")
    it = ix.item(key) if ix is not None else None
    if it is not None:
        return nameindex.scope_path(it)
    head, _, rest = key.partition(":")
    if head in ("f", "x"):
        return rest.partition(":")[2] or None
    if head == "s":
        return rest.partition(":")[2].rsplit(":", 2)[0] or None
    if head == "c":
        return rest.rsplit(":", 1)[0] or None
    return None


def recent_in_scope(user_id, scope):
    """빈 질의 + 경로(시안 D21) — 그 사람이 최근 연 것 가운데 경로 안의 것의 키(창의 0층 최근 목록을 이것으로 거른다)."""
    ix = nameindex.current()
    try:
        rows = searchrecent.recent(user_id, RECENT_SCAN)
    except Exception:                                            # noqa: BLE001 — 못 읽으면 경로 안 최근은 없다
        return []
    out = []
    for r in rows:
        p = key_path(r.get("key"), ix)
        if p is not None and scope.match(p):
            out.append(r["key"])
    return out


RECENT_SCAN = 50               # 0층 최근 목록과 같은 수(`palette.LAYER0_RECENT`)


def _parse_gen(gen):
    try:
        return int(gen)
    except (TypeError, ValueError):
        return None


def response(q, tab="all", *, gen=None, cancel=None, injected=False, cid=None, inc=False, drop="", opts=None, here="", asked=False):
    """`/search/stream` 의 본문 생성기(바이트 줄). 빈 질의면 아무것도 내지 않는다(빈 질의의 최근 목록은
    화면이 0층으로 그린다). 기여자는 생성기를 처음 돌릴 때 띄운다 — 헤더를 보내기 전에 끝난 요청은 아무것도
    띄우지 않는다. `tab` 은 새 창의 이름(`search.WINDOW_TABS`)이고 옛 이름은 새 이름으로 읽는다. `cid` 는 이름
    기여자의 점진 좁히기 메모 열쇠, `inc` 는 「사본까지」(UX 결정 8), `drop` 은 끈 거르기 칸(`x=`), `opts` 는 본문
    손잡이(`parse_opts`, 이슈 #1449). `here` 는 창을 연 목록(`HERE_LISTS`, 모르는 값은 없는 것과 같다), `asked` 는 그 목록의 「내 요청」
    칩이다(이슈 #20646). 보는 저장소는 여기서 읽는다 — 요청 스레드 지역 값이라 기여자 스레드에서는 안 보인다. `tab=page` 는 `here`
    만 띄운다. 이슈에는 경로가 없어 경로 칸이 켜진 다른 탭에서는 `here` 도 띄우지 않는다."""
    query = searchq.parse(q)
    page = tab == PAGE_TAB
    here = _HereAsk(ui.shown_scope(), bool(asked)) if here in HERE_LISTS else None
    tab = search.window_tab(tab)
    drop = parse_drop(tab, drop) if isinstance(drop, str) else frozenset(drop or ())
    scope = codecache.path_scope((opts or {}).get("globs")) if tab != "act" and not page else None
    picked = []
    if (query.text or "").strip():
        want = set() if page else select(query, tab, drop, scope, opts_on(opts))
        if here is not None and scope is None:
            want.add("here")
        picked = [c for c in contributors() if c.name in want]
    path_head = None
    if scope is not None:
        note, asof = path_note(scope, bool(inc))
        if not (query.text or "").strip() and not scope.error:
            note["recent"] = recent_in_scope(auth.acting_user(), scope)
        path_head = (asof, scope.error, note)
        if scope.error or note["files"] == 0:
            picked = [c for c in picked if c.name == "jump"]     # 검색어는 찾지 않는다(D7 가) — 바로 가기는 늘 남는다
    return _stream(query, tab, picked, _parse_gen(gen), cancel or threading.Event(), bool(injected),
                   auth.acting_user(), cid=(str(cid)[:64] or None) if cid else None, inc=bool(inc),
                   drop=drop, opts=opts, path_head=path_head, here=here)


def _stream(query, tab, picked, gen, cancel, injected, user_id=None, *, cid=None, inc=False, drop=frozenset(),
            opts=None, path_head=None, here=None):
    out = queue.Queue()
    shared = _Shared()
    pending = {}
    try:
        t0 = _clock()
        if path_head is not None:
            yield _line(PATH_CONTRIB, gen, path_head[0], path_head[1], [], note=path_head[2])

        def launch(c, base=t0):
            ctx = _Ctx(query, tab, injected, shared, base + STOP_SEC, cid=cid, inc=inc, drop=drop, opts=opts, here=here)
            ctx.soft = base + c.soft_ms / 1000
            pending[c.name] = (c, ctx)
            cv = contextvars.copy_context()
            threading.Thread(target=cv.run, args=(_run, c, ctx, out), name=f"search-{c.name}",
                             daemon=True).start()

        # 빠른 줄 먼저 — 나머지는 빠른 줄이 다 끝나거나 `FIRST_WAIT_MS` 가 지나면 띄운다(GIL 을 나눠 쓴다)
        first = [c for c in picked if c.name in FIRST]
        waiting = [c for c in picked if c.name not in FIRST]
        head = [c for c in first if c.name in HEAD]
        behind = [c for c in first if c.name not in HEAD] if head else []
        head_gate = t0 + HEAD_WAIT_MS / 1000
        gate = t0 + FIRST_WAIT_MS / 1000
        for c in (head or first):
            launch(c)
        # 그 사람의 최근 연 것·고른 횟수는 질의를 시작할 때 한 번만 읽는다(UX 결정 59 — 연 직후 목록이 안 섞인다).
        # 빠른 줄을 띄운 뒤에 읽는다 — 읽는 동안 기여자들은 이미 돈다.
        marks = searchrecent.query_marks(user_id, query.text or "") if picked else None
        beat = t0
        while pending or waiting or behind:
            if cancel.is_set():
                return
            now = _clock()
            if behind and (now >= head_gate or not any(c.name in pending for c in head)):
                for c in behind:
                    launch(c, now)
                behind = []
                gate = max(gate, now + FIRST_WAIT_MS / 1000 - (head_gate - t0))
            if waiting and not behind and (now >= gate or not any(c.name in pending for c in first)):
                for c in waiting:
                    launch(c)
                waiting = []
            for name, (c, ctx) in list(pending.items()):
                if now >= ctx.soft:
                    early = [] if ctx.finished else list(ctx.partial)     # 이미 끝났으면 끝 조각 하나면 된다
                    if len(early) > ctx.sent:       # 모은 것부터(아직 없으면 생기는 대로) — 뒤 조각이 통째로 갈음한다
                        ctx.sent, ctx.soft = len(early), now + MORE_SEC
                        yield _line(name, gen, None, None, early, marks, phrase=ctx.phrase, done=False)
                        if cancel.is_set():
                            return
                        beat = _clock()
                if not ctx.stop.is_set() and now >= ctx.deadline:
                    ctx.timed_out = True
                    ctx.stop.set()
                    # 틈은 표식을 세운 때부터 잰다 — 상한 시각부터 재면 이 고리가 늦게 깬 바퀴에는 세우자마자 자른다(이슈 #20670)
                    ctx.cut = now + GRACE_MS / 1000
                if ctx.cut is not None and now >= ctx.cut:
                    pending.pop(name)
                    yield _line(name, gen, None, _hard_error(c), list(ctx.partial), marks, phrase=ctx.phrase)
                    if cancel.is_set():
                        return
            if pending and _clock() - beat >= BEAT_SEC:
                yield b"\n"                          # 끊긴 연결은 써 봐야 안다
                beat = _clock()
            if not pending:
                continue
            wake = beat + BEAT_SEC
            for _c, ctx in pending.values():
                wake = min(wake, ctx.deadline if ctx.cut is None else ctx.cut)
                if now < ctx.soft:                   # 지났는데 모은 행이 없으면 `POLL_SEC` 마다 다시 본다
                    wake = min(wake, ctx.soft)
            if behind:
                wake = min(wake, head_gate)
            elif waiting:
                wake = min(wake, gate)
            try:
                name, items, asof, error, note = out.get(timeout=max(0.001, min(wake - now, POLL_SEC)))
            except queue.Empty:
                continue
            if name not in pending or cancel.is_set():
                continue
            _c, ctx = pending.pop(name)
            yield _line(name, gen, asof, error, items, marks, note, phrase=ctx.phrase)
        yield _line(END_CONTRIB, gen, None, None, [])
    finally:
        # 다 끝났든, 밀려났든, 쓰기가 실패해 닫혔든 — 남은 기여자를 멈춘다(rg 자식은 감시 스레드가 죽인다)
        cancel.set()
        for _c, ctx in pending.values():
            ctx.stop.set()
