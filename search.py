"""통합검색(이슈 #68 1항) — 낱말 하나로 관제소 전체를 가로지른다.

요건은 "키워드 하나만 기억나는 상태에서 *내가 어디까지 했지*를 찾는다"이다.
그래서 **어느 화면의 무엇인지 모르는 채로** 들어와도 되게, 갈래(이슈·프로젝트·
결정 로그·리포트·회의록·메모)를 한 화면에 모으고 고르면 그 자리로 보낸다.

관제소 갈래(이슈·로그·프로젝트·리포트·회의록·메모)와 대화 1층은 **본문 색인**에서 나온다(이슈 #1382,
설계 `specs/2026-10-30-console-search-everywhere-v2-design.md` 4.2~4.4, 8절 1단계). 색인 파일
`config.SEARCH_DIR/search.db`(SQLite FTS5 — 낱말 + trigram)는 색인기(콘솔 안 스레드 + talk 타이머의
1회 실행)가 짓고 맞춘다. 이 모듈은 `textindex.search` 로 **읽기만** 한다 — 질의마다 행을 전수로 읽거나
리포트·대화 캐시를 rg 로 훑던 옛 길은 지웠다(설계 9.1). 매칭(덩어리마다 낱말 접두 AND, 3자 이상인
덩어리의 trigram 부분문자열, FTS5 문법 글자는 글자 그대로)과 순위(등급 → bm25 → 최신)는 `textindex`
머리말이 정본이다. 같은 등급 안에서는 bm25 라 그 낱말이 자주 나오는 문서가 위다 — 옛 「자리마다 가장
높은 것 하나만 센다」 계약은 바뀌었다.

색인이 없거나, 원천이 첫 동기화 중이거나, 읽다 실패하거나, 상한·마감에 닿으면 관제소 카드가 그 사실을
말한다(`index_notes`) — 「없음」 과 「못 봤음」 을 가른다.

**0단계 응급 수리(이슈 #1381, 같은 설계 8절)** 가운데 남은 것: ③ 코드 본문은 latest-develop 워크트리
rg, 파일 목록은 develop 의 `ls-tree`, 이름 갈래는 develop 의 조상인 가장 가까운 심볼 색인(code-cache
스냅샷이나 색인기가 지은 것)을 낡은 채로 쓴다 ④ 낡은 요청은 `cid`·`gen` 으로 끊는다(`cancel_begin`)
⑤⑥ 정규화는 `searchq.normalize_console`.
"""
import contextvars
import datetime
import itertools
import json
import os
import re
import sqlite3
import threading
import time
import types
import urllib.parse

import codecache
import codeview
import config
import gitlog
import jump
import plugin_registry
import projects
import reserve
import searchq
import symbols
import textindex
import tracker
import ui
import sessionref
import workspan
from searchq import console_terms, normalize_console

# 갈래마다 상한을 둔다 — 흔한 낱말 하나가 이슈 200건을 쏟으면 나머지 갈래가
# 화면 밖으로 밀려나, 정작 "어디 있는지 모르겠다"는 물음에 답을 못 한다.
MAX_PER_KIND = 8
SNIPPET_RADIUS = 40
# 대화 행 하나에 싣는 발화 줄 수(세션마다 색인 문서 앞 두 개). 대화 문서 상한
# `TALK_DOCS_MAX` 도 이 값으로 잰다.
TALK_SNIP_LINES = 2
# 발화 한 줄의 표시 상한(문자). 캐시 한 줄은 발화 통째라 길면 수천 자다.
TALK_LINE_MAX = 220
_TALK_WHO = {"user": "나", "assistant": "claude",
             "sub-user": "나(부속)", "sub-assistant": "claude(부속)"}

KINDS = ("이슈", "프로젝트", "결정 로그", "리포트", "코드")


def kinds():
    """갈래 순서 — 핵심 갈래, 켠 플러그인의 파일 출처(`reg.search_source`, 등록 순), 코드."""
    return KINDS[:-1] + tuple(plugin_registry.SEARCH_SOURCES) + KINDS[-1:]


def terms(q):
    """검색어 → 항 목록(빈 질의 판정·스니펫용). `%` 같은 와일드카드 글자는 정규화가 걷어낸다 —
    `%` 한 글자가 '전부'를 내면 검색이 아니라 사고다(색인 쪽은 `textindex` 가 `%`·`_` 를 글자로
    다시 본다, 설계 9.3).

    `_`·`-`·`.`·`/` 는 이제 낱말을 쪼개지 않는다(이슈 #1381 ⑥) — `issue_log` 가 한
    항이다. 구분자로만 된 항(`_`, `__`)은 버린다 — 남기면 밑줄 든 행이 전부 걸린다."""
    return console_terms(q)


def snippet(text, ts, radius=SNIPPET_RADIUS):
    """맞은 자리 둘레만 잘라 낸다 — 본문 전체를 행에 실으면 목록이 못 읽힌다."""
    raw = (text or "").replace("\n", " ").strip()
    if not raw or not ts:
        return raw[:radius * 2]
    low = normalize_console(raw)
    # 정규화가 길이를 바꾸므로 위치를 그대로 못 쓴다 — 원문에서 다시 찾되,
    # 못 찾으면(정규화 덕에 맞은 경우) 머리를 낸다.
    for t in ts:
        i = low.find(t)
        if i < 0:
            continue
        j = raw.lower().find(t)
        if j < 0:
            # 정규화 덕에 걸린 항(전각 등)은 원문에서 못 찾는다 — 여기서
            # 멈추면 뒤 항의 정확한 창까지 포기한다(독립 리뷰 Minor).
            continue
        a = max(0, j - radius)
        b = min(len(raw), j + len(t) + radius)
        return ("…" if a else "") + raw[a:b] + ("…" if b < len(raw) else "")
    return raw[:radius * 2] + ("…" if len(raw) > radius * 2 else "")


def _hit(kind, title, href, detail="", when="", sc=0, wbr=()):
    """`wbr` 는 **경로인 칸**의 이름(`"title"`·`"detail"`) — `_hit_rows` 가 그 칸에만
    「/」 뒤 줄바꿈 기회를 넣는다(#760 G1-4). 값 자체는 원문 경로 그대로 둔다 —
    `recent_items` 가 `detail` 로 같은 경로를 가른다."""
    return {"kind": kind, "title": title, "href": href,
            "detail": detail, "when": when, "score": sc, "wbr": wbr}


# 줄머리 마크다운 머리글 기호(`#`~`######` + 공백). `snippet()` 이 줄바꿈을 공백으로
# 잇기 때문에 안 걷으면 `## 할 일` 이 문장 한가운데 선다(#760 G1-5).
_MD_HEAD_RE = re.compile(r"^\s{0,3}#{1,6}(\s+|$)")


def _md_plain(text):
    """관제소 갈래(이슈 본문·프로젝트 브리프·결정 로그)의 스니펫 전 평문화(#760 G1-5).

    걷는 것은 `projects._plain`(굵게·코드·링크·줄머리 글머리 — 2회차 E 가 `/projects`
    한 줄 요약에서 걷은 그 넷)과 줄머리 머리글 기호뿐이다. 렌더가 아니라 조각이라
    그 이상은 안 한다. **줄마다** 걷는다 — `_plain` 의 글머리 규칙은 문자열 머리에만
    걸려서, 여러 줄 본문을 통째로 넘기면 둘째 줄부터의 `- ` 가 남는다.
    점수는 원문으로 매긴다(호출자 몫) — 여기는 화면에 낼 글만 바꾼다."""
    return "\n".join(projects._plain(_MD_HEAD_RE.sub("", line))
                     for line in (text or "").splitlines())


def _top(hits, limit):
    """점수 내림차순, 같은 점수면 최신 먼저(파이썬 sort 가 안정이라 두 번 센다). 대화 갈래가 두 층을
    합칠 때 쓴다 — 관제소 갈래는 색인의 순위를 그대로 쓴다."""
    hits.sort(key=lambda h: str(h["when"] or ""), reverse=True)
    hits.sort(key=lambda h: h["score"], reverse=True)
    return hits[:limit]


# ── 낡은 요청 끊기(이슈 #1381 ④, 설계 4.5) ────────────────────────────────────
#
# `/search` 화면은 탭마다 무작위 `cid` 와 늘어나는 `gen` 을 조각 요청에 싣는다.
# 같은 `cid` 에 더 큰 `gen` 이 오면 앞 요청의 표식(`threading.Event`)을 세운다 —
# 「새 요청이 옛 요청을 밀어낸다」. 표식을 보는 자리는 셋이다: 갈래 사이
# (`_check_cancel`), 파일 출처를 읽는 고리, rg 자식(`codecache._watch` 가 죽인다 —
# 출력이 없어 읽기 루프에 막혀 있어도). 끊긴 요청은 `Cancelled` 로 빠져나가고
# 라우트가 204 를 낸다(화면은 이미 그 fetch 를 버렸다).
#
# 표식은 요청 스레드의 문맥 변수로 흐른다 — 갈래 함수 서명은 그대로다.

class Cancelled(BaseException):
    """더 새 요청이 이 요청을 밀어냈다.

    `Exception` 이 아니라 `BaseException` 이다 — 갈래마다 「하나가 죽어도 나머지는
    낸다」는 `except Exception` 가드가 있어서, `Exception` 이면 그 가드가 취소를 삼켜
    빈 갈래로 접고 다음 갈래를 계속 돈다. 받는 자리는 라우트 하나다."""


_CANCEL = contextvars.ContextVar("search_cancel", default=None)
_GENS = {}                         # cid → (gen, Event)
_GENS_LOCK = threading.Lock()
CANCEL_KEEP = 512                  # 기억하는 cid 수 상한(탭 수만큼이면 된다)
_CID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def cancel_begin(cid, gen):
    """이 요청의 표식. 같은 `cid` 의 앞 요청 표식은 세운다. `gen` 이 이미 본 것보다
    작거나 같으면(늦게 도착한 옛 요청) **처음부터 선 표식**을 준다. 꼴이 틀린 값이면
    None — 취소 없이 옛 동작 그대로 돈다."""
    if not _CID_RE.match(str(cid or "")):
        return None
    try:
        gen = int(gen)
    except (TypeError, ValueError):
        return None
    ev = threading.Event()
    with _GENS_LOCK:
        cur = _GENS.get(cid)
        if cur is not None and gen <= cur[0]:
            ev.set()
            return ev
        if cur is not None:
            cur[1].set()
        _GENS.pop(cid, None)
        _GENS[cid] = (gen, ev)            # 넣은 순서 = 최근 순서(앞이 오래된 것)
        while len(_GENS) > CANCEL_KEEP:
            _GENS.pop(next(iter(_GENS)))
    return ev


def run_cancellable(ev, fn, *args, **kwargs):
    """`fn` 을 표식 `ev` 아래에서 부른다(문맥 변수). `ev` 가 None 이면 그냥 부른다."""
    token = _CANCEL.set(ev)
    try:
        return fn(*args, **kwargs)
    finally:
        _CANCEL.reset(token)


def _cancel_event():
    return _CANCEL.get()


# 갈래 안쪽이 「다 못 봤다」를 화면까지 올리는 자리. 갈래 함수 서명(`_reports(conn, ts, limit)`)을
# 바꾸지 않으려고 문맥 변수로 흘린다 — `find_all` 이 관제소 탭을 돌 때만 목록을 건다.
_NOTES = contextvars.ContextVar("search_notes", default=None)


def _note(msg):
    got = _NOTES.get()
    if got is not None and msg not in got:
        got.append(msg)


def _check_cancel():
    ev = _CANCEL.get()
    if ev is not None and ev.is_set():
        raise Cancelled()


# ── 관제소 갈래 — 본문 색인에서(이슈 #1382 T5) ──────────────────────────────────
#
# 옛 꼴은 질의마다 tracker 행을 파이썬으로 훑고(`_corpus`) 리포트·회의록·메모 파일을 rg·읽기로 다시
# 돌았다. 이제 갈래 모두가 본문 색인(`textindex.search`) 한 번에서 나온다 — 색인을 짓고 맞추는 것은
# 색인기 스레드(와 타이머)다. 검색 경로는 읽기만 한다(설계 9.2).
#
# 「없음」 과 「못 봤음」 을 가른다(설계 9.2, B19): 색인 파일이 없거나, 원천의 첫 동기화가 끝나지 않았거나
# (`asof` 없음 — 그 원천의 행은 내지 않는다, 계획 결정 3), 읽다 실패했거나, 상한·마감에 닿아 더 있을 수
# 있으면 `_note` 로 관제소 카드에 그 사실을 낸다. 옛 방식으로 되돌아가 찾지 않는다.

INDEX_MISSING_NOTICE = "본문 색인이 아직 없다 — 색인기가 첫 기동에서 짓는다(3분쯤, 대화가 대부분)"
INDEX_BUILDING_NOTICE = "본문 색인을 짓는 중이다 — 첫 기동은 3분쯤(대화가 대부분)"
INDEX_ERROR_NOTICE = "본문 색인을 못 읽었다"
INDEX_CUT_NOTICE = "더 있다 — 낱말을 좁히면 더 나온다"
_KIND_LABEL = {textindex.KIND_ISSUE: "이슈", textindex.KIND_PROJECT: "프로젝트",
               textindex.KIND_LOG: "결정 로그", textindex.KIND_REPORT: "리포트"}
_ID_TERM = re.compile(r"^\d{1,9}$")


def _kind_label(kind):
    """색인 문서 종류 → 갈래 이름. 플러그인 파일 갈래는 `plugin:<갈래>` 의 갈래 이름 그대로다."""
    if kind.startswith(textindex.PLUGIN_KIND_PREFIX):
        return kind[len(textindex.PLUGIN_KIND_PREFIX):]
    return _KIND_LABEL.get(kind, kind)


def _index_search(q, kinds, **kw):
    """`textindex.search` 를 이 요청의 취소 표식 아래에서 — 밀려났으면 `Cancelled`(라우트가 204)."""
    ev = _cancel_event()
    res = textindex.search(q, kinds=kinds, cancel=ev, **kw)
    if ev is not None and ev.is_set():
        raise Cancelled()
    return res


def index_notes(res, kinds):
    """색인 결과의 「못 봤음」 안내 목록과 낼 수 있는 행. `asof` 가 없는 종류(원천이 짓는 중)의 행은
    빼고 안내를 단다 — 반쯤 지은 색인의 0건이 「없음」 으로 읽히면 안 된다. 흘려보내기 기여자도 쓴다."""
    if res.missing:
        return [INDEX_MISSING_NOTICE], []
    if res.error:
        return [f"{INDEX_ERROR_NOTICE} — {res.error}"], []
    notes = []
    building = {k for k in kinds if not res.asof.get(k)}
    if building:
        notes.append(INDEX_BUILDING_NOTICE)
    if res.cut:
        notes.append(INDEX_CUT_NOTICE)
    return notes, [h for h in res.hits if h.kind not in building]


def _id_hits(ts, kinds):
    """이슈번호 **정확 일치**(이슈 #70 6항) — 질의가 숫자 한 덩어리면(`#` 은 정규화가 걷는다) 그 번호의
    이슈 문서. 번호는 색인한 글이 아니라 식별자라 부분문자열로 맞추지 않는다(「7」 이 17·70 에 걸리지 않게)."""
    if len(ts) != 1 or not _ID_TERM.match(ts[0]) or textindex.KIND_ISSUE not in kinds:
        return []
    return textindex.lookup([f"i:{int(ts[0])}"], kinds=(textindex.KIND_ISSUE,))


def _existing_reports(pairs):
    """`(이슈, rid)` 가운데 DB 행이 있는 것 — 화면은 행이 있어야 리포트를 연다(`issue_report.read`). 색인은
    주기마다 맞추므로 그 사이에 지워진 리포트가 색인에 남아 있을 수 있다. 못 읽으면 빈 집합(열 수 있다고
    장담 못 하는 행은 내지 않는다). 읽기 전용 연결이다 — `tracker.connect()` 는 스키마·이관을 매번 돌아(질의마다
    1ms 남짓, 쓰기 잠금도 잡는다) 검색 경로에 무겁다(계획 결정 이력 34)."""
    if not pairs:
        return set()
    try:
        conn = sqlite3.connect(f"file:{urllib.parse.quote(tracker.DB_PATH)}?mode=ro", uri=True,
                               timeout=tracker.BUSY_TIMEOUT_SEC)
        try:
            ids = sorted({rid for _iid, rid in pairs})
            got = conn.execute("SELECT issue_id, id FROM issue_report WHERE id IN (%s)"
                               % ",".join("?" * len(ids)), ids).fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return set()
    return {(int(r[0]), int(r[1])) for r in got} & set(pairs)


def issue_words(hits):
    """이슈 행(색인 Hit)들의 상태 낱말 `{키: 낱말}` — 안 끝난 것만 이슈 행을 읽어 예약이면 「예약 12-13」이다(이슈 #20018,
    보류도 읽는다 — 색인이 따라오기 전에 예약으로 옮긴 이슈를 보류라고 하지 않게).
    색인은 상태만 들어 예약을 모른다. 나머지와 못 읽은 것은 색인의 상태 그대로다. 질의 하나에 많아야 100행(이슈 탭)이고 열린·닫힌 이슈가
    없으면 DB 를 안 연다. 열린 것의 예약 판정은 1~2ms(2026-12-07 실측)다. 닫힌 것은 `workspan.pending_word` 로 처음 이슈만 일 나무를
    걷는다 — 2026-12-11 리뷰 실측(사본 DB)으로 닫힌 처음 이슈 50건에 82ms 였고 그 절반이 낱말에 안 쓰는 「사람이 청했나」라 뺐다(이슈 #20134).
    연결은 `_existing_reports` 와 같은 읽기 전용이다."""
    hits = [h for h in hits if h.kind == textindex.KIND_ISSUE]
    out = {h.key: tracker.STATE_LABEL.get(h.meta.get("state"), "") for h in hits}
    live = {int(h.key[2:]): h.key for h in hits if h.meta.get("state") in ("open", "doing", "hold") and h.key[2:].isdecimal()}
    done = {int(h.key[2:]): h.key for h in hits if h.meta.get("state") == "done" and h.key[2:].isdecimal()}
    if not live and not done:
        return out
    try:
        conn = sqlite3.connect(f"file:{urllib.parse.quote(tracker.DB_PATH)}?mode=ro", uri=True,
                               timeout=tracker.BUSY_TIMEOUT_SEC)
        conn.row_factory = sqlite3.Row
        try:
            if live:
                for r in conn.execute("SELECT id, state, body, resv_at FROM issue_task WHERE id IN (%s)"
                                      % ",".join("?" * len(live)), list(live)):
                    out[live[r["id"]]] = reserve.state_word(r)
            for iid, key in done.items():                  # 닫힌 처음 이슈가 일이 안 끝났으면 「완료」가 아니다(이슈 #20134 판단 49)
                word = workspan.pending_word(conn, iid)
                if word:
                    out[key] = word
        finally:
            conn.close()
    except sqlite3.Error:
        pass
    return out


def _report_pair(h):
    try:
        _r, iid, rid = h.key.split(":")
        return int(iid), int(rid)
    except ValueError:
        return None


def _console_row(h, words):
    """색인 행 → 갈래 행 사전(`_hit`). `words` 는 `issue_words` 의 상태 낱말이다. 순위는 색인의 것 그대로이고
    `score` 는 등급을 뒤집은 값이다(클수록 위)."""
    snip = h.snip or ""
    if h.kind == textindex.KIND_ISSUE:
        detail = " · ".join(x for x in (words.get(h.key), snip) if x)
    elif h.kind == textindex.KIND_REPORT:
        detail = _report_detail(h.meta.get("iid") or (_report_pair(h) or (0,))[0], snip)
    else:
        detail = snip
    return _hit(_kind_label(h.kind), h.title, h.href, detail=detail, when=h.when, sc=5 - h.grade)
def _report_detail(iid, snip):
    """리포트 행 상세 — `이슈 #N · 스니펫`. 스니펫이 이미 `이슈 #N` 으로 시작하면
    접두를 뺀다(#760 G1-6): 리포트 머리가 `이슈 #262 — …` 라 스니펫이 거기서
    잘리면 `이슈 #262 · 이슈 #262 — …` 로 번호가 두 번 섰다. 번호 경계를 본다 —
    `#5` 가 `#51` 의 머리와 겹쳐 남의 이슈 번호를 삼키면 안 된다."""
    lead = f"이슈 #{iid}"
    if snip and re.match(re.escape(lead) + r"(?!\d)", snip):
        return snip
    return lead + (" · " + snip if snip else "")


def _code(q, limit):
    """코드 갈래 — latest-develop 워크트리 rg(이슈 #1381 ③, 본문 탭 `_text_hits` 와 같은
    자리). 워크트리가 없으면 빈 갈래다. 검색어는 낱말 분해 없이 그대로."""
    src = _code_source()
    if src is None or src.text_root is None:
        return []
    head = src.text_head()
    ref = head if head and head != src.sha else None
    hits = _grep_latest(src.text_root, q, limit, head)
    base = ref or src.spec["base"]       # 워크트리 HEAD 가 develop 과 다르면 그 판으로(줄 번호의 판)
    # `q=` 를 실어 보낸다 — 뷰어가 검색어를 이어받는 유일한 입구다(이슈 #390).
    return [_hit("코드", f"{p}:{n}",
                 codeview.url("edge", base, "blob", p, q=q) + f"#L{n}",
                 detail=t.strip()[:160], sc=1) for p, n, t, _sp in hits]


def _grep_latest(root, q, limit, head, partial=False, err=None, **kw):
    """latest-develop 워크트리 rg → 히트(경로 등급·경로 차례, 파일당 1줄 — `codecache.grep_ranked`, 이슈 #1435).
    경로 사전순으로 상한에서 자르던 옛 꼴은 `docs`·`evidence` 가 소스보다 먼저 칸을 채웠고, `--sort path` 가 rg 를
    단일 스레드로 떨궈 마감(250ms)에 거의 매번 잘렸다.

    추적되지만 무시 규칙에 걸린 파일(`codecache.tracked_ignored`, HEAD 로 메모)도 같은 rg 호출의 대상으로 싣는다
    (이슈 #1382 결정 11 ①, `extra_files`) — rg 는 무시 규칙을 따라 그 파일들을 건너뛰고, 이름으로 준 파일엔 `-g`
    를 걸지 않으므로 늘 빼는 자리와 사용자 좁힘은 여기서 `codecache.glob_keep` 으로 건다. 사용자 긍정 glob
    (`*.java`)은 rg 에서 무시 규칙보다 앞서 그 파일들을 열어 겹치지만, 겹침은 `grep_ranked` 가 지운다. `head` 가
    없으면 목록을 안 읽는다(메모 열쇠가 없다). `kw` 는 regex·globs·case·word.

    `partial` 이면 표식이 서도 `Cancelled` 대신 그때까지 모은 파일의 히트를 낸다(흘려보내기 기여자의 마감 —
    「모은 데까지와 일부만」, 설계 D2). `err` 가 목록이면 rg 의 오류(정규식·glob 오류 등)를 거기 붙인다 — 창의 본문
    손잡이가 잘못 친 정규식을 「0건」 대신 오류로 보이게(이슈 #1449)."""
    cancel = _cancel_event()
    excl = _text_excludes()
    extra = ()
    # 좁힘 칸은 경로 말이다(이슈 #1720 후보 2, 시안 15.1) — rg 와 `glob_keep` 이 같은 glob(`codecache.path_globs`)을 같은
    # 뜻(대소문자 안 가림)으로 쓴다. 비었으면 옛 그대로(인자도 플래그도 붙지 않는다 — 회귀 기준선)
    scope = codecache.path_scope(kw.pop("globs", None))
    if scope is not None:
        kw["globs"], kw["glob_ci"] = list(scope.globs), True
        if scope.error:
            if err is not None:
                err.append(scope.error)
            return []
    if head:
        globs = list(kw.get("globs") or []) + list(excl)
        extra = [p for p in codecache.tracked_ignored(root, head) if codecache.glob_keep(p, globs, ci=scope is not None)]
    res = codecache.grep_ranked(root, q, limit=limit, exclude=excl, extra_files=extra, missing=_NO_LATEST,
                                cancel=cancel, partial=partial, **kw)
    if err is not None and res.error:
        err.append(codecache.path_error(res.error.split(": ", 1)[-1]) if scope is not None and
                   res.error.startswith("glob 오류") else res.error)
    if res.cancelled and not partial:
        raise Cancelled()
    return res.hits


# 「낱말이 모두 든 줄」(이슈 #1720 ①b) — 낱말 수가 이 이하면 차례 바꿈 대안 묶음(`a.*b|b.*a`)을 rg 기본 엔진으로, 넘으면
# PCRE2 앞보기(`^(?=.*a)(?=.*b)`)로 건다. 기본 엔진은 글자 앞걸음(prefilter)을 써 고정 문자열과 같은 빠르기다(latest-develop
# 실측: 넷 낱말 대안 24개 0.04~0.05초, 같은 앞보기 0.10~0.11초). 다섯이면 대안 120개, 여섯이면 720개라 거기서 끊는다.
LOOSE_PERM_MAX = 5
LOOSE_PAT_MAX = 4000             # 지은 패턴의 길이 상한 — 대안 묶음이 이보다 길면(긴 낱말 다섯) 앞보기 꼴로 짓는다
CODE_NOTE_STRIP = "strip"        # 조각 note.kind — 끝 문장부호를 떼고 찾았다
CODE_NOTE_LOOSE = "loose"        # 조각 note.kind — 정확히 맞는 줄은 없고 낱말이 모두 든 줄이다


def loose_words(q):
    """질의 → 「낱말이 모두 든 줄」 의 낱말(공백으로 가르고 낱말마다 끝 문장부호·따옴표를 뗀다, 겹침 없이). 둘 미만이면 []."""
    out = []
    for w in searchq.strip_punct(q).split():
        w = searchq.strip_punct(w)
        if w and w not in out:
            out.append(w)
    return out if len(out) >= 2 else []


def loose_pattern(words, word=False):
    """낱말이 차례 없이 모두 든 줄을 거는 정규식 → `(패턴, pcre)`. `word` 면 낱말 글자로 시작·끝나는 쪽에 `\\b` 를
    건다 — rg `-w` 는 패턴 전체의 앞뒤만 감싸 가운데 낱말은 경계를 안 본다."""
    def one(w):
        e = re.escape(w)
        if word and re.match(r"\w", w[0]):
            e = r"\b" + e
        if word and re.match(r"\w", w[-1]):
            e += r"\b"
        return e
    parts = [one(w) for w in words]
    if len(parts) <= LOOSE_PERM_MAX:
        pat = "|".join(".*".join(p) for p in itertools.permutations(parts))
        if len(pat) <= LOOSE_PAT_MAX:
            return pat, False
    return "^" + "".join(f"(?=.*{p})" for p in parts), True


def _word_spans(text, words, case):
    """줄 안 낱말 자리(문자 오프셋, 겹치지 않게 앞에서부터) — 대안 묶음의 rg 자리는 첫 낱말부터 끝 낱말까지 통째라
    낱말마다 다시 잰다. 대소문자는 rg 와 같은 규칙(`s` 구분, `i` 무시, 그 밖은 대문자가 있을 때만 구분)."""
    sens = case == "s" or (case not in ("s", "i") and any(w != w.lower() for w in words))
    hay = text if sens else text.lower()
    spans = []
    for w in words:
        needle = w if sens else w.lower()
        i = hay.find(needle)
        while i >= 0:
            spans.append((i, i + len(needle)))
            i = hay.find(needle, i + len(needle))
    spans.sort()
    out, last = [], -1
    for s, e in spans:
        if s >= last:
            out.append((s, e))
            last = e
    return tuple(out)


def code_grep(root, q, limit, head, *, partial=False, err=None, exact=False, runner=None, **kw):
    """흘려보내기 코드 갈래의 찾기(이슈 #1720 ①) → `(히트, 찾은 말, note)`. 처음 찾기는 `_grep_latest` 그대로이고, 다시
    찾기는 **0줄이고 정규식이 꺼졌을 때만** 돈다 — 맞는 줄이 있는 길(#1435 의 p95 53ms)은 한 번도 더 돌지 않는다.

    ⓐ 끝 문장부호·따옴표(`searchq.strip_punct`)를 떼서 달라졌으면 그 말로 다시 — 맞으면 보통 줄이고 `찾은 말` 이 뗀
    말이다(코드 화면 `q=` 가 그 글자를 짚게). note 는 `{"kind": "strip", "from", "to"}`.
    ⓑ 그래도 0줄이고 낱말이 둘 이상이면 낱말이 모두 든 줄(차례 무관, `loose_pattern`) — 대소문자·낱말 단위·마스크는 처음
    찾기와 같다. `찾은 말` 은 None, note 는 `{"kind": "loose", "words"}`. `exact`(`"…"` 접두)면 ⓑ 를 돌지 않는다.

    마감·취소 표식이 이미 섰으면 다시 찾지 않는다. 표식은 `_cancel_event()`(흘려보내기 기여자의 `ctx.stop`)다.

    `runner` 는 찾기 한 번(`_grep_latest` 와 같은 서명)이다 — None 이면 `_grep_latest`. 브랜치 기여자가 슬롯 찾기를 넣어
    같은 다시 찾기 규칙을 쓴다(이슈 #1722 D7). 그때 `root` 는 그 찾기가 읽는 것(브랜치 변경분 목록)이다."""
    run = runner or _grep_latest
    hits = run(root, q, limit, head, partial=partial, err=err, **kw)
    if hits or kw.get("regex") or (err and err[0]):
        return hits, q, None
    ev = _cancel_event()
    q2 = searchq.strip_punct(q)
    if q2 and q2 != q and not (ev and ev.is_set()):
        hits = run(root, q2, limit, head, partial=partial, err=err, **kw)
        if hits:
            return hits, q2, {"kind": CODE_NOTE_STRIP, "from": q, "to": q2}
    words = [] if exact else loose_words(q)
    if not words or (ev and ev.is_set()):
        return [], q, None
    pat, pcre = loose_pattern(words, word=bool(kw.get("word")))
    loose_kw = dict(kw, regex=True, word=False)
    hits = run(root, pat, limit, head, partial=partial, err=err, pcre=pcre,
               q_max=max(codecache.Q_MAX, LOOSE_PAT_MAX + 8 * len(words)), **loose_kw)
    case = kw.get("case") or "auto"
    hits = [(p, n, t, _word_spans(t, words, case)) for p, n, t, _sp in hits]
    return hits, None, ({"kind": CODE_NOTE_LOOSE, "words": words} if hits else None)


def search_all(q, limit=MAX_PER_KIND, *, code=True):
    """{갈래: [히트, …]}. 관제소 갈래(이슈·프로젝트·결정 로그·리포트·플러그인 파일 갈래)는 본문 색인 한
    번에서 갈래마다 `limit` 건씩 받는다(이슈 #1382 T5). 색인을 못 읽어도 나머지(코드 갈래)는 낸다 —
    그 사실은 관제소 카드의 안내(`_note`)가 말한다.

    `code=False` 면 코드 갈래를 아예 안 돈다 — `find_all` 의 관제소 탭은 코드를
    본문 탭에 맡기니, 여기서 또 돌면 같은 rg 가 한 질의에 두 번 돈다."""
    ts = terms(q)
    out = {k: [] for k in kinds()}
    if not ts:
        return out
    ck = textindex.console_kinds()
    try:
        res = _index_search(q, ck, limit=limit * len(ck), per_kind=limit)
    except Cancelled:
        raise
    except Exception as e:                                  # noqa: BLE001 — 관제소 갈래만 안내로 접는다
        _note(f"{INDEX_ERROR_NOTICE} — {type(e).__name__}: {e}")
        res = None
    if res is not None:
        notes, hits = index_notes(res, ck)
        for n in notes:
            _note(n)
        if not res.missing and not res.error:
            ids = [h for h in _id_hits(ts, ck) if not any(x.key == h.key for x in hits)]
            if ids and res.asof.get(textindex.KIND_ISSUE):
                hits = ids + hits
        pairs = [p for p in (_report_pair(h) for h in hits if h.kind == textindex.KIND_REPORT) if p]
        alive = _existing_reports(pairs)
        words = issue_words(hits)
        for h in hits:
            if h.kind == textindex.KIND_REPORT and _report_pair(h) not in alive:
                continue
            row = _console_row(h, words)
            # 색인의 원문을 되짚는 키와 이슈의 상태 낱말 — 통화의 찾기(`call_find`)가 발췌를 원문째 거른다(이슈 #20896)
            row["doc"], row["state"] = h.key, words.get(h.key, "")
            if row["kind"] in out and len(out[row["kind"]]) < limit:
                out[row["kind"]].append(row)
    if not code:
        return out
    try:
        out["코드"] = _code(q, limit)
    except Exception:                                       # noqa: BLE001
        out["코드"] = []
    return out

# ── 갈래 실행부 — 탭 8종(파일·타입·심볼·화면·본문·관제소·대화) ─────────────
#    이슈 #346 이 7종으로 열었고 #619 가 대화를 얹었다.

TABS = (("all", "전체"), ("file", "파일"), ("type", "타입"), ("symbol", "심볼"),
        ("screen", "화면"), ("text", "본문"), ("console", "관제소"), ("talk", "대화"))
# 전체 탭의 갈래별 상한 — 한 갈래가 화면을 채우면 나머지 갈래가 밀려난다.
ALL_CAPS = {"file": 5, "type": 5, "symbol": 5, "screen": 5, "text": 8,
            "console": 3, "talk": 5}
# 단일 탭일 때의 상한. 전체 탭이 아니면 그 갈래 하나뿐이라 넉넉히 준다.
TAB_CAP = 50
# 손잡이(좁히기·정규식·단어 단위·대소문자)가 듣는 탭. 본문 갈래만 rg 를 돌기
# 때문에 이 하나다 — 다른 탭에 칸을 내면 눌러도 결과가 안 바뀌는 손잡이가 된다.
CODE_TAB = "text"
# 이름 갈래 탭 → 색인 종류 글자. `searchq.KIND_TABS` 에서 **파생**한다 — 손으로
# 한 벌 더 두면 탭 알약이 고른 갈래와 실제로 돈 갈래가 어긋난다(searchq 머리말).
NAME_KINDS = {s: k for s, k in searchq.KIND_TABS.items()
              if k and k not in searchq.NAMED_KINDS}
# 대화 문서가 색인 상한(`TALK_DOCS_MAX`)이나 마감에 닿았을 때. **결과가 찬 채로도 내야 한다** — 이 잘림은
# "없음" 이 아니라 "다 못 봤음" 이다(독립 리뷰 C2).
TALK_CUT_NOTICE = "대화를 다 못 봤다 — 낱말을 좁히면 더 나온다"


# ── 코드 쪽 원천(이슈 #1381 ③) ─────────────────────────────────────────────
#
# 옛 꼴은 develop 과 SHA 가 **정확히 같은** 스냅샷만 읽었다. develop 은 하루 15~20번
# 바뀌고 돋보기는 스냅샷을 짓지 않으므로 코드 갈래가 상시 0건이었다(안내도 없이).
# 이제 셋으로 나눈다.
#   본문   latest-develop 워크트리(`config.CODE_LATEST_WORKTREE`)를 rg 로 직접 훑는다.
#   파일   develop 의 `git ls-tree -r --name-only`(develop SHA 로 메모).
#   이름   code-cache 스냅샷 가운데 develop 의 조상이면서 `rev-list --count <sha>..develop`
#          이 가장 작은 것의 `.symbols` 를 **낡은 채로** 쓰고 「기준 SHA, N커밋 뒤」를 단다.
#          고를 때 `codecache.load()` 를 부르지 않는다 — 읽을 때마다 `utime` 을 찍어 evict
#          순서를 흔든다. SHA 디렉터리 이름과 표지 파일 유무만 본다.
# 셋 다 원천 버전(develop SHA, code-cache 디렉터리 목록)이 키인 질의 경로 메모다 —
# 스냅샷·심볼 색인을 짓지 않는다(develop 의 심볼을 다시 짓는 일은 1단계 Indexer).

# 색인 없는 옛 스냅샷밖에 없을 때 이름 갈래가 내는 안내(spec D1). `find_all` 이
# `notice[탭]` 로 실어 보낸다 — 빈 목록만 주면 화면이 "없음" 과 "못 봤음" 을 못 가른다.
NO_INDEX_NOTICE = "색인 없음 — 다음 스냅샷부터"
NO_ANCESTOR_NOTICE = ("develop 의 조상인 코드 색인 스냅샷이 없다 — 타입·심볼·화면을 못 봤다"
                      "(/code 에서 develop 을 한 번 열면 생긴다)")
_NO_LATEST = "최신 develop 워크트리가 없다 — 코드 본문을 못 봤다"
_NO_FILES = "develop 파일 목록을 못 읽었다(git ls-tree 실패) — 파일을 못 봤다"
_PICK_MEMO = {}                    # (저장소 자리, sha, 후보 이름들) → (sha, 뒤처진 수, 조상 있음)
_INDEX_MEMO = {}                   # .symbols 경로 → (mtime_ns, Index) — 최근 하나만
_CODE_MEMO_LOCK = threading.Lock()


class _CodeSource:
    """한 질의의 코드 쪽 원천. 이름 갈래 재료는 부를 때 한 번만 만든다."""

    def __init__(self, spec, sha, text_root):
        self.spec, self.sha, self.text_root = spec, sha, text_root
        self._index = None

    def files(self):
        """develop 의 경로 목록. `ls-tree` 가 실패하면 None — 빈 목록과 갈라 안내를 낸다."""
        return _develop_files(self.spec["path"], self.sha)

    def text_head(self):
        """latest-develop 워크트리의 HEAD sha(못 읽으면 None). 본문 행의 줄 번호는 이 판의
        것이라, develop 과 다르면 링크를 이 sha 로 연다."""
        if self.text_root is None:
            return None
        rc, out, _err = gitlog._run(self.text_root, "rev-parse", "--verify", "--quiet", "HEAD")
        head = out.strip() if rc == 0 else ""
        return head if codecache.SHA40.match(head) else None

    def index(self):
        """`(Index 또는 None, 기준 sha, 뒤처진 커밋 수, 안내문)` — 안내문은 색인이 없을 때만."""
        if self._index is None:
            self._index = _symbol_index(self.spec["path"], self.sha)
        return self._index




def _code_source():
    """edge base 의 코드 원천 또는 None(저장소 미등록·ref 해석 실패 — 옛 `_snapshot` 과
    같은 판단). 한 질의에 **한 번만** 부른다 — git resolve 자식 프로세스가 붙는다."""
    spec = config.code_repo("edge")
    if spec is None:
        return None
    try:
        sha = gitlog.resolve(spec["path"], spec["base"])
    except (gitlog.NotFound, gitlog.GitError):
        return None
    return _CodeSource(spec, sha, codecache.latest_worktree(spec))


def _develop_files(repo_path, sha):
    """develop 판의 경로 목록 — `gitlog.tree_files` 한 벌을 쓴다(글 속 경로 링크 `textlinks` 와 나눈다, 이슈 #1638)."""
    return gitlog.tree_files(repo_path, sha)


def _snapshot_candidates():
    """심볼 색인 후보 `((sha, .symbols 경로), …)`(sha 순)와, 색인 없는 완성 스냅샷이 있었는지.

    자리는 둘이다 — code-cache 의 edge 스냅샷 가운데 완성됐고(`.files`) 색인이 있는(`.symbols`) 것, 그리고
    색인기가 develop 의 `git archive` 에서 지은 `SEARCH_DIR/symbols/<sha>.symbols`(이슈 #1382 T4). 같은 sha 면
    색인기 쪽을 쓴다. 디렉터리 이름과 표지 파일만 본다(`load()` 금지) — 짓지도 않는다(설계 9.2)."""
    found, bare = {}, False
    rdir = os.path.join(config.CODE_CACHE_ROOT, "edge")
    try:
        names = sorted(os.listdir(rdir))
    except OSError:
        names = []
    for name in names:
        if not codecache.SHA40.match(name):
            continue
        d = os.path.join(rdir, name)
        if not os.path.exists(os.path.join(d, codecache.FILES_NAME)):
            continue
        if os.path.exists(os.path.join(d, symbols.SYMBOLS_NAME)):
            found[name] = os.path.join(d, symbols.SYMBOLS_NAME)
        else:
            bare = True
    sdir = textindex.symbols_dir()
    try:
        built = os.listdir(sdir)
    except OSError:
        built = []
    for name in built:
        sha = name[:-len(textindex.SYMBOLS_SUFFIX)]
        if name.endswith(textindex.SYMBOLS_SUFFIX) and codecache.SHA40.match(sha):
            found[sha] = os.path.join(sdir, name)
    return tuple(sorted(found.items())), bare


def _pick_snapshot(repo_path, sha, cands):
    """후보 가운데 `sha` 의 조상이면서 뒤처진 커밋이 가장 적은 것 → `(sha 또는 None, 수)`.
    같은 수면 이름순 앞(결정성). 디렉터리 mtime 은 안 본다 — `load()` 의 utime 이 흔든다."""
    key = (repo_path, sha, cands)
    got = _PICK_MEMO.get(key)
    if got is not None:
        return got
    best = (None, 0)
    for c in cands:
        if c == sha:
            best = (c, 0)
            break
        rc, _o, _e = gitlog._run(repo_path, "merge-base", "--is-ancestor", c, sha)
        if rc != 0:
            continue
        try:
            n = int(gitlog._git(repo_path, "rev-list", "--count", f"{c}..{sha}").strip())
        except (gitlog.GitError, gitlog.NotFound, ValueError):
            continue
        if best[0] is None or n < best[1]:
            best = (c, n)
    with _CODE_MEMO_LOCK:
        if len(_PICK_MEMO) > 16:
            _PICK_MEMO.clear()
        _PICK_MEMO[key] = best
    return best


def _symbol_index(repo_path, sha):
    cands, bare = _snapshot_candidates()
    paths = dict(cands)
    pick, behind = _pick_snapshot(repo_path, sha, tuple(paths)) if paths else (None, 0)
    if pick is None:
        return None, None, 0, (NO_INDEX_NOTICE if bare and not cands else NO_ANCESTOR_NOTICE)
    path = paths[pick]
    try:
        mt = os.stat(path).st_mtime_ns
    except OSError:
        return None, None, 0, NO_ANCESTOR_NOTICE      # 고른 사이 evict 가 지웠다
    got = _INDEX_MEMO.get(path)
    if got is not None and got[0] == mt:
        return got[1], pick, behind, None
    ix = symbols.load(path)
    if ix is None:
        return None, None, 0, NO_INDEX_NOTICE
    with _CODE_MEMO_LOCK:
        _INDEX_MEMO.clear()
        _INDEX_MEMO[path] = (mt, ix)
    return ix, pick, behind, None


def stale_note(sha, behind):
    """낡은 이름 색인의 기준 표시(설계 B19) — develop 과 같으면 빈 글."""
    return f"기준 SHA {sha[:7]}, {behind}커밋 뒤" if sha and behind else ""


def _name_hits(query, kinds, limit, ix, spec, ref=None, note=""):
    """이름 갈래 행. `ref` 는 색인을 뽑은 스냅샷 sha(낡았을 때) — 줄 번호가 그 판의 것이라
    링크도 그 판으로 연다. 없으면 spec 의 base(`'develop'` 폴백은 설정과 링크를 가른다, 위생 29)."""
    base = spec["base"]
    out = []
    for h in ix.find(query.text, kinds=kinds, limit=limit):
        href = codeview.url("edge", ref or base, "blob", h.path, q=query.text) + f"#L{h.line}"
        out.append(_hit(h.kind, h.name, href,
                        detail=h.path + (f" · {note}" if note else ""),
                        sc=4 - h.tier, wbr=("detail",)))
    return out


def _file_hits(query, limit, files, spec):
    """파일 갈래 — develop 의 경로 목록(`ls-tree`)에서 부분문자열."""
    base = spec["base"]
    # `경로:숫자` 는 그 파일 그 줄로 바로(spec D6) — 줄이 있으면 href 에 붙인다.
    anchor = f"#L{query.line}" if query.line else ""
    paths = codecache.path_hits(types.SimpleNamespace(files=files or []), query.text,
                                limit=limit)
    return [_hit("파일", p.rsplit("/", 1)[-1],
                 codeview.url("edge", base, "blob", p) + anchor, detail=p, sc=1,
                 wbr=("detail",))
            for p in paths]


def _text_excludes():
    """latest-develop rg 에서 늘 빼는 것 — 스냅샷이 애초에 안 풀던 것과 같은 범위
    (`config.CODE_SNAPSHOT_EXCLUDE`·`_DIRS["edge"]`) + 워크트리의 `.git` 파일."""
    out = ["!/.git"]
    out += [f"!/{d}" for d in config.CODE_SNAPSHOT_EXCLUDE_DIRS.get("edge", ())]
    out += [f"!{g}" for g in config.CODE_SNAPSHOT_EXCLUDE]
    return tuple(out)


# 본문 행 제목에 남기는 경로 꼬리 조각 수. `/code` 검색이 폰에서 보이는 꼬리
# (`codeview._short_path` 의 `.ptail`)와 같은 세 조각이다 — 두 검색 화면이 같은
# 파일을 같은 이름으로 부르게.
TEXT_PATH_TAIL = 3


def _path_tail(p):
    """경로 → 꼬리 `TEXT_PATH_TAIL` 조각. 넘치면 앞을 `…/` 로 접는다(#760 G1-8)."""
    parts = p.split("/")
    if len(parts) <= TEXT_PATH_TAIL:
        return p
    return "…/" + "/".join(parts[-TEXT_PATH_TAIL:])


def _text_hits(query, limit, root, spec, opts=None, ref=None, note="", head=None):
    """본문 갈래 — latest-develop 워크트리(`root`)를 rg 로(이슈 #1381 ③). `ref` 는 워크트리
    HEAD 가 develop 과 다를 때의 그 sha — 줄 번호가 그 판의 것이라 링크도 그 판으로 연다.
    `head` 는 워크트리 HEAD — 무시 규칙에 가린 추적 파일 목록의 메모 키다(없으면 둘째 훑기를 건넌다)."""
    base = ref or spec["base"]
    o = opts or code_opts()
    hits = _grep_latest(root, query.text, limit, head, regex=o["regex"], globs=o["globs"],
                        case=o["case"], word=o["word"])
    # 내용으로 걸린 갈래에만 `q=` 를 싣는다(이슈 #390) — `_file_hits` 는 **경로**가
    # 걸린 것이라 그 낱말을 본문에서 짚어 봐야 대개 0줄이고, 0줄이면 뷰어가 괜히
    # 「이어받았는데 아무 데도 없다」 처럼 보인다.
    # 제목은 이름만이 아니라 경로 꼬리다(#760 G1-8) — `SKILL.md:22`·`LICENSE:9` 처럼
    # 저장소에 여럿인 이름은 눌러 보기 전엔 어느 파일인지 몰랐다. 상세 줄은 맞은
    # 줄이 쓰므로 경로는 제목 자리에 짧게 싣는다.
    return [_hit("본문", f"{_path_tail(p)}:{n}",
                 codeview.url("edge", base, "blob", p, q=query.text) + f"#L{n}",
                 detail=t.strip()[:160] + (f" · {note}" if note else ""), sc=1, wbr=("title",))
            for p, n, t, _sp in hits]


# 대화 갈래 1층이 색인에서 받는 대화 문서 상한(계획 T5). 문서 하나가 발화 하나라 세션으로 모으면 줄어든다 —
# 탭 상한(50행) × 세션당 줄(2) 의 두 배다. 넘으면 색인이 `cut` 을 세우고 화면이 「다 못 봤다」 를 말한다.
TALK_DOCS_MAX = TAB_CAP * TALK_SNIP_LINES * 2


def _talk_snip(text):
    """발화 스니펫의 표시 상한 — 색인 스니펫은 매치 중심이라 앞에서 잘라도 찾은 낱말이 남는다."""
    text = text or ""
    return text if len(text) <= TALK_LINE_MAX else text[:TALK_LINE_MAX] + "…"


def _talk_docs(q):
    """1층 — 본문 색인의 대화 문서(주입 표식 제외) → `(행 목록, 안내 또는 None)`. 원천이 짓는 중이거나 색인이
    없으면 0행과 그 안내다(계획 결정 3). 갱신은 부르지 않는다 — 캐시는 talk 타이머, 색인은 색인기 몫이다."""
    try:
        res = _index_search(q, (textindex.KIND_TALK,), limit=TALK_DOCS_MAX)
    except Cancelled:
        raise
    except Exception as e:                                  # noqa: BLE001 — 2층은 살아야 한다
        return [], f"{INDEX_ERROR_NOTICE} — {type(e).__name__}: {e}"
    notes, hits = index_notes(res, (textindex.KIND_TALK,))
    if res.missing or res.error or INDEX_BUILDING_NOTICE in notes:
        return [], notes[0]
    return hits, (TALK_CUT_NOTICE if res.cut else None)


def _talk_hits(query, limit):
    """대화 갈래 — **두 층**을 한 목록으로 합친다(이슈 #619 6단계).

    1층 본문 색인의 대화 문서(이슈 #1382): 발화 본문. 중간 문장까지 닿는다. 같은 글은 문서 하나이고
    가장 최근에 나온 세션 행에 한 번만 싣고 「같은 글 N개 세션」 을 단다(계획 결정 6) — 다른 세션 행에는
    다시 싣지 않는다. 주입 표식이 선 글(붙여 넣은 긴 글·되풀이된 안내문)은 기본으로 뺀다.
    2층 세션 제공자의 검색(`sessionref.get().search`, 지금은 mangru FTS5): 세션
    제목·요약·미리보기와 **도구 명령/경로/인자**. 제공자가 없으면 1층만 돈다.

    **둘이 서로를 대신하지 못한다.** 이 판의 발단인 「디버그」 범인을 찾은 단서
    (`디버그2`)는 발화가 아니라 도구 입력(Bash 명령) 안에 있었다 — 1층만 있으면
    그 물음엔 영영 답이 안 나오고, 2층만 있으면 "그때 내가 뭐라고 했더라"에 답이
    안 나온다. 같은 세션은 한 행으로 합친다.

    mangru 에 없는 세션(캐시가 더 신선한 경우)은 **링크 없이** 낸다 — 죽은 링크
    대신 링크 없음이다(`livediff._session_href` 와 같은 계약)."""
    ts = terms(query.text)
    if not ts:
        return [], None
    docs, notice = _talk_docs(query.text)
    _check_cancel()
    provider = sessionref.get()           # 던지면 감싸개가 빈 값으로 접는다
    fts = provider.search(query.text)
    _check_cancel()
    parents, snips, whens, copies = {}, {}, {}, {}
    for h in docs:
        sid = str(h.meta.get("sid") or "")
        if not sid:
            continue
        parents.setdefault(sid, h.meta.get("parent") or None)
        lines = snips.setdefault(sid, [])
        if len(lines) < TALK_SNIP_LINES:
            lines.append((str(h.meta.get("role") or ""), _talk_snip(h.snip)))
        if (h.when or "") > whens.get(sid, ""):
            whens[sid] = h.when or ""
        if h.copies > 1:
            copies[sid] = max(copies.get(sid, 1), h.copies)
    # **2층 몫을 먼저 자른다.** 두 층을 한 점수 축에 세우면 FTS 가 늘 두 배
    # 가중치라 상한을 통째로 먹고 1층 전용 세션이 0행이 된다(독립 리뷰 C1
    # 실측: `~합격선` 50행 중 캐시 전용 **0행**). 층마다 자리를 나눠 둔다.
    known = {str(f.get("session_id") or ""): f
             for f in fts[:max(1, limit // 2)]}
    sids = sorted(set(snips) | set(known))
    meta = provider.by_id(sids)
    badges = _issue_badges(sids)
    # 두 층은 **같은 급**이다 — 순서는 최근 활동(mangru 행이 없으면 그 글이 나온 시각) 순이다.
    out = [_talk_hit(sid, meta.get(sid) or known.get(sid) or {}, snips.get(sid) or [],
                     parents.get(sid), badges.get(sid), 1, when=whens.get(sid, ""),
                     copies=copies.get(sid, 1))
           for sid in sids if sid]
    return _top(out, limit), notice


def _issue_badges(sids):
    """세션 id → 그 세션이 붙은 이슈 번호 목록. `issue_session.bg_id` 는 **id8**
    이라 앞 8자로 맞춘다(그 표의 실행 키가 8자다 — `tracker.py` 스키마 주석)."""
    want = {str(s)[:8]: str(s) for s in sids if s}
    if not want:
        return {}
    out = {}
    try:
        conn = tracker.connect()
        try:
            for r in conn.execute(
                    "SELECT DISTINCT bg_id, issue_id FROM issue_session"
                    " WHERE bg_id <> '' ORDER BY issue_id"):
                sid = want.get(str(r["bg_id"]))
                if sid:
                    out.setdefault(sid, []).append(int(r["issue_id"]))
        finally:
            conn.close()
    except sqlite3.Error:
        return {}
    return out


def _talk_hit(sid, row, snip, parent, issues_, sc, when="", copies=1):
    """대화 한 행. `lines` 는 화면 전용 여분 칸이다(`_hit` 계약 + 두 줄). `copies` 는 이 행에 실은 글이 나온
    서로 다른 세션 수의 최댓값 — 2 이상이면 「같은 글 N개 세션」 을 단다(계획 결정 6)."""
    provider = sessionref.get()
    title = (provider.label(row) if row else "") or sid[:8]
    bits = []
    if row.get("git_repo"):
        bits.append(str(row["git_repo"]))
    if row.get("git_branch"):
        bits.append("⎇ " + str(row["git_branch"]))
    if row.get("is_subagent"):
        # 부모는 **전사 경로에만** 있던 정보다 — talk 캐시가 그걸 담아 둬서
        # 여기서 "누가 시킨 일인지" 가 나온다(`talk.parse_cache_rel`).
        bits.append(f"{parent[:8]} 세션의 서브에이전트" if parent else "서브에이전트")
    for n in (issues_ or []):
        bits.append(f"#{n}")
    if copies > 1:
        bits.append(f"같은 글 {copies}개 세션")
    h = _hit("대화", title, provider.href(sid) if row else "",
             detail=" · ".join(bits),
             when=str(row.get("last_activity_at") or "") or when, sc=sc)
    h["lines"] = snip
    return h


def _console_hits(query, limit):
    """기존 6갈래를 한 탭으로 접는다 — 값은 갈래명이 붙은 평평한 목록.
    코드 갈래는 본문 탭이 맡으니 여기선 돌리지 않는다(`code=False`)."""
    found = search_all(query.text, limit=limit, code=False)
    out = []
    for kind in kinds():
        if kind == "코드":
            continue
        out += found.get(kind, [])
    return out


def wanted_tabs(query, tab="all"):
    """접두와 탭이 고른 갈래(탭 슬러그 집합) — `find_all` 과 `/search/stream`(`searchstream.select`)이 같이
    쓴다. 두 벌로 두면 같은 접두가 두 화면에서 다른 갈래를 돈다(searchq 머리말 「파서는 한 곳」)."""
    only = query.kinds          # None=전체 · "console"·"talk" · 종류 글자
    want = {slug for slug, _l in TABS} - {"all"}
    if only in searchq.NAMED_KINDS:
        want = {only}
    elif only is not None:
        want = {s for s, k in NAME_KINDS.items() if set(k) & set(only)}
    elif query.path:
        want = {"file"}
    elif query.exact:
        want = {"text"}              # `"…"` 는 본문 정확 문자열(spec D6)
    if tab != "all":
        want &= {tab}
    return want


# ── 창 하나의 탭(이슈 #1409 계획 결정 12, UX 결정 7·42) ──────────────────────────
#
# `/search/stream`(새 창)의 탭 아홉 — 「문서」(관제소 문서·매뉴얼의 절, 이슈 #2203)는 「기록」 다음이고, 「이슈」(이슈 하나에
# 한 줄, 이슈 #20646)는 「전체」 다음이다. 「기록」은 이슈와 이슈 기록을 뺀 리포트·프로젝트·회의록·메모다. 옛
# `/search/hits` 와 지금 `/search` 페이지는 위의 `TABS` 여덟을 그대로 받는다 — 두 표를 따로 둔다(옛 조각이 새 이름을
# 몰라도 깨지지 않게). 옛 이름이 새 창에 오면 `OLD_TAB_REDIRECT` 로 옮긴다
# (페이지 주소의 302 는 페이지가 창 꼴로 바뀔 때 — T11 — 같은 표를 쓴다). 이름 탭 넷(file·name·rec·act)은 이름 색인
# 항목의 종류 이름과 같다. 문서 탭도 이름 색인 항목(문서 제목, 종류 `doc`)을 받는다.
WINDOW_TABS = (("all", "전체"), ("issue", "이슈"), ("file", "파일"), ("name", "코드 이름"), ("body", "본문"), ("rec", "기록"),
               ("doc", "문서"), ("talk", "대화"), ("act", "동작"))
OLD_TAB_REDIRECT = {"text": "body", "console": "rec", "type": "name", "symbol": "name", "screen": "name"}
NAME_TABS = ("file", "name", "rec", "act", "doc")
EXACT_TABS = frozenset({"issue", "rec", "doc", "talk"})   # 정확히 「"…"」 가 본문 탭으로 옮겨 가지 않는 탭(전체 탭은 이 넷과 본문)


def window_tab(tab):
    """새 창의 탭 이름 — 옛 이름은 새 이름으로, 모르는 이름은 `all`."""
    tab = OLD_TAB_REDIRECT.get(tab, tab)
    return tab if tab in dict(WINDOW_TABS) else "all"


def old_tab_location(q, tab):
    """옛 탭 이름이면 새 이름으로 가는 주소(`/search?q=…&tab=…`), 아니면 None — 302 의 Location(UX 결정 42)."""
    new = OLD_TAB_REDIRECT.get(tab)
    if new is None:
        return None
    return "/search?" + urllib.parse.urlencode({"q": q or "", "tab": new})


def stream_tabs(query, tab="all"):
    """접두와 탭이 고른 새 창의 탭 집합 — `wanted_tabs` 의 새 이름 판(파서는 `searchq` 한 곳)."""
    only = query.kinds
    want = {slug for slug, _l in WINDOW_TABS} - {"all"}
    if only == "console":
        want = {"rec"}
    elif only == "talk":
        want = {"talk"}
    elif only == "act":
        want = {"act"}
    elif only is not None:
        want = {"name"}                  # 종류 글자(`#` TMFD, `@` SX) — 코드 이름
        if query.anno:
            want.add("body")             # `@Scheduled` — 화면 이름에 코드 본문 애너테이션을 더한다(이슈 #1435 D5)
    elif query.path:
        want = {"file"}
    elif query.exact:
        # 기록을 정확히 찾는 길이 남게 그 탭에서 찾는다(이슈 #20646). 창은 파일·코드 이름·동작 탭만 본문 탭으로 옮긴다
        want = {"body"} | EXACT_TABS
    tab = window_tab(tab)
    if tab != "all":
        want &= {tab}
    return want


def find_all(query, tab="all", opts=None):
    """{탭 슬러그: [히트]} + `notice`({탭 슬러그: 안내문}). `query` 는 `searchq.Query`.

    접두가 갈래를 좁힌다 — `#` 은 이름 갈래만, `?` 는 관제소만, `/` 는 파일만,
    `"…"` 는 본문만(독립 리뷰 Important 1 — 파서만 알고 실행부가 안 읽던 접두).
    안 도는 갈래는 부르지도 않는다(본문 rg 가 제일 비싸다). 결과는 질의만의
    함수다 — 같은 질의를 두 번 치면 같은 것이 나온다.

    코드 원천(`_code_source`)은 여기서 **한 번** 열어 갈래에 넘긴다(이슈 #1381 ③).
    이름 색인이 없으면 이름 갈래는 빈 목록 + `notice` 안내, latest-develop 이
    없으면 본문 갈래가 빈 목록 + `notice` 안내다 — 조용한 0건은 없다(B19). 이름
    색인이 develop 보다 낡았으면 `asof`({탭: 「기준 SHA, N커밋 뒤」})를 싣는다.
    저장소가 등록되지 않았거나 ref 가 안 풀리면 코드 쪽 갈래 모두 빈 목록이다.

    더 새 요청이 이 요청을 밀어내면(`cancel_begin`) 갈래 사이에서 `Cancelled` 로 멈춘다.

    `opts` 는 `code_opts()` 가 URL 에서 읽은 손잡이다. 듣는 갈래는 rg 를 도는
    본문 하나뿐 — 이름·파일 갈래는 색인과 경로 목록이라 좁힘·대소문자가 낼 자리가
    없다. 안 주면 기본값(`/code` 의 기본과 같은 값)이다."""
    out = {slug: [] for slug, _label in TABS}
    out["notice"] = {}
    out["asof"] = {}            # {탭: 기준 표시} — 낡은 색인에서 나온 갈래(행이 있어도 낸다, B19)
    if not (query.text or "").strip():
        return out
    want = wanted_tabs(query, tab)
    caps = ALL_CAPS if tab == "all" else {k: TAB_CAP for k in ALL_CAPS}
    code_tabs = want & ({"file", "text"} | set(NAME_KINDS))
    src = _code_source() if code_tabs else None
    if src is not None:
        _check_cancel()
        if "file" in want:
            files = src.files()
            if files is None:
                out["notice"]["file"] = _NO_FILES
            else:
                out["file"] = _file_hits(query, caps["file"], files, src.spec)
        if want & set(NAME_KINDS):
            ix, ref, behind, why = src.index()
            note = stale_note(ref, behind)
            for slug, kinds in NAME_KINDS.items():
                if slug not in want:
                    continue
                _check_cancel()
                if ix is None:
                    out["notice"][slug] = why
                    continue
                out[slug] = _name_hits(query, kinds, caps[slug], ix, src.spec,
                                       ref=ref if behind else None, note=note)
                if note:
                    out["asof"][slug] = note
        if "text" in want:
            _check_cancel()
            if src.text_root is None:
                where = config.CODE_LATEST_WORKTREE or os.path.join(
                    src.spec["path"], ".worktrees", "latest-develop")
                out["notice"]["text"] = f"{_NO_LATEST} ({where})"
            else:
                head = src.text_head()
                ref = head if head and head != src.sha else None
                note = f"기준 SHA {head[:7]} — develop 과 다른 판" if ref else ""
                out["text"] = _text_hits(query, caps["text"], src.text_root, src.spec, opts,
                                         ref=ref, note=note, head=head)
                if note:
                    out["asof"]["text"] = note
    _check_cancel()
    if "console" in want:
        token = _NOTES.set([])
        try:
            out["console"] = _console_hits(query, caps["console"])
            # 「못 봤음」 안내 — 행이 있으면 카드 머리(`asof`), 없으면 카드 자리 그 자체(`notice`)다. 행 없이
            # `asof` 에만 두면 전체 탭에서 카드가 안 서 조용한 0건이 된다(B19).
            if _NOTES.get():
                out["asof" if out["console"] else "notice"]["console"] = " · ".join(_NOTES.get())
        finally:
            _NOTES.reset(token)
    _check_cancel()
    if "talk" in want:
        # 갈래 하나가 죽어도 나머지는 낸다 — mangru DB 가 없는 머신에서도
        # /search 가 통째로 "검색 실패" 가 되면 안 된다(`search_all` 과 같은 계약).
        try:
            out["talk"], why = _talk_hits(query, caps["talk"])
            if why:
                out["notice"]["talk"] = why
        except Cancelled:
            raise
        except Exception:                               # noqa: BLE001
            out["talk"] = []
    return out


# ── 화면 — 탭 알약·접두 안내·`#hits` 조각(이슈 #346, spec §3.2) ──────────────
#
# 입력은 `id="codeq"` 다 — `ui.CODE_JS` 가 그 id 에만 붙어 타이핑마다 `data-hits`
# 로 조각을 받아 `#hits` 를 갈아 끼운다(/code 와 같은 계약, 한 화면에 입력은
# 하나). 탭은 숨은 `#codetab` 이 조각 요청에 실어 보내고, 알약을 누르면 `?tab=`
# 로 전체 문서를 다시 받는다 — 상태가 URL 에 있어 새로고침·공유가 같은 결과다.

def code_opts(q=None):
    """URL 손잡이(`c`·`w`·`g`·`mode`) → 사전. **이름도 파싱도 `/code` 것을 그대로
    쓴다** — 두 화면의 문법이 갈리면 이어보기가 손잡이를 잃는다. 그래서 파서를 새로
    쓰지 않고 `codeview` 의 것을 부른다(문법의 출처를 하나로 둔다).

    `q` 는 `urllib.parse.parse_qs` 가 낸 사전이다. 안 주면 기본값 — 이 조각은
    400 을 내지 않는 계약이라(AJAX 로 갈아 끼운다) 모르는 값은 기본으로 접힌다."""
    q = q or {}
    o = codeview._opts_param(q)
    return {"case": o["case"], "word": o["word"],
            "globs": codeview._globs_param(q),
            "regex": (q.get("mode") or [""])[0] == "re"}


def _code_controls(tab, o):
    """코드 탭의 손잡이 칸. id 는 `/code` 와 **같다** — `ui.CODE_JS` 가 그 id 로
    값을 모으고 이벤트를 걸어 두어, 여기에 칸만 두면 JS 를 한 줄도 안 쓴다.

    `.codebar` 를 그대로 쓴다(새 클래스를 만들지 않는다) — `.codebar #codeg` 의
    폭 규칙이 그 조상에 달려 있다."""
    if tab != CODE_TAB:
        return ""
    return ('<div class="codebar">'
            f'<input type="search" id="codeg" name="g" value="{ui.esc(",".join(o["globs"]))}" '
            'placeholder="좁히기 — *.java, !docs/**" autocomplete="off">'
            '<label class="opt"><input type="checkbox" id="codere" name="mode" value="re"'
            f'{" checked" if o["regex"] else ""}> 정규식</label>'
            '<label class="opt"><input type="checkbox" id="codeword" name="w" value="1"'
            f'{" checked" if o["word"] else ""}> 단어 단위</label>'
            '<select id="codecase" name="c">'
            '<option value="">대소문자 자동</option>'
            f'<option value="s"{" selected" if o["case"] == "s" else ""}>구분</option>'
            f'<option value="i"{" selected" if o["case"] == "i" else ""}>무시</option>'
            '</select></div>')


def _code_g(globs):
    """경로 칸 값 → `/code` 가 읽는 rg glob 꼴. 이 페이지는 경로 말 규칙(이슈 #1720 15.1)으로 찾으므로, 원래 말을
    그대로 넘기면 `/code` 가 rg glob 으로 읽어 다른 파일을 고른다(흘려보내기 `searchstream._code` 와 같은 처리)."""
    scope = codecache.path_scope(globs)
    return ",".join(scope.globs) if scope else ""


def _continue_link(q, o):
    """`/code` 로 이어보는 꼬리. 손잡이를 **하나도 안 흘리고** 옮긴다 — 값이 빠지면
    같은 낱말이 저쪽에서 다른 결과를 내 '이어보기' 가 거짓말이 된다.

    `#hits` 조각 **안**에 둔다: 조각은 글자마다 갈아 끼워지므로, 밖에 두면 링크가
    첫 질의에 굳어 지금 친 낱말과 어긋난다. `url()` 이 빈 값을 떨어내 기본 상태면
    파라미터가 안 붙는다."""
    href = continue_href(q, o)
    if not href:
        return ""
    return f'<p class="meta"><a href="{ui.addr(ui.esc(href))}">/code 에서 이어보기</a></p>'


def continue_href(q, o):
    """`/code` 로 이어보는 주소(손잡이 넷을 다 싣는다), edge 저장소가 없으면 빈 글. 옛 조각의 꼬리(`_continue_link`)와
    검색 창 페이지 꼴의 「/code 에서 이어보기」(`/search/code` 의 302, 이슈 #20137)가 이 한 곳을 쓴다 — 경로 칸 값을 rg
    glob 으로 옮기는 규칙(`_code_g`)이 서버에만 있어, 화면 스크립트가 주소를 따로 지으면 두 벌이 갈린다."""
    spec = config.code_repo("edge")
    if spec is None:
        return ""
    return codeview.url("edge", spec["base"], q=q,
                        mode="re" if o["regex"] else "",
                        g=_code_g(o["globs"]),
                        c=o["case"] if o["case"] != "auto" else "",
                        w="1" if o["word"] else "")


def continue_location(raw_q, qs):
    """`/search/code?q=…&c=…&w=…&g=…&mode=…` 의 302 Location — 질의는 검색 창과 같은 파서로 읽어 본문(`text`)만
    넘긴다(옛 조각 꼬리와 같다). edge 저장소가 없으면 None(라우트가 404)."""
    return continue_href(searchq.parse(raw_q or "").text, code_opts(qs)) or None


# 번호 꼴 질의 판정 원문(이슈 #1381 B24) — 화면 스크립트가 이 꼴이면 빠른 조각(`jump=1`)을
# 먼저 받는다. 정본은 `jump.PATTERNS`·`jump.BARE`(파이썬과 자바스크립트가 같이 읽는 꼴만 쓴다).
_JUMP_RES = json.dumps([src for _k, src, _lab in jump.PATTERNS] + [jump.BARE])


def _form(q, tab, opts=None):
    o = opts or code_opts()
    return (f'<div class="card"><form action="{ui.base()}/search" method="get">'
            f'<input type="hidden" id="codetab" name="tab" value="{ui.esc(tab)}">'
            '<div class="searchbar">'
            f'<input type="search" id="codeq" name="q" value="{ui.esc(q or "")}" '
            f'maxlength="{codecache.Q_MAX}" '
            f'data-hits="{ui.base()}/search/hits" data-jump="{ui.esc(_JUMP_RES)}" '
            'autocomplete="off" autofocus enterkeyhint="search" '
            'placeholder="이름·본문·이슈 — 한 줄로 다 찾는다">'
            f'<button type="submit" class="btn" aria-label="찾기">{ui.icon("search")}</button></div>'
            + _code_controls(tab, o) + '</form>'
            '<p class="meta">'
            '<code>#</code> 심볼 · <code>#12</code> 이슈 · <code>/</code> 경로 · <code>@</code> 화면 · '
            '<code>?</code> 관제소 · <code>"…"</code> 정확 · <code>파일:줄</code>'
            '</p></div>')


def _tabs(q, tab):
    out = []
    for slug, label in WINDOW_TABS:
        on = " on" if slug == tab else ""
        href = f'/search?q={urllib.parse.quote(q or "")}&tab={slug}'
        out.append(f'<a class="chip{on}" href="{ui.addr(ui.esc(href))}"'
                   + (' aria-current="true"' if on else "")
                   + f'>{ui.esc(label)}</a>')
    return f'<div class="chips scrollx" data-tabs>{"".join(out)}</div>'   # 본문 ← → 로 탭 전환(#1179)


def _path_html(text):
    """경로 한 칸 — 이스케이프한 뒤 「/」 뒤마다 `<wbr>`(#760 G1-4).

    `.row-detail` 은 `word-break:break-word` 라 경로에서 첫 줄바꿈 기회가 하이픈이다 —
    폰 390 에서 첫 줄에 `webapp-` 한 조각만 서고 나머지는 글자 중간에서 또 끊겨 경로
    하나가 세 줄이었다. 「/」 는 줄바꿈 기회가 아니어서 생긴 일이라 거기에 기회를
    준다(`/code` 의 `.hits-path` 처럼 `break-all` 로 가면 낱말 한가운데서 끊긴다)."""
    return ui.esc(text).replace("/", "/<wbr>")


def _hit_rows(hits, kinds=False):
    """한 줄로 줄인다 — 지금 카드는 4~5줄이라 폰 한 화면에 5건뿐이다.

    `kinds` 면 제목 앞에 갈래 배지를 단다(#760 G1-6) — 관제소 카드는 이슈·프로젝트·
    결정 로그·리포트·회의록·메모를 한 목록에 섞어, 누르면 어디로 가는지가 행에
    안 보였다. 다른 카드는 카드 제목이 곧 갈래라 달지 않는다."""
    out = []
    for h in hits:
        wbr = h.get("wbr") or ()
        name = _path_html(h["title"]) if "title" in wbr else ui.esc(h["title"])
        detail = _path_html(h["detail"]) if "detail" in wbr else ui.esc(h["detail"])
        badge = f'<span class="badge">{ui.esc(h["kind"])}</span> ' if kinds else ""
        out.append(
            f'<a class="row" href="{ui.addr(ui.esc(h["href"]))}"><div class="row-main">'
            f'<div class="row-name">{badge}{name}</div>'
            f'<div class="row-detail">{detail}'
            + (f' · {ui.ts(h["when"])}' if h["when"] else "")
            + '</div></div></a>')
    return "".join(out)


def _talk_rows(hits):
    """대화 행 — 발화 두 줄이 붙는다. 한 줄로 줄이면 이 갈래의 값이 없어진다:
    "그때 내가 뭐라고 했더라" 에 답하는 것이 발화 본문 자체다.

    mangru 가 아직 못 걷은 세션은 `href` 가 비어 있다 — 그때는 `<a>` 가 아니라
    `<div>` 로 낸다. 빈 `href` 의 링크는 눌리면 같은 화면을 다시 부르고, 사람은
    "왜 안 열리지" 를 두 번 누르고 나서야 안다."""
    out = []
    for h in hits:
        body = (f'<div class="row-name">{ui.esc(h["title"])}</div>'
                f'<div class="row-detail">{ui.esc(h["detail"])}'
                + (f' · {ui.ts(h["when"])}' if h["when"] else "") + '</div>'
                + "".join(
                    f'<div class="row-detail talkline">'
                    f'<span class="who">{ui.esc(_TALK_WHO.get(role, role))}</span>'
                    f'<span>{ui.esc(text)}</span></div>'
                    for role, text in (h.get("lines") or [])))
        if h["href"]:
            out.append(f'<a class="row" href="{ui.addr(ui.esc(h["href"]))}">'
                       f'<div class="row-main">{body}</div></a>')
        else:
            out.append(f'<div class="row"><div class="row-main">{body}'
                       f'<div class="row-detail">'
                       f'{ui.esc("세션 색인에 아직 없다 — 링크 없음")}</div>'
                       f'</div></div>')
    return "".join(out)


def _talk_note():
    """대화 카드 머리의 신선도 **두 줄**. 한 줄로 합치지 마라 — 두 층의 색인
    주기가 다르다. 대화 문서는 본문 색인기가 talk 캐시(관제소 timer 가 10분마다 짓는다)의 늘어난
    꼬리를 30초마다 들이지만 mangru FTS 는 agmon 엔진이 쥐고 있어(관제소의 `mangru-pull.timer` 는
    월요일 10:00 의 vendor 소스 갱신이지 색인이 아니다) 몇 시간씩 뒤처진다. 갈라 적어야 "오늘 세션이
    발화로만 잡히는" 정상 현상이 버그로 안 보인다."""
    try:
        st = textindex.status()
    except Exception:                                   # noqa: BLE001
        st = {"missing": True}
    talk_src = (st.get("sources") or {}).get(textindex.source_of(textindex.KIND_TALK)) or {}
    if st.get("missing"):
        a = "대화 색인 없음 — 본문 색인이 아직 없다"
    elif talk_src.get("asof"):
        a = f'대화 색인 {ui.ts(talk_src["asof"])} · 세션 {st.get("talk_sessions", 0)}개'
    else:
        a = "대화 색인을 짓는 중이다 — 첫 기동은 3분쯤"
    fts = sessionref.get().index_seen()
    b = f'세션 색인 {ui.ts(fts)}' if fts else '세션 색인 없음(mangru)'
    return f'<p class="meta">{a}</p><p class="meta">{b}</p>'


def _card(label, inner, count=None):
    head = (f'<span class="card-title">{ui.esc(label)}</span>'
            + (ui.pill("idle", str(count)) if count is not None else ""))
    return f'<div class="card"><div class="card-head">{head}</div>{inner}</div>'


def _capped(slug, hits):
    """전체 탭에서 이 갈래가 상한에 닿았나(#760 G1-7). 관제소는 갈래마다 상한이라
    (`_console_hits` → `search_all(limit=…)`) 합계가 아니라 **갈래 하나라도** 상한에
    닿았는지를 본다 — 합계로 재면 이슈 2·프로젝트 1 도 「잘렸다」가 된다."""
    cap = ALL_CAPS.get(slug)
    if not cap:
        return False
    if slug == "console":
        per = {}
        for h in hits:
            per[h["kind"]] = per.get(h["kind"], 0) + 1
        return max(per.values(), default=0) >= cap
    return len(hits) >= cap


def _jump_card(q, tab):
    """번호 후보 카드와 곧장 갈 대상(이슈 #835) — 전체 탭에서만. 카드 하나 때문에
    조각이 죽으면 안 된다."""
    if tab != "all":
        return "", None
    try:
        targets, uniq = jump.lookup(q)
        return jump.card_html(targets), uniq
    except Exception:                                   # noqa: BLE001
        return "", None


def _hits_root(uniq, inner, partial=False):
    attrs = "" if uniq is None else f' data-go="{ui.addr(ui.esc(uniq.href))}"'
    if partial:
        attrs += ' data-partial="1"'
    return f'<div id="hits"{attrs}>{inner}</div>'


def render_hits(q, tab, opts=None, jump_only=False):
    """`#hits` 뿌리 **하나짜리 조각**. 전체 문서를 내면 JS 스왑이 빈 화면이 된다.

    빈 질의는 최근 항목(spec D7). 갈래는 `find_all` 이 낸 순서(TABS)대로 카드
    하나씩이고, 색인 없음 안내(`notice`)는 그 갈래 카드 자리에 문장으로 낸다 —
    빈 목록으로 뭉개면 "없음" 과 "못 봤음" 이 같아진다. 낡은 색인의 기준 표시
    (`asof`)는 행이 있어도 카드 머리에 낸다(B19).

    `jump_only` 면 바로 가기 카드만 담은 **빠른 조각**이다(이슈 #1381 결정 1, B24) —
    `find_all` 을 부르지 않는다. 번호 꼴 질의에서 화면이 이것을 먼저 그리고 전체
    조각으로 바꾼다. 전체 조각의 결과는 이 갈래가 있든 없든 같다."""
    tab = tab if tab in dict(TABS) else "all"   # 조각 경로는 render_page 의 가드를 우회한다(위생 30)
    o = opts or code_opts()
    query = searchq.parse(q)
    if not (query.text or "").strip():
        if jump_only:
            return _hits_root(None, "", partial=True)
        rows = _hit_rows(recent_items())
        inner = _card("최근", f'<div class="rows">{rows}</div>') if rows else ""
        return f'<div id="hits">{inner}</div>'
    card, uniq = _jump_card(q, tab)
    if jump_only:
        return _hits_root(uniq, card, partial=True)
    found = find_all(query, tab, o)
    notice = found.get("notice") or {}
    asof = found.get("asof") or {}
    labels = dict(TABS)
    body = []
    for slug, _label in TABS:
        if slug == "all":
            continue
        hits = found.get(slug) or []
        # 대화 카드만 전용 행이다 — 발화 두 줄과 신선도 두 줄이 일반 행 틀에
        # 안 들어간다. 신선도는 **결과가 없을 때도** 내야 값이 있다("왜 안
        # 잡히지" 의 답이 대개 '색인이 아직 안 돌았다' 라서).
        pre = _talk_note() if slug == "talk" else ""
        # 잘림 안내는 대화 갈래만 **행이 찬 채로도** 낸다. 다른 탭은 아래
        # `elif` 가 "결과 0건 + 안내" 로만 쓰므로 그 분기를 건드리지 않는다.
        if slug == "talk" and hits and slug in notice:
            pre += f'<p class="meta">{ui.esc(notice[slug])}</p>'
        if slug in asof:
            pre += f'<p class="meta">{ui.esc(asof[slug])}</p>'
        rows = (_talk_rows(hits) if slug == "talk"
                else _hit_rows(hits, kinds=slug == "console"))
        if hits:
            # 전체 탭의 갈래는 상한(`ALL_CAPS`)에서 잘린다 — 잘린 목록 길이를 그대로
            # 알약에 내면 파일 5건만 맞은 줄 알고 멈춘다(#760 G1-7). 상한에 닿았으면
            # `N+` 와 그 탭으로 가는 꼬리를 단다(홈 「최근 처리」의 `+` 와 같은 규칙 —
            # 모르면 `+` 쪽이 맞다).
            more = tab == "all" and _capped(slug, hits)
            tail = ""
            if more:
                href = f'/search?q={urllib.parse.quote(q or "")}&tab={slug}'
                tail = f'<p class="meta"><a href="{ui.addr(ui.esc(href))}">더 보기 →</a></p>'
            body.append(_card(labels[slug],
                              pre + f'<div class="rows">{rows}</div>' + tail,
                              count=f"{len(hits)}+" if more else len(hits)))
        elif slug in notice:
            body.append(_card(labels[slug],
                              pre + f'<p class="meta">{ui.esc(notice[slug])}</p>'))
        elif slug == "talk" and tab == "talk":
            body.append(_card(labels[slug], pre + ui.empty("맞는 발화가 없다")))
        elif slug in asof and tab == slug:
            # 낡은 색인에서 0건 — 그 탭만 보는 사람에겐 기준을 같이 말한다(조용한 0건 금지)
            body.append(_card(labels[slug], pre + ui.empty("맞는 게 없다")))
    if not body and not card:
        body.append(f'<div class="card">{ui.empty("맞는 게 없다")}</div>')
    if tab == CODE_TAB:
        body.append(_continue_link(query.text, o))
    return _hits_root(uniq, card + "".join(body))


# 페이지 꼴(이슈 #1409 T11, UX 결정 41·42) — `/search` 는 검색 창과 같은 부품(`web/searchwin.js`)을 페이지 안에 높게
# 놓는다. 서버는 그 부품이 설 자리(`data-swpage`, 질의·새 탭 이름)와 스크립트 없이 읽히는 옛 조각을 같이 낸다 — 창이
# 서면 옛 조각을 걷는다. 옛 조각은 옛 탭 표로 찾으므로 새 탭 이름을 그 표의 가장 가까운 이름으로 옮긴다(`act` 는 옛
# 표에 없어 전체다). 탭 알약은 새 일곱 이름이다 — 옛 이름 주소는 라우트가 302 로 새 이름에 보낸다.
_PAGE_OLD_TAB = {"all": "all", "issue": "console", "file": "file", "name": "type", "body": "text", "rec": "console", "talk": "talk",
                 "act": "all"}


def render_page(q, tab="all", opts=None):
    q = (q or "").strip()
    old = tab if tab in dict(TABS) else None
    wtab = window_tab(tab)
    old = old or _PAGE_OLD_TAB[wtab]
    o = opts or code_opts()
    # `data-cont` — 본문 탭 끝 「/code 에서 이어보기」를 세울지(edge 저장소가 있을 때만, 옛 조각 꼬리와 같은 조건)
    cont = " data-cont" if config.code_repo("edge") is not None else ""
    body = (f'<div class="swpage" data-swpage{cont} data-q="{ui.esc(q)}" data-tab="{ui.esc(wtab)}">'
            f'<div class="swfallback">{_form(q, old, o)}{_tabs(q, wtab)}{render_hits(q, old, o)}</div></div>')
    # 머리에는 제목만 선다(이슈 #2308 판단 1·2) — 질의는 바로 아래 찾기 칸이 들고 있어 머리 부제 「"질의"」는 같은 글의 반복이었다.
    return ui.page("검색", body, active="/search")


# ── 빈 질의의 최근(spec D7) — 열람 기록 + 최근 커밋이 만진 파일 두 층 ──────────

def touch_recent(repo, path):
    """blob 을 열 때 한 줄 남긴다. 실패는 삼킨다 — 보기가 기록 때문에 죽으면 안 된다."""
    try:
        conn = tracker.connect()
        try:
            conn.execute(
                "INSERT INTO code_recent(repo, path, at) VALUES(?,?,?) "
                "ON CONFLICT(repo, path) DO UPDATE SET at=excluded.at",
                (repo, path, datetime.datetime.now().isoformat(timespec="seconds")))
            conn.commit()
        finally:
            conn.close()
    except Exception:                                   # noqa: BLE001
        pass


def _recent_opened(limit):
    try:
        conn = tracker.connect()
        try:
            rows = conn.execute(
                "SELECT path, repo, at FROM code_recent ORDER BY at DESC LIMIT ?",
                (limit,)).fetchall()
        finally:
            conn.close()
    except Exception:                                   # noqa: BLE001
        return []
    # 링크는 저장된 저장소를 따른다 — edge 로 고정하면 claude-home blob 을 연 기록이
    # /code/edge/develop/blob/<claude-home 경로> 로 가서 404 거나 다른 파일이다.
    # 모르는 저장소(설정에서 빠진 키)는 행을 건너뛴다 — merge_repo 는 fail-closed 라
    # 기본값으로 눕히지 않는다.
    out = []
    for p, repo, at in rows:
        spec = config.code_repo(repo)
        if spec is None:
            continue
        out.append(_hit("최근", p.rsplit("/", 1)[-1],
                        codeview.url(repo, spec["base"], "blob", p), detail=p, when=at,
                        wbr=("detail",)))
    return out


def _recent_committed(limit):
    """열람 기록이 비어 있는 동안의 대용이자, 그 뒤에도 함께 보이는 층."""
    spec = config.code_repo("edge")
    if spec is None:
        return []
    try:
        raw = gitlog._git(spec["path"], "log", "-n", "30", "--name-only",
                          "--format=", spec["base"])
    except (gitlog.GitError, gitlog.NotFound):
        return []
    seen, out = set(), []
    for line in raw.splitlines():
        p = line.strip()
        if not p or p in seen:
            continue
        seen.add(p)
        out.append(_hit("바뀜", p.rsplit("/", 1)[-1],
                        codeview.url("edge", spec["base"], "blob", p), detail=p,
                        wbr=("detail",)))
        if len(out) >= limit:
            break
    return out


def recent_items(limit=10):
    out = _recent_opened(limit)
    have = {h["detail"] for h in out}
    for h in _recent_committed(limit):
        if len(out) >= limit:
            break
        if h["detail"] not in have:
            out.append(h)
    return out


# ── 지난 질의(이슈 #380 Task 7) — `/code` 빈 질의 화면이 되돌려준다 ───────────

QUERY_RECENT_MAX = 20           # 표에 남기는 지난 질의 수(읽기 쪽 limit 과 별개다)
QUERY_PREFIX_WINDOW_SEC = 120   # 이 안에 적힌 접두는 다음 글자가 흡수한다(아래 이유)


def touch_query(repo, ref, q, opts):
    """검색 한 번을 한 줄 남긴다. 같은 (저장소, 질의)는 갱신(PK 충돌 → REPLACE).

    실패는 삼킨다 — 검색이 기록 때문에 죽으면 안 된다(`touch_recent` 와 같은 계약).
    빈 질의·공백만은 기억할 것이 없어 그냥 돌아간다."""
    q = (q or "").strip()[:codecache.Q_MAX]
    if not q:
        return
    try:
        now = int(time.time())
        conn = tracker.connect()
        try:
            # `/code` 히트 조각은 **글자마다** 다시 온다(150ms 디바운스) — 접두를 그대로
            # 두면 표 스무 칸이 한 낱말의 접두로 찬다(실측: `getName` 다섯 글자에 g·ge·
            # get·getN·getName 다섯 행). 창 안에 같은 저장소로 적힌 **접두**는 다음
            # 글자가 흡수한다. 창(2분)이 있어야 어제 찾은 `get` 이 오늘의 `getName` 에
            # 안 먹힌다 — 그건 흡수가 아니라 유실이다.
            conn.execute(
                "DELETE FROM code_query_recent WHERE repo=? AND ts>=? "
                "AND length(q)<length(?) AND substr(?,1,length(q))=q",
                (repo, now - QUERY_PREFIX_WINDOW_SEC, q, q))
            conn.execute(
                "INSERT OR REPLACE INTO code_query_recent(repo, ref, q, opts, ts) "
                "VALUES(?,?,?,?,?)",
                (repo, ref, q, json.dumps(opts or {}, sort_keys=True), now))
            # 상한은 **rowid** 로 자른다. `ts` 는 초 단위라 한 초에 여러 건이 들어오면
            # `WHERE ts NOT IN (… ORDER BY ts DESC LIMIT 20)` 의 부분질의가 같은 값을
            # 스무 번 내놓아 `NOT IN` 이 한 행도 안 맞는다(실측: 한 초에 30건 → 30행이
            # 그대로 남는다. 읽기 쪽 limit 이 그것을 가려 그물도 헛돈다).
            # REPLACE 는 옛 행을 지우고 새 rowid 로 넣으므로 rowid 순서가 곧 최근 순서다.
            conn.execute(
                "DELETE FROM code_query_recent WHERE rowid NOT IN "
                "(SELECT rowid FROM code_query_recent ORDER BY ts DESC, rowid DESC LIMIT ?)",
                (QUERY_RECENT_MAX,))
            conn.commit()
        finally:
            conn.close()
    except Exception:                                   # noqa: BLE001
        pass


def recent_queries(limit=10):
    """지난 질의를 최근 순으로. 같은 초에 든 것은 나중에 넣은 것이 앞이다(rowid).

    손잡이(`opts`)는 JSON 으로 눕혀 두고 여기서 되살린다 — dict 가 아닌 값이나
    깨진 JSON 은 빈 손잡이로 접는다(화면이 죽는 것보다 낫다)."""
    try:
        conn = tracker.connect()
        try:
            rows = conn.execute(
                "SELECT repo, ref, q, opts, ts FROM code_query_recent "
                "ORDER BY ts DESC, rowid DESC LIMIT ?", (limit,)).fetchall()
        finally:
            conn.close()
    except Exception:                                   # noqa: BLE001
        return []
    out = []
    for r in rows:
        try:
            opts = json.loads(r["opts"])
        except ValueError:
            opts = {}
        out.append({"repo": r["repo"], "ref": r["ref"], "q": r["q"],
                    "opts": opts if isinstance(opts, dict) else {}, "ts": r["ts"]})
    return out
