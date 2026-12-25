"""대화 목록의 행 짓기 — 이슈 하나가 한 줄(이슈 #2348 판 1, 판단 65·66·67·80).

세션 목록(`sessionlist`)이 회차 하나를 한 행으로 세는 것과 달리, 여기는 **이슈 하나 = 한 행**이다. 행을 누르면
그 이슈의 대화 면(`/issues/<id>/talk`)으로 간다. 이 모듈 앞쪽은 자료 층이다 — 행을 모으고 거르고 줄 세운다.
뒤쪽(「그리기」)이 목록 조각(`/sessions/talk`)과 대화 면 펼침 판 부품(`panel`)을 그린다. `/sessions` 의 「대화」 보기는
이슈 #2417 판단 4·5 로 걷었다 — 옛 대화 주소는 `legacy_redirect` 가 이슈 목록(`/issues`)으로 돌려보낸다.

**모집단(판단 80)**: 판정 창 안의 이슈(`verdicts`, 산 세션은 모두 여기 든다) ∪ 대화 기록 파일이 남은 이슈
(`have` = `transcript.sid_names()`). 날짜 칼은 쓰지 않는다 — 「남았나」는 파일 유무가 정본이다. 세션이 있었는데
기록이 지워진 이슈는 싣지 않고 수만 센다(`rows` 의 둘째 값, 빈 상태 안내용 `gone`).
"""
import time
import urllib.parse
from typing import NamedTuple

import screensend
import sessionlist
import tracker
import transcript
import ui

PAGE = 30                          # 「그 밖」 묶음의 한 쪽 줄 수
RANK = {g: k for k, (g, _w, _h) in enumerate(sessionlist.GROUP_HEAD)}      # wait → work → unknown → ended

# 판단 66 — 묶음 → (상태 낱말, 아이콘 이름, 색 토큰). 아이콘은 `assets/msr-icons.txt` 보유분만 쓴다. 일하는 중은 아이콘 대신
# 상태 점이다(`sessionlist.mark`, 이슈 #20026) — 조용하면 낱말도 `QUIET_WORD` 다.
GROUP_WORD = {"wait": ("나를 기다림", "contact_support", "--warn"),
              "work": ("일하는 중", "", "--ok"),
              "unknown": ("상태 모름", "remove", "--muted"),
              "ended": ("끝남", "check_circle", "--ok")}
QUIET_WORD = "조용함"


class TalkRow(NamedTuple):
    iid: int
    title: str
    state: str          # 이슈 저장 상태(open·doing·hold·done …)
    group: str          # wait · work · unknown · ended — 판정이 없는 행(판정 창 밖)은 ended
    n: int              # 그 이슈에 붙은 세션 수
    last: str           # 마지막 움직임 KST "YYYY-MM-DD HH:MM:SS"(판단 65 의 네 재료 중 가장 늦은 것)
    sid8: str           # claude_sid 가 빈 값이 아닌 가장 나중 세션의 앞 여덟 자, 없으면 ""
    mine: str           # 관제소에서 세션에 보낸 마지막 글, 없으면 ""
    bg: str = ""        # 가장 나중 세션의 `issue_session.bg_id`(터미널 붙기 id) — 비면 터미널 행동이 없다


def _kst(s):
    """저장 시각 → KST `YYYY-MM-DD HH:MM:SS`. 세 표(issue_session·session_event·issue_session_chat)는 모두 서버 지역
    시각 `%Y-%m-%dT%H:%M:%S` 꼴이라 글자만 바꾼다(2026-12-04 운영 DB 실측: 세 표 모두 19자 한 꼴). 시간대 표시가
    붙은 값(`Z`·오프셋)이 오면 `sessionlist.utc_to_kst` 로 맞춘다."""
    s = str(s or "")
    if s.endswith("Z") or "+" in s[10:]:
        d = sessionlist.utc_to_kst(s)
        return d.strftime("%Y-%m-%d %H:%M:%S") if d else ""
    return s[:19].replace("T", " ")


def verdicts_of(sl_rows):
    """세션 목록 행 → {이슈 번호: 묶음}. 이슈가 여러 묶음에 걸치면 `GROUP_HEAD` 순서가 앞선 것
    (나를 기다림이 일하는 중보다 앞 — 사람이 움직일 일이 먼저). 이슈 없는 행(`iid is None`)은 뺀다."""
    out = {}
    for r in sl_rows:
        iid, g = r.get("iid"), r.get("group")
        if g == "work" and r.get("lost"):           # 닿지 않는 PC 의 세션은 일하는 중이라 하지 않는다(이슈 #20676)
            g = "unknown"
        if iid is None:
            continue
        if iid not in out or RANK.get(g, len(RANK)) < RANK.get(out[iid], len(RANK)):
            out[iid] = g
    return out


def work_kinds(sl_rows):
    """세션 목록 행 → {이슈 번호: [일하는 중 세션의 판정 종류]} — 조용함은 세션 목록의 판정(15분)을 그대로 읽는다(이슈 #20026)."""
    out = {}
    for r in sl_rows:
        if r.get("iid") is not None and r.get("group") == "work" and not r.get("lost"):
            out.setdefault(r["iid"], []).append(r.get("kind"))
    return out


def orphans(sl_rows):
    """이슈 없는 세션 행 수(판단 67 — 대화 보기에 안 서고 끝 줄로 세션별 보기를 가리킨다)."""
    return sum(1 for r in sl_rows if r.get("iid") is None)


def href(r):
    """행의 대화 면 주소(접두 없음 — 그리는 쪽이 `ui.base()` 를 붙인다). sid 가 비면(옛 tmux 회차) `#` 도 없다."""
    return f"/issues/{r.iid}/talk" + (f"#s-{r.sid8}" if r.sid8 else "")


def _norm(q):
    """거르기 입력 → (숫자인가, 글). `#2348`·`2348`·` 2348 ` 은 같고 SQL 을 거치지 않아 `%`·`_` 는 글자 그대로다."""
    q = (q or "").strip().lstrip("#").strip()
    return (q.isascii() and q.isdigit()), q.casefold()


def _match(iid, title, q, members=()):
    """거르기 판정 — 이슈 목록 칸과 같은 규칙(`tracker.filter_match`, 이슈 #20007 판 3 판단 45): 띄어 쓴 낱말 **모두**가
    제목에 들거나, 번호꼴 낱말(`12`·`#12`)은 표시 번호·구성원 번호 가운데 하나가 그 숫자로 시작하면 맞는다."""
    return tracker.filter_match(q, title, (iid, *members))


def _sessions(conn):
    """이슈별 세션 모음 {iid: {n, last, sid8, sids, bg}} — 시작 시각 순으로 훑어 마지막이 이긴다. `bg` 는 가장 나중
    세션의 bg_id(없으면 "") — 터미널 링크의 id 다(`claude_sid` 앞 여덟 자와는 다른 값이다)."""
    out = {}
    for iid, sid, created, bg in conn.execute(
            "SELECT issue_id, claude_sid, created, bg_id FROM issue_session ORDER BY created, id"):
        o = out.setdefault(iid, {"n": 0, "last": "", "sid8": "", "sids": set(), "bg": ""})
        o["n"] += 1
        o["last"] = _kst(created)
        o["bg"] = bg or ""
        if sid:
            o["sid8"] = sid[:8]
            o["sids"].add(sid)
    return out


def _latest(conn):
    """이슈별 마지막 움직임 재료 — 세션 종료·리포트 이벤트와 관제소에서 보낸 글(판단 65)."""
    ev = {iid: _kst(at) for iid, at in conn.execute(
        "SELECT issue_id, MAX(at) FROM session_event"
        " WHERE kind IN ('close','report') AND issue_id IS NOT NULL GROUP BY issue_id")}
    chat = {iid: (_kst(at), screensend.bare(text)) for iid, at, text in conn.execute(
        "SELECT issue_id, created, text FROM issue_session_chat"
        f" WHERE id IN (SELECT MAX(id) FROM issue_session_chat WHERE {tracker.CHAT_MINE} GROUP BY issue_id)")}
    return ev, chat


def _issues(conn):
    """이슈 번호 → (제목, 상태). 조각(idea)은 뷰(`issue_task`)가 가린다 — 세션이 붙은 이슈만 거치지만 목록형 읽기는 뷰로 본다."""
    return {i: (t, s) for i, t, s in conn.execute("SELECT id, title, state FROM issue_task")}


def rows(conn, *, verdicts, have, q=""):
    """(행 목록, 기록이 지워져 빠진 이슈 수). 순서는 묶음(나를 기다림 → 일하는 중 → 상태 모름 → 끝남) 안에서
    마지막 움직임이 늦은 것부터. 빠진 수는 거르기를 적용한 뒤의 값이다."""
    sess, (ev, chat), issues = _sessions(conn), _latest(conn), _issues(conn)
    out, dropped = [], 0
    for iid, s in sess.items():
        if iid not in issues or not _match(iid, issues[iid][0], q):
            continue
        if iid not in verdicts and not (s["sids"] & have):
            dropped += 1
            continue
        title, state = issues[iid]
        c_at, c_text = chat.get(iid, ("", ""))
        out.append(TalkRow(iid, title, state, verdicts.get(iid) or "ended", s["n"],
                           max(s["last"], ev.get(iid, ""), c_at), s["sid8"], c_text, s["bg"]))
    out.sort(key=lambda r: r.last, reverse=True)
    out.sort(key=lambda r: RANK.get(r.group, len(RANK)))        # 안정 정렬 — 묶음 안 last 내림차순이 남는다
    return out, dropped


def gone(conn, iid, *, verdicts, have):
    """세션은 있었는데 기록이 지워져 대화 보기에서 빠진 이슈면 마지막 세션 시작 시각(KST), 아니면 None —
    빈 상태의 「#n 은 보관 기간이 지나 대화가 없다 (마지막 세션 …)」 글감(판단 80)."""
    s = _sessions(conn).get(iid)
    if s is None or iid in verdicts or (s["sids"] & have):
        return None
    return s["last"]


# ── 그리기 — 목록 조각(`/sessions/talk`)과 대화 면 펼침 판 부품 ─────────────────────────────────────────────

SESSIONS_PATH = "/sessions"
TOP_MAX = 3                        # 메뉴 시트 꼴(`top`)의 줄 수 상한
END_ROUNDS = "이슈 없는 세션 — 세션별 보기에서"
# 끝 줄 「모두 보기」는 이슈 목록으로 간다(이슈 #2417 판단 26) — 대화 찾기·열기는 이슈 목록 행에서 한다.
# `web/sheet.js` 의 `talkAll` 이 같은 글을 쓴다(test_sheet_talk 가 잰다).
ALL_LABEL = "이슈에서 모두 보기"
ALL_HREF = ui.TALK_ALL_HREF


def _q1(q, k):
    return ((q or {}).get(k) or [""])[0]


def legacy_redirect(q):
    """옛 대화 보기 주소(이슈 #2417 판단 4) → `/issues[?q=…]`, 세션별 주소면 None.
    `view=talk` 이거나, `view=rounds`·`s`·`more`·`step` 이 없이 `q` 가 있으면 302. `p` 는 버린다."""
    view, flt = _q1(q, "view"), _q1(q, "q")
    rounds = view == "rounds" or any(_q1(q, k) for k in ("s", "more", "step"))
    if view != "talk" and (rounds or not flt):
        return None
    # 거르기 글은 `flow_view._with_q` 와 같은 꼴로 싣는다(공백 `%20`)
    return ALL_HREF + (f"?q={urllib.parse.quote(flt, safe='')}" if flt else "")


def _load(now):
    """(세션 목록 행, 알림 HTML). 판정은 캐시에서만 받는다 — 캐시가 아직 없으면(첫 기동) 기다리지 않고 빈 행과
    「모으는 중」 알림이 온다(`PENDING`). 대화 보기는 판정 없이도 서서, 기록이 남은 이슈는 끝남으로 그려진다."""
    (sl_rows, _notes, _hidden), stale = sessionlist._assembled(True, now, wait=False)
    return [r for r in sl_rows if not r.get("flow_only")], stale


def _row_html(r, kinds=(), stale=False, *, now=None):
    """줄 하나. `kinds` 는 이 이슈의 일하는 중 세션들의 판정 종류(`work_kinds`), `stale` 은 세션 목록이 낡은 값인가."""
    word, icon, _tone = GROUP_WORD.get(r.group, GROUP_WORD["ended"])
    head, cls = ui.icon(icon) if icon else "", ""
    if r.group == "work":
        quiet = bool(kinds) and all(k in sessionlist.STILL for k in kinds)
        word = next((sessionlist.RESTING[k] for k in kinds if k in sessionlist.RESTING), QUIET_WORD) if quiet else word
        head, cls = sessionlist.mark(kinds, stale), " tl-old" if stale else " tl-quiet" if quiet else ""
    mine = f'<span class="tl-s">나: {ui.esc(r.mine)}</span>' if r.mine else ""
    return (f'<a class="tl-row tl-g-{r.group}{cls}" href="{ui.addr(href(r))}" data-iid="{r.iid}"'
            f' data-tl-info="{ui.base()}/issues/{r.iid}{_info_mark()}">'
            f'<span class="tl-ic">{head}</span>'
            f'<span class="tl-t"><b class="tl-id">#{r.iid}</b> {ui.esc(r.title)}</span>'
            f'<span class="tl-m"><span class="tl-k">{ui.esc(word)}</span> · 세션 {r.n} · {ui.ts(r.last, now=now)}</span>'
            f'{mine}</a>')


def _all_link():
    return (f'<a class="tl-row tl-all" href="{ui.base()}{ALL_HREF}">'
            f'<span class="tl-ic">{ui.icon("forum")}</span><span class="tl-t">{ALL_LABEL}</span>'
            f'<span class="tl-go">{ui.icon("chevron_right")}</span></a>')


def _empty(flt, conn, verdicts, have):
    """거르기에 맞는 행이 없을 때(판단 77·80) — 친 값을 되울리고, 기록이 지워진 이슈 번호면 그 사실을 말한다."""
    is_num, t = _norm(flt)
    if is_num and len(t) <= 9:
        last = gone(conn, int(t), verdicts=verdicts, have=have)
        if last is not None:
            return (f'<div class="tl-empty"><p class="empty">#{int(t)} 은 보관 기간이 지나 대화가 없다'
                    f' (마지막 세션 {ui.esc(last[5:10])})</p>'
                    f'<a class="tl-act" href="{ui.base()}/issues/{int(t)}">#{int(t)} 정보 면 열기</a></div>')
    # 공용 0건 줄(`ui.filter_zero`, 이슈 #20007 판 3) — 「통합 검색에서 「q」 찾기」 단추는 거르기 모듈(web/filterbox.js)이 그 자리에서
    # 창을 연다(창이 없으면 검색 쪽 주소로 간다). 거르기 지우기는 칸 안 지우기 단추·Esc 가 한다
    return f'<div class="tl-empty">{ui.filter_zero("대화가", q=flt)}</div>'


def _end(dropped, n_orphans, flt):
    """목록 끝 줄들 — 기록이 지워져 싣지 않은 이슈 수(판단 80)와 이슈 없는 세션을 가리키는 줄(판단 67)."""
    out = ""
    if dropped:
        out += (f'<p class="tl-end">여기까지다. 보관 기간이 지나 대화가 없는 이슈 {dropped}개는 싣지 않았다 '
                f'<a href="{ui.base()}/issues">이슈에서 찾기</a></p>')
    if n_orphans and not flt.strip():
        out += (f'<a class="tl-row tl-orph" href="{ui.base()}{SESSIONS_PATH}?view=rounds">'
                f'<span class="tl-ic">{ui.icon("hourglass_top")}</span>'
                f'<span class="tl-t">{END_ROUNDS}</span><span class="tl-go">{ui.icon("chevron_right")}</span></a>')
    return out


PIN_TTL = 10                       # 펼침 판 고정 행 기억 초(머지 전 리뷰 — 치는 대로·「더 보기」마다 흐름을 다시 모으지 않게)
_PIN_MEMO = {}                     # "rows" → (서명, 잰 시각 monotonic, 고정 행 목록)


def _pin_sig(conn):
    """고정 상태 서명 — `issue_task` 의 고정 이슈 `(id, pin_rank)` 를 id 차례로. 빈 튜플이면 고정이 없다. 고정·해제·끌기가
    서명을 바꾸니 기억이 그 자리에서 무너진다."""
    return tuple((r[0], r[1]) for r in conn.execute("SELECT id, pin_rank FROM issue_task WHERE pinned=1 ORDER BY id"))


def _pin_material(conn, now):
    """펼침 판 고정 행(`flow_view.pin_rows`) — 고정이 없으면 흐름을 모으지 않고 빈 목록. 있으면 서명(고정 상태 + 보는 사람)이
    같고 `PIN_TTL` 초 안이면 기억한 행을 쓴다. `now` 를 준 호출(시험)은 기억을 건너뛴다(`flow.collect` 의 `now` 와 같은 규칙)."""
    import flow_view  # 함수 안 — 순환을 피한다
    pinned = _pin_sig(conn)
    if not pinned:
        return []
    viewer = flow_view._viewer()
    if now is not None:
        return flow_view.pin_rows(conn, now=now, **viewer)
    sig = (pinned, tuple(sorted(viewer.items())))
    t = time.monotonic()
    hit = _PIN_MEMO.get("rows")
    if hit and hit[0] == sig and t - hit[1] < PIN_TTL:
        return hit[2]
    rows = flow_view.pin_rows(conn, stages=True, **viewer)
    _PIN_MEMO["rows"] = (sig, t, rows)
    return rows


def _pin_match(r, flt):
    """고정 행 거르기 — 표시 이슈 번호·제목, 그리고 사슬 구성원 번호(이슈 목록 `tracker.filter_match` 처럼)."""
    return _match(r["iid"], r.get("title"), flt, r.get("member_ids") or ())


def _pins(conn, flt, now):
    """펼침 판 고정 절 재료(이슈 #20011 판 2 D4) — (고정 행 html 목록, 뺄 이슈 id 집합). 행은 `_pin_material`(고정 차례, 짧게
    기억)을 거르기 `flt` 로 `_pin_match` 하고, 그림은 메뉴 시트 꼴과 같은 `flow_view._talk_top_row`(대화 주소·보낸 글은
    `donefacts.facts` 한 번). 뺄 id 는 실린 고정 행의 표시 이슈 + 사슬 구성원 — 대화 행 묶음에 두 번 서지 않게. 고정 재료가
    터지면 둘 다 빈 값."""
    import donefacts
    import flow_view  # 함수 안 — 순환을 피한다
    try:
        pins = [r for r in _pin_material(conn, now)
                if r.get("iid") is not None and r.get("bucket") in flow_view.TALK_TOP_WORD and _pin_match(r, flt)]
        ff = donefacts.facts(conn, [r["iid"] for r in pins]) if pins else {}
        html = [flow_view._talk_top_row(r, ff.get(r["iid"]), pin=True) for r in pins]
    except Exception:  # noqa: BLE001 — 고정 재료 하나로 대화 목록이 죽지 않게(종전대로)
        return [], set()
    skip = {int(r["iid"]) for r in pins} | {int(m) for r in pins for m in (r.get("member_ids") or ())}
    return html, skip


def _total(n, flt):
    """첫 쪽 맨 앞 표지 — 이 글(`data-q`)로 센 대화 수(고정 행 포함, 판단 45). 칸 안 「대화 n건」이 읽는다(web/talklist.js)."""
    return f'<i hidden data-wd-total="{int(n)}" data-q="{ui.esc(flt.strip())}"></i>'


def render_list(q, *, now=None):
    """`/sessions/talk` 조각. 질의 `q`(거르기)·`p`(「그 밖」 묶음의 쪽, 0부터)·`top`(1~3 — 메뉴 시트 꼴). `top` 꼴은
    이슈 목록 행(내 차례 → 진행 중)에서 그린다(`flow_view.talk_top`, 이슈 #2417 판단 6) — 대화 판정을 따로 재지 않는다.
    거르기·쪽 꼴(대화 면 펼침 판)은 이 모듈의 판정 묶음 그대로다. 실패는 조각 모양 alert 하나다.

    고정(이슈 #20011 판 2 D4): 첫 쪽 맨 위에 「고정 n」 절(`_pins`, 거르기 적용). 고정 행의 이슈는 나를 기다림·일하는 중·그 밖에서
    빼고 쪽 나누기도 뺀 뒤로 센다 — 뒤 쪽엔 절이 없어도 빼기는 한다. 대화 행도 고정도 없을 때만 종전 빈 상태."""
    flt = _q1(q, "q")
    top = _q1(q, "top")
    top = int(top) if top.isdecimal() and 1 <= int(top) <= TOP_MAX else 0
    if top:
        import flow_view  # 함수 안 — 순환을 피한다
        return flow_view.talk_top(top, now=now)
    pg = _q1(q, "p")
    pg = int(pg) if pg.isdecimal() and len(pg) < 6 else 0
    try:
        sl_rows, stale = _load(now)
        verdicts, have = verdicts_of(sl_rows), transcript.sid_names()
        conn = tracker.connect()
        try:
            rs, dropped = rows(conn, verdicts=verdicts, have=have, q=flt)
            pins, skip = _pins(conn, flt, now)
            rs = [r for r in rs if r.iid not in skip]
            if not pins and not rs:
                if flt.strip():
                    return _total(0, flt) + stale + _empty(flt, conn, verdicts, have)
                return _total(0, flt) + stale + ui.empty("대화가 없다") + _end(dropped, orphans(sl_rows), flt)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — 조각 하나만 접는다
        return ui.alert("대화 목록을 만들 수 없다", str(e) or e.__class__.__name__)

    kinds = work_kinds(sl_rows)

    def cell(r):
        return _row_html(r, kinds.get(r.iid, ()), bool(stale), now=now)
    rest = [r for r in rs if r.group not in ("wait", "work")]
    chunk = rest[pg * PAGE:(pg + 1) * PAGE]
    left = len(rest) - (pg + 1) * PAGE
    tail = (f'<button type="button" class="tl-more" data-tl-more data-p="{pg + 1}">'
            f'{ui.icon("expand_more")}더 보기 — 다음 {min(PAGE, left)}개 (남은 대화 {left}개)</button>'
            if left > 0 else _end(dropped, orphans(sl_rows), flt))
    if pg:                                     # 뒤 쪽은 묶음 머리 없이 줄과 꼬리만 — 글이 「더 보기」 단추 자리에 들어간다
        return "".join(cell(r) for r in chunk) + tail
    out = _total(len(pins) + len(rs), flt) + stale
    if pins:
        out += (f'<section class="sl-grp sl-pin tl-grp"><h2 class="sl-sec">고정 <b>{len(pins)}</b></h2>'
                f'<div class="sl-list tl-list">{"".join(pins)}</div></section>')
    for g, name in (("wait", "나를 기다림"), ("work", "일하는 중")):
        mine = [r for r in rs if r.group == g]
        if mine:
            out += (f'<section class="sl-grp sl-{g} tl-grp"><h2 class="sl-sec">{name} <b>{len(mine)}</b></h2>'
                    f'<div class="sl-list tl-list">{"".join(cell(r) for r in mine)}</div></section>')
    if rest:
        out += (f'<section class="sl-grp tl-grp"><h2 class="sl-sec">그 밖 <b>{len(rest)}</b>'
                f' <span>· 최근 활동 순</span></h2><div class="sl-list tl-list">'
                f'{"".join(cell(r) for r in chunk)}{tail}</div></section>')
    else:
        out += _end(dropped, orphans(sl_rows), flt)
    return out


def panel(flt, first, *, rid="tl"):
    """거르기 칸과 목록 칸 한 벌(`window.WDTalk.mount` 의 뿌리) — `first` 는 처음 조각. 뿌리 이름이 기본(`tl`)이면 페이지 로드 때
    저절로 붙는다(그 꼴로 쓰던 `/sessions` 「대화」 보기는 #2417 로 걷었다). 대화 면 머리의 펼침 판은 다른 이름을 줘서 열 때 붙인다.

    칸은 공용 거르기 칸(`ui.filter_box`, 이슈 #20007 판 3) — 키 없음(`f` 가 안 온다, Q17)·주소에 안 남김(`url=False`). 화면
    엔진(web/talklist.js)이 찾는 `data-tl-q` 를 꼬리로 단다."""
    return (f'<div id="{rid}" class="tl-root" data-src="{ui.base()}{SESSIONS_PATH}/talk">'
            + ui.filter_box("번호·제목", "대화", q=flt, keys=(), url=False, attrs="data-tl-q")
            + f'<div class="tl-body" data-tl-list>{first}</div></div>')


def _info_mark():
    """정보를 고른 링크의 표지(`talkview.INFO_MARK`, 이슈 #20090) — 산 세션 이슈의 정보 면이 대화로 넘기지 않는다.
    talkview 가 이 모듈을 싣는 쪽이라 늦게 읽는다."""
    import talkview
    return talkview.INFO_MARK
