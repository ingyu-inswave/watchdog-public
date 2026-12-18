"""`/search/stream` — 기여자 흘려보내기(이슈 #1382 T6, 설계 4.5).

질의 하나에 기여자(jump·name·list·text·doc·talk·session·code·branch — 2단계에서 name 이 1단계의 file·symbol 을 대신한다,
이슈 #1409 계획 결정 5. branch 는 develop 보다 앞선 브랜치·워크트리의 변경분이다, 이슈 #1722. doc 은 관제소 문서와 매뉴얼의
절이다, 이슈 #2203. list 는 다른 화면의 목록 — 설정 칸·단축키·배치 — 이다, 이슈 #20485)들을 띄우고 — 빠른 줄(`FIRST`)을 먼저, 나머지는 빠른
줄이 끝나거나 `FIRST_WAIT_MS` 가 지나면(한 프로세스의 GIL 을 나눠 쓴다) — 끝나는 순서대로 조각을
NDJSON 한 줄씩 낸다 — 대화가 1초 걸려도 다른 조각이 먼저 간다(B5). 조각은
`{contrib, gen, asof, done, error, note, items}` 이고 기여자마다 조각 하나라 `done` 은 늘 참이다. `note` 는 이름
기여자의 자판 변환·오타 안내(`{"kind": "layout"|"typo", "from", "to"}`, 계획 결정 10), 코드 기여자의 0줄 대안 안내, 브랜치
기여자의 사정(`{"kind": "branch", …}`, `branchsearch.note`), 문서 기여자의 묶음·브랜드(`{"kind": "doc", "groups", "brands"}`)
이고 그 밖은 null 이다. 행 칸은 `ROW_KEYS` 이고 `gap`·`copies_at` 은 이름 기여자 몫, `places`(자리 목록)는 브랜치 기여자
몫, `doc`(묶음·종류 낱말·문서 제목·절 수·브랜드 …)은 문서 행 몫이다(이름 기여자의 문서 제목 행에도 선다).
`src`(원천 열쇠)·`srcn`(그 원천에서 맞은 수)은 화면 목록 행 몫이다.
`mru`·`picked` 는 질의를 시작할 때 그 사람의 기록을 한 번 읽어
(`searchrecent.query_marks`, UX 결정 59) 모든 조각의 행에 채운다 — 기록이 없는 행은 0 이다. 콘솔은 HTTP/1.0 이라 응답 끝은 연결 닫힘이다
(`console._plugin_stream`).

**마감(계획 결정 9).** 기여자마다 마감이 있다(`CONTRIBUTORS`). 마감이 되면 그 기여자의 표식(`ctx.stop`)을
세운다 — 본문 색인은 progress handler 로, rg 는 감시 스레드(`codecache._watch`)로 멈추고 모은 데까지를
낸다. 표식을 못 보는 기여자(세션 제공자 검색 등)는 마감 뒤 `GRACE_MS` 에서 부르는 쪽이 그때까지
`ctx.partial` 에 모인 행으로 조각을 대신 낸다. 마감에 걸린 조각의 `error` 는 「마감 Nms 초과 — 일부만」 이다.

**취소(결정 4).** 같은 `cid` 의 더 새 `gen` 이 오면 요청 표식(`search.cancel_begin`)이 선다 — 생성기가 다음
틈(`POLL_SEC`)에 쓰기를 멈추고 끝난다. 쓰기가 실패하면 `_plugin_stream` 이 생성기를 닫는다. 어느 쪽이든
생성기의 `finally` 가 요청 표식과 모든 기여자 표식을 세워 rg 자식까지 죽인다.

**범위(설계 4.7, 결정 13).** 매뉴얼 묶음은 이 프로세스에 매뉴얼 제공자가 있을 때만 낸다.

검색 경로다 — 색인·스냅샷·심볼을 짓거나 갱신을 부르지 않는다(설계 9.2, `tests/test_talk.py` 그물).
"""
import collections
import contextvars
import json
import os
import queue
import re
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
import jump
import nameindex
import search
import searchq
import searchrank
import searchrecent
import sessionref
import textindex
import ui

CTYPE = "application/x-ndjson; charset=utf-8"
LIMIT = 50                     # 기여자 하나가 내는 행 상한(옛 단일 탭 상한 `search.TAB_CAP` 과 같다)
GRACE_MS = 30                  # 마감 뒤 표식을 못 본 기여자를 기다려 주는 틈
POLL_SEC = 0.01                # 요청 표식을 보는 간격(B3 의 100ms 안쪽)
DEADLINE_ERROR = "마감 {ms}ms 초과 — 일부만"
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

Contributor = collections.namedtuple("Contributor", "name deadline_ms fn")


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


class _Ctx:
    """기여자 하나의 실행 문맥. `stop` 은 마감·취소 표식, `partial` 은 마감에 걸렸을 때 낼 모은 행."""

    def __init__(self, query, tab, injected, shared, deadline, cid=None, inc=False, drop=frozenset(), opts=None):
        self.query, self.tab, self.injected, self.shared = query, tab, injected, shared
        self.cid, self.inc = cid, inc
        self.drop, self.opts = drop, opts
        self.scope = codecache.path_scope((opts or {}).get("globs"))      # 경로 칸(이슈 #1720) — 없으면 None
        self.tabs = eff_tabs(query, tab, drop, self.scope)
        self.deadline = deadline
        self.stop = threading.Event()
        self.partial = []
        self.timed_out = False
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


def _name_drop(ix, tab, drop):
    """거르기 칸(`drop`) → 이름 색인의 (허용 갈래 또는 None, 뺄 (종류, 갈래) 쌍들). 코드 이름 탭은 허용 갈래로,
    파일 탭은 저장소·자리 쌍으로, 기록 탭은 이슈 쌍으로 뺀다 — 모두 색인 안에서다(이슈 #1449). 브랜치·워크트리 새
    파일(갈래 `edge-changes`)은 「저장소 밖 자리」가 아니라 열쇠 `branch` 로 빠진다 — 파일 탭과 전체 탭 모두(#1722 D8)."""
    if not drop:
        return None, None
    if tab == "name":
        return set().union(*(v for k, v in NAME_KEYS.items() if k not in drop)), None
    pairs = set()
    if tab == "file":
        for k in drop & set(FILE_REPO_SUB):
            pairs.add(("file", FILE_REPO_SUB[k]))
        if "place" in drop:
            pairs |= {("file", s) for s in ix.subs_of("file") - set(FILE_REPO_SUB.values())}
    elif tab == "all" and "branch" in drop:
        pairs.add(("file", branchsearch.BRANCH_SUB))
    elif tab == "rec" and "issue" in drop:
        pairs.add(("rec", "issue"))
    elif tab == "doc":
        pairs |= {("doc", k) for k in drop if not k.startswith(BRAND_DROP)}
    return None, pairs or None


def _name(ctx):
    ix = nameindex.current()
    if ix is None:
        return [], None, NAME_BUILDING
    want = ctx.tabs & set(search.NAME_TABS)
    if not want:
        return [], ix.asof, None
    kinds = None if want == set(search.NAME_TABS) else frozenset(want)
    subs = None
    letters = ctx.query.kinds
    if letters and letters not in searchq.NAMED_KINDS:
        subs = set().union(*(_LETTER_SUB.get(c, set()) for c in letters))
    allow, drop = _name_drop(ix, ctx.tab, ctx.drop)
    if allow is not None:
        subs = allow if subs is None else subs & allow
    text = _abs_path_query(ctx.query)
    if text is not None:
        kinds = frozenset({"file"})          # 붙여 넣은 경로는 그 파일 — 같은 파일의 심볼 행이 경로로 같이 맞지 않게
    else:
        text = ctx.query.text
    # 접두 종류 글자는 색인 안에서 거른다 — 상위 LIMIT 에서 자른 뒤 거르면 그 아래의 맞는 행이 사라진다(#1409 결정 이력 59)
    # 경로 범위도 색인 안에서 — 상위 LIMIT 을 자르기 전에 건다(이슈 #1720 후보 3, 위와 같은 논거)
    scope = ctx.scope if ctx.tab != "act" else None
    res = ix.search(text, kinds=kinds, subs=subs, limit=LIMIT, deadline=ctx.deadline, cancel=ctx.stop,
                    prev=_memo_get(ctx.cid), inc=ctx.inc, drop=drop, scope=scope)
    _memo_put(ctx.cid, res.memo)
    info = getattr(ix, "info", None) or {}
    stale_ref = (info.get("edge-symbols") or {}).get("ref")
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


def list_rows(text, table):
    """화면 목록 행(이슈 #20485 6-1, 판단 31·33·34) — 원천마다 앞 `search.MAX_PER_KIND` 행, 넘으면 끝에 「모두 보기」 행. 여는 주소는
    모든 원천이 한 규칙이다: 그 화면을 친 글(`q`)로 거르고 행 열쇠(`at`)로 닿는다."""
    def enc(s):
        return urllib.parse.quote(s, safe="")
    ws, out = findlist.words(text), []
    for key, hits, n in findlist.search(text, table=table, per=search.MAX_PER_KIND):
        src = findlist.SOURCES[key]
        href = f"{src.screen}{'&' if '?' in src.screen else '?'}q={enc(text)}"
        out += [row(kind="act", key=f"l:{key}:{e.at}", title=e.title, hl=_hl(e.title, ws), loc=e.sub,
                    href=f"{href}&at={enc(e.at)}", grade=grade, src=key, srcn=n) for e, grade in hits]
        if n > len(hits):
            name = ui.screen_name(src.screen.partition("?")[0], src.screen_name)
            out.append(row(kind="act", key=f"l:{key}:all", title=f"{src.label} {n:,}건 모두 보기",
                           loc=f"{name} 화면에 「{text}」 필터를 건 채 연다", href=href, grade=9, src=key, srcn=n))
    return out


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
    return list_rows(ctx.query.text, table), table.built_at, error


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


def _index_rows(ctx, kinds, grades=None):
    res = textindex.search(ctx.query.text, kinds=kinds, limit=LIMIT, injected=ctx.injected,
                           exact=ctx.query.exact, deadline=ctx.deadline, cancel=ctx.stop, grades=grades)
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


def _text(ctx):
    """관제소 본문 색인 행. 제목에서 맞은 행(등급 0·1)은 「기록」, 본문에서 맞은 행(2~4)은 「본문」이다(계획 결정 4) —
    탭이 rec·body 면 그 몫만 낸다. 종류는 그 기록의 종류 그대로다(화면은 조각 `contrib` 와 `grade` 로 가른다)."""
    kinds = textindex.console_kinds()
    if ctx.tab == "rec" and ctx.drop:
        kinds = _rec_kinds(kinds, ctx.drop)
    want_rec = "rec" in ctx.tabs
    want_body = "body" in ctx.tabs and not opts_on(ctx.opts)   # 본문 손잡이는 본문 색인이 못 받는다 — 코드 본문만 찾는다
    if not kinds or not (want_rec or want_body):
        return [], None, None
    # 한쪽 몫만 원하면 색인이 순위 전에 등급으로 거른다 — 상위 50 을 자른 뒤 거르면 제목 맞음이 많은 말에서
    # 본문 몫이 0행이 된다(이슈 #1449 리뷰: 전체 탭 깔때기, 기록·본문 탭)
    grades = None if (want_rec and want_body) else ((0, 1) if want_rec else (2, 4))
    res, hits, error = _index_rows(ctx, kinds, grades)
    hits = [h for h in hits if (want_body if h.grade >= 2 else want_rec)]

    def lay(words):
        return [row(kind=h.kind, key=h.key, title=h.title, hl=_hl(h.title, ctx.chunks), loc=h.snip,
                    tail=_text_tail(h, words), href=h.href, grade=h.grade, copies=h.copies, when=h.when or None)
                for h in hits]
    # 찾은 행을 리포트 살아 있음 확인·상태 낱말보다 먼저 올린다 — 둘이 부하 때 수십 ms 라 마감+틈을 넘기면 부르는 쪽이
    # 행을 통째 잃었다(이슈 #20443). 이 미리 올림은 마감을 넘겼을 때만 쓰이고, 그때는 지운 리포트 행이 섞일 수 있다
    ctx.partial[:] = lay({})
    alive = search._existing_reports(
        [p for p in (search._report_pair(h) for h in hits if h.kind == textindex.KIND_REPORT) if p])
    hits = [h for h in hits if h.kind != textindex.KIND_REPORT or search._report_pair(h) in alive]
    ctx.partial[:] = lay({})
    return lay(search.issue_words(hits)), _index_asof(res, kinds), error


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
    res, hits, error = _index_rows(ctx, kinds)
    provider = sessionref.get()
    sids = sorted({str(h.meta.get("sid") or "") for h in hits} - {""})

    def lay(known):
        items = []
        for h in hits:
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
    # 찾은 행을 이름보다 먼저 올린다 — 이름을 읽다 마감을 넘겨도 행은 sid 앞자리로 나간다(이슈 #20443)
    ctx.partial[:] = lay({})
    items = lay(_session_rows(provider, sids) if sids else {})
    return items, _index_asof(res, kinds), error


def _session(ctx):
    provider = sessionref.get()
    items = []
    for r in provider.search(ctx.query.text)[:LIMIT]:
        sid = str(r.get("session_id") or "")
        if not sid:
            continue
        title = provider.label(r) or sid[:8]
        items.append(row(kind="session", key=f"session:{sid}", title=title, hl=_hl(title, ctx.chunks),
                         href=provider.href(sid), when=str(r.get("last_activity_at") or "") or None))
        ctx.partial.append(items[-1])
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
    q = "@" + ctx.query.text if ctx.query.anno else ctx.query.text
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
    st, lines, hq, retry, err = branchsearch.find(ctx.query.text, limit=LIMIT, opts=ctx.opts,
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


# 기여자 표(계획 결정 9, #1409 계획 결정 5) — 순서는 화면이 기대하는 빠른 순이지만 실행은 한꺼번에다. 마감은 ms.
# 2단계에서 `name`(이름 색인, 20ms)이 1단계의 `file`(20)·`symbol`(90 — 1단계 결정 이력 32 의 옛 심볼 파일 훑기)을
# 대신한다. `branch`(이슈 #1722 D7)는 코드 갈래와 같은 마감이고 빠른 줄(`FIRST`)에 넣지 않는다. `doc`(관제소 문서·매뉴얼,
# 이슈 #2203)은 본문 색인을 묶음마다 따로 묻는다 — `text` 와 같은 마감이다.
# 본문 색인을 읽는 셋(text·doc·talk)의 마감. 30ms 였는데(계획 결정 9) 색인이 3.4GB 로 자라 혼자 돌아도 text 가 p95 46ms,
# 최대 60ms 라 사람이 친 말의 28%에서 행이 빠졌다. 100ms 면 3~5% 이고 목록 완성 p95 는 180ms 다(이슈 #20443 실측, 2026-12-15).
# `list`(화면 목록, 이슈 #20485)는 메모리의 표 하나를 훑는다.
# 먼저 온 조각은 먼저 그려지므로 이 값이 첫 행을 늦추지 않는다. 다시 재는 법은 `tests/live/search_bench.py http`.
INDEX_MS = 100
CONTRIBUTORS = (
    Contributor("jump", 50, _jump),
    Contributor("name", 20, _name),
    Contributor("list", 20, _list),
    Contributor("text", INDEX_MS, _text),
    Contributor("doc", INDEX_MS, _doc),
    Contributor("talk", INDEX_MS, _talk),
    Contributor("session", 150, _session),
    Contributor("code", 250, _code),
    Contributor("branch", 250, _branch),
)


# 빠른 줄(계획 결정 이력 34). 기여자는 한 프로세스의 GIL 을 나눠 쓴다 — 「한꺼번에 시작」 은 CPU 를 고르게 나누는
# 경주라, 무거운 갈래와 함께 돌면 text·talk(CPU 7·16ms)가 마감 30ms 를 넘겼다(실측 85%, 옛 심볼 훑기 시절).
# 이 줄을 먼저 띄우고, 나머지(세션·코드 — 마감 150~250ms)는 이 줄이 다 끝나거나 `FIRST_WAIT_MS` 가 지나면
# 띄운다. 마감은 모두 요청 시작 기준 그대로다. 대화가 1초 걸려도 나머지는 `FIRST_WAIT_MS` 뒤에 돈다(B5).
FIRST = frozenset({"jump", "name", "list", "text", "doc", "talk"})
FIRST_WAIT_MS = 30
# 빠른 줄 안의 머리(#1409 결정 이력 52, 설계 4.5 「0층 → jump → Name(20ms) → Text(30ms)」 순서). 이름 기여자는 마감이 20ms 로
# 가장 짧은데 text·talk 과 한꺼번에 뜨면 GIL 을 넷이 나눠 혼자 돌 때 5~10ms 인 일이 20ms 를 넘겼다(사본 콘솔 230종 타이핑
# 재생에서 이름 조각 마감 2.9%). 머리(jump·name)를 먼저 띄우고, 빠른 줄의 나머지(text·talk)는 머리가 다 끝나거나
# `HEAD_WAIT_MS` 가 지나면 띄운다. 그렇게 늦게 뜬 갈래의 마감은 제가 뜬 때부터 센다 — 머리를 기다린 만큼 깎이지 않는다.
HEAD = frozenset({"jump", "name"})
HEAD_WAIT_MS = 12


def contributors():
    """등록하는 기여자."""
    return list(CONTRIBUTORS)


# 새 창의 탭(`search.WINDOW_TABS`) → 기여자. 전체 탭은 번호 바로 가기(jump)를 늘 더한다 — `#12` 는 접두가 이름 갈래를
# 고르지만 이슈 번호이기도 하다. 기록 탭은 이름 색인의 이슈 제목과 본문 색인의 제목 맞음(등급 0·1), 본문 탭은 본문
# 색인의 본문 맞음(등급 2~4)과 코드 본문이다(계획 결정 4). 브랜치 기여자는 본문 탭에서 줄을 찾고, 파일 탭에서는 줄 없이
# 안 본 곳(`note`)만 낸다(이슈 #1722 D10).
_TAB_CONTRIB = {"file": {"name", "branch"}, "name": {"name"}, "rec": {"name", "text"}, "act": {"name", "list"},
                "body": {"text", "code", "branch"}, "talk": {"talk", "session"},
                "doc": {"name", "doc"}}       # 문서 제목은 이름 색인, 문서·절 행은 본문 색인(이슈 #2203)


# ── 창의 거르기 칸과 본문 손잡이(이슈 #1449) ────────────────────────────────────────
#
# 거르기는 서버가 한다 — 화면이 상위 `LIMIT` 행 안에서 숨기면 그 아래의 맞는 행이 오지 않는다(접두 글자와 같은
# 논거, #1409 결정 이력 59). 창은 끈 칸 열쇠를 `x=` 에 쉼표로 싣고, 서버는 그 탭이 아는 열쇠만 읽는다.
DROP_KEYS = {
    "all": ("file", "name", "body", "rec", "doc", "talk", "act", "branch"),   # 전체 탭 — 섞을 종류(IntelliJ 전체 탭 깔때기)
    "name": ("type", "method", "func", "screen", "table", "config"),
    "file": ("edge", "claude-home", "watchdog", "place", "branch"),
    "rec": ("issue", "log", "report", "project", "plugin"),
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
    """손잡이가 하나라도 켜졌나 — 대소문자 「무시」는 끈 상태다(본문 색인도 대소문자를 안 가린다)."""
    return bool(opts) and bool(opts["regex"] or opts["word"] or opts["globs"] or opts["case"] == "s")


# 경로가 켜지면 찾지 않는 것(이슈 #1720 시안 D4) — 경로가 없는 종류다. 기록 탭(이슈·이슈 기록·리포트·프로젝트·회의록·메모)과
# 대화 탭은 통째로, 본문 탭의 관제소 기록 본문(본문 색인)도. 문서 탭과 문서 기여자도(문서는 저장소 경로가 없다 — 이슈
# #2203). 번호·주소 바로 가기와 동작은 늘 남는다.
SCOPE_OFF_TABS = frozenset({"rec", "talk", "doc"})
SCOPE_OFF_CONTRIB = frozenset({"text", "talk", "session", "doc"})


def eff_tabs(query, tab, drop=frozenset(), scope=None):
    """접두·탭이 고른 새 창의 탭 집합에서 전체 탭 거르기가 끈 종류를 뺀 것. 경로가 켜졌으면 경로 없는 탭도 뺀다."""
    tabs = search.stream_tabs(query, tab)
    tabs = tabs - drop if search.window_tab(tab) == "all" else tabs
    return tabs - SCOPE_OFF_TABS if scope else tabs


def select(query, tab, drop=frozenset(), scope=None):
    """접두·탭이 고른 기여자 이름 집합. 갈래 고르기는 `search.stream_tabs` 한 곳이다. 옛 탭 이름은 새 이름으로 읽는다.
    전체 탭에서 끈 종류(`drop`)의 기여자는 띄우지 않는다. 경로(`scope`)가 켜졌으면 경로 없는 기여자를 띄우지 않는다
    (동작 탭은 경로와 무관하다)."""
    tab = search.window_tab(tab)
    if tab == "act":
        scope = None
    out = set()
    for slug in eff_tabs(query, tab, drop, scope):
        out |= _TAB_CONTRIB.get(slug, set())
    if tab == "all":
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


def _line(name, gen, asof, error, items, marks=None, note=None, phrase=None):
    """조각 한 줄. 행은 `LIMIT` 에서 자른다 — 마감 뒤 대신 내는 `ctx.partial` 은 갈래 여럿(심볼)이 쌓아
    상한을 넘을 수 있어, 모든 조각이 지나는 이 자리 한 곳에서 막는다. `marks` 는 질의 시작 때 읽은
    (키 → mru, 키 → picked) — 행의 두 칸을 키로 채운다.

    `phrase` 는 구 비교 꼴(`searchq.phrase`, 이슈 #1720 ②)이다. 행이 스스로 정하지 않았으면(코드 갈래만 정한다) 이름과
    발췌(`loc`)에 구가 글자 그대로 드는지로 `phrase` 칸을 채운다 — 본문 색인 행의 발췌는 구가 든 자리를 먼저 짚는다
    (`textindex._with_snippets`). 따로 읽는 것은 없다. 바로 가기 행은 따지지 않는다."""
    mru, picked = marks or ({}, {})
    rows = []
    for it in items[:LIMIT]:
        r = {k: it.get(k) for k in ROW_KEYS}
        r["mru"], r["picked"] = mru.get(r["key"], 0.0), picked.get(r["key"], 0)
        if r["phrase"] is None and phrase and name != "jump":
            r["phrase"] = searchq.has_phrase(r["title"], phrase) or searchq.has_phrase(r["loc"], phrase)
        rows.append(r)
    chunk = {"contrib": name, "gen": gen, "asof": asof, "done": True, "error": error, "note": note, "items": rows}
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
    if ctx.timed_out or _clock() > ctx.deadline:
        cut = DEADLINE_ERROR.format(ms=c.deadline_ms)
        error = cut if not error else f"{cut} · {error}"
    out.put((c.name, items, asof, error, note))


def _hard_error(c):
    """기여자가 마감+틈 안에 돌아오지 못했을 때 부르는 쪽이 대신 내는 오류. 이름 기여자가 색인을 내걸기 전이면
    「짓는 중」도 싣는다 — 기동 직후 색인기가 짓는 동안 기여자 스레드가 GIL 을 못 얻어 틈을 넘기면, 「마감」 만으로는
    화면이 「이름 색인을 아직 못 봤다」 를 모른다(결정 21, #1409 결정 이력 52)."""
    err = DEADLINE_ERROR.format(ms=c.deadline_ms)
    if c.name == "name" and nameindex.current() is None:
        err = f"{err} · {NAME_BUILDING}"
    return err


# ── 경로 칸(이슈 #1720 후보 2·3, 시안 D7·D8·D30) ───────────────────────────────────
#
# 경로가 켜진 요청은 맨 앞에 조각 하나(`contrib: "path"`)를 더 낸다 — 행은 없고 `note` 가 `{"kind": "path", "text", "files"}`
# 다. `files` 는 경로가 맞는 파일 수(이름 색인의 파일 행에서 센다, 「사본까지」면 사본도 — 색인이 아직 없으면 None)로 화면의
# 알림 줄(D8)과 빈 화면 둘(D7 가·나)이 읽는다. 경로 말을 못 읽으면 그 조각의 `error` 가 D30 글이다. 서버가 파일 수 0 이나
# 오류를 먼저 알면 검색어는 찾지 않는다(D7 가 — 바로 가기만 남는다).
PATH_CONTRIB = "path"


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


def response(q, tab="all", *, gen=None, cancel=None, injected=False, cid=None, inc=False, drop="", opts=None):
    """`/search/stream` 의 본문 생성기(바이트 줄). 빈 질의면 아무것도 내지 않는다(빈 질의의 최근 목록은
    화면이 0층으로 그린다). 기여자는 생성기를 처음 돌릴 때 띄운다 — 헤더를 보내기 전에 끝난 요청은 아무것도
    띄우지 않는다. `tab` 은 새 창의 이름(`search.WINDOW_TABS`)이고 옛 이름은 새 이름으로 읽는다. `cid` 는 이름
    기여자의 점진 좁히기 메모 열쇠, `inc` 는 「사본까지」(UX 결정 8), `drop` 은 끈 거르기 칸(`x=`), `opts` 는 본문
    손잡이(`parse_opts`, 이슈 #1449)."""
    query = searchq.parse(q)
    tab = search.window_tab(tab)
    drop = parse_drop(tab, drop) if isinstance(drop, str) else frozenset(drop or ())
    scope = codecache.path_scope((opts or {}).get("globs")) if tab != "act" else None
    picked = []
    if (query.text or "").strip():
        want = select(query, tab, drop, scope)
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
                   drop=drop, opts=opts, path_head=path_head)


def _stream(query, tab, picked, gen, cancel, injected, user_id=None, *, cid=None, inc=False, drop=frozenset(),
            opts=None, path_head=None):
    out = queue.Queue()
    shared = _Shared()
    pending = {}
    try:
        t0 = _clock()
        if path_head is not None:
            yield _line(PATH_CONTRIB, gen, path_head[0], path_head[1], [], note=path_head[2])

        def launch(c, base=t0):
            ctx = _Ctx(query, tab, injected, shared, base + c.deadline_ms / 1000, cid=cid, inc=inc, drop=drop,
                       opts=opts)
            pending[c.name] = (c, ctx, base + (c.deadline_ms + GRACE_MS) / 1000)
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
            for _c, ctx, _hard in pending.values():
                if not ctx.stop.is_set() and now >= ctx.deadline:
                    ctx.timed_out = True
                    ctx.stop.set()
            for name in [n for n, (_c, _x, hard) in pending.items() if now >= hard]:
                c, ctx, _hard = pending.pop(name)
                yield _line(name, gen, None, _hard_error(c), list(ctx.partial), marks, phrase=ctx.phrase)
            if not pending:
                continue
            wake = min((hard if ctx.stop.is_set() else ctx.deadline) for _c, ctx, hard in pending.values())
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
            _c, ctx, _hard = pending.pop(name)
            yield _line(name, gen, asof, error, items, marks, note, phrase=ctx.phrase)
    finally:
        # 다 끝났든, 밀려났든, 쓰기가 실패해 닫혔든 — 남은 기여자를 멈춘다(rg 자식은 감시 스레드가 죽인다)
        cancel.set()
        for _c, ctx, _hard in pending.values():
            ctx.stop.set()
