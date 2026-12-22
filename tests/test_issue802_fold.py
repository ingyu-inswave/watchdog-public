"""이슈 화면 세로 길이(이슈 #802) — 상세는 최근 것만 펴고, 태그 줄은 한 줄, 목록은 대기 상위 20건.

접은 것은 지운 것이 아니다 — 펼치면 종전과 같은 행이 나와야 한다. 그래서 단언은 둘씩이다:
① 기본 화면에서 접이 밖에 무엇이 남나 ② 접이 안에 나머지가 전부 있나."""
import re

import commits
from test_sessionchat_js import _run
import issue_report
import issue_report_view
import issues
import sessionchat
import sessionchat_data as sd
import tracker
import transcript_data as td
import ui
import verdict
from helpers import css_rule as _rule


def _mk(title="제목"):
    conn = tracker.connect()
    iid = tracker.create(conn, title, size="M")
    conn.close()
    return iid


def _html(iid, **kw):
    code, html = issues.render_issue_detail("tok", iid, **kw)
    assert code == 200 and 'class="card bodycard"' in html
    return html


def _log_ids(fragment):
    return [int(x) for x in re.findall(r'id="log(\d+)"', fragment)]


def _with_logs(n, text=lambda i: f"자유 문장 {i}"):
    iid = _mk()
    conn = tracker.connect()
    ids = [tracker.add_log(conn, iid, text(i)) for i in range(n)]
    conn.commit()
    conn.close()
    return iid, ids


def _split_log_card(html):
    """시간순 기록(이슈 #1081) → (펴진 것, 접이 안). 접이가 없으면 (전부, "")."""
    tl = html[html.index('<div class="tl"'):html.index('<div class="composer"')]
    head, _sep, rest = tl.partition('<details class="tlmore"')
    mid, _sep, tail = rest.partition("</details><!--/tlmore-->")
    assert _log_ids(tail) == []
    return head, mid


# ── 기록: 새것 셋 · 접이(이슈 #2309 가 처음 3 · 최근 12 를 바꿨다) ──────

def test_log_keeps_the_newest_three_and_folds_the_rest():
    """사건 21건(등록 1 + 로그 20) — 새것 셋이 펴져 있고 나머지 18은 접이 안에 새것부터 다 있다."""
    iid, ids = _with_logs(20)
    head, mid = _split_log_card(_html(iid))
    assert _log_ids(head) == ids[:-4:-1]
    assert _log_ids(mid) == ids[-4::-1]                 # 펼치면 나머지 전부
    assert "이전 기록 18건" in mid


def test_log_does_not_fold_a_single_row():
    """접힐 것이 한 건이면 요약 줄 하나로 바꿔 봐야 줄지 않는다."""
    iid, ids = _with_logs(3)                            # 사건 4 — 접지 않는다
    head, mid = _split_log_card(_html(iid))
    assert mid == "" and len(_log_ids(head)) == 3
    iid, _ = _with_logs(4)
    assert "이전 기록 2건" in _html(iid)


def test_editlog_in_the_fold_opens_it():
    """`?editlog=` 로 편 폼이 닫힌 접이 안에 숨으면 누른 연필이 아무 일도 안 한 것처럼 보인다."""
    iid, ids = _with_logs(20)
    target = ids[4]
    html = _html(iid, editlog=target)
    opened = re.compile(r'<details class="tlmore"[^>]* open>')
    assert opened.search(html)
    assert f'/log/{target}/edit' in html
    # 접이 밖의 기록을 고칠 때는 접이를 열지 않는다.
    assert not opened.search(_html(iid, editlog=ids[-1]))


# ── 로그 태그 줄 ─────────────────────────────────────────────────────────

def _row_of(html, lid):
    i = html.index(f'id="log{lid}"')
    start = html.rindex("<div class=", 0, i)
    return html[start:html.index('class="logedit"', i)]


def test_tag_lines_are_one_line_but_decisions_and_free_text_keep_their_shape():
    iid = _mk()
    conn = tracker.connect()
    tag = tracker.add_log(conn, iid, "[완료] 판 1 닫음\n둘째 줄 상세")
    ask = tracker.add_log(conn, iid, "[결정 필요] 1) A 2) B")
    ans = tracker.add_log(conn, iid, "[결정] 802.1 → 1")
    free = tracker.add_log(conn, iid, "사람이 쓴 자유 문장")
    web = tracker.add_log(conn, iid, "[메모] 폼에서 쓴 글", src=("web", "댓글 폼"))
    conn.commit()
    conn.close()
    html = _html(iid)
    row = _row_of(html, tag)
    assert 'class="tli sys logtag"' in row and "<summary" in row
    assert "판 1 닫음</span>" in row                 # 요약은 첫 줄
    assert "둘째 줄 상세" in row                      # 펼치면 전문
    for lid in (ask, ans, free, web):
        assert "logtag" not in _row_of(html, lid), lid


def test_continue_body_folds_even_from_a_browser_post():
    """`web` 예외는 인계문 전문에 안 걸린다 — #760 SYS-E 는 출처와 무관하게 접었다(리뷰 Minor)."""
    iid = _mk()
    conn = tracker.connect()
    lid = tracker.add_log(conn, iid, f"{issues.CONTINUE_BODY_TAG}\n인계문 전문",
                          src=("web", "POST /issues/1/log"))
    conn.commit()
    conn.close()
    assert "logtag" in _row_of(_html(iid), lid)


def test_continue_body_still_folds_with_its_markdown_summary():
    """`[잔여 본문]`(#760 SYS-E) 은 일반 태그 줄 규칙에 흡수됐다 — 요약은 마크다운을 걷은 첫 글줄."""
    iid = _mk()
    conn = tracker.connect()
    lid = tracker.add_log(conn, iid, f"{issues.CONTINUE_BODY_TAG}\n## **다음 할 일**\n본문")
    conn.commit()
    conn.close()
    row = _row_of(_html(iid), lid)
    assert "logtag" in row and "[잔여 본문] 다음 할 일</span>" in row


# ── 결과 리포트 · 커밋 ───────────────────────────────────────────────────

def test_report_card_opens_only_the_newest():
    rows = [{"id": i, "title": f"리포트 {i}", "created": "2026-09-29 10:00:00",
             "bytes": 10} for i in (3, 2, 1)]
    card = issue_report_view.render_card("tok", 1, rows)
    head, fold = card.split("<details", 1)
    assert "리포트 3" in head and "리포트 2" not in head
    assert "이전 결과 리포트 2" in fold and "리포트 2" in fold and "리포트 1" in fold
    one = issue_report_view.render_card("tok", 1, rows[:1])
    assert one.count("<details") == one.count('<details class="rowmenu"') == 1      # 접이는 없고 행의 ⋯ 만(이슈 #20621)


def test_commit_card_folds_after_five_rows():
    rows = [{"sha": f"{i:040x}", "subject": f"커밋 {i}", "at": "2026-09-29 10:00:00"}
            for i in range(7)]
    card = commits.render_card(rows)
    head, fold = card.split("<details", 1)
    assert head.count('class="row"') == commits.ROWS_SHOW == 5
    assert "나머지 커밋 2건" in fold and fold.count('class="row"') == 2


# ── 회차 ────────────────────────────────────────────────────────────────

def test_round_with_the_latest_report_stays_open_when_the_newest_has_none():
    """후속 세션이 막 떠 리포트 없는 회차가 맨 위면, 방금 읽을 결과가 접이 안에 숨지 않는다."""
    iid = _mk()
    conn = tracker.connect()
    for n in range(3):
        tracker.add_session(conn, iid, f"t{n}", bg_id=f"b{n}")
        conn.execute("UPDATE issue_session SET created=? WHERE bg_id=?",
                     (f"2026-09-2{n + 1} 10:00:00", f"b{n}"))
    rid = tracker.add_report(conn, iid, "2회차 결과", 10)
    conn.execute("UPDATE issue_report SET created='2026-09-22 12:00:00' WHERE id=?", (rid,))
    conn.commit()
    conn.close()
    html = verdict.render_session_cards("tok", iid)
    assert html.count("<h3>") == 2 and "<h3>3회차" in html and "<h3>2회차" in html
    old = html[html.index('class="card oldrounds"'):]
    assert "1회차" in old and "2회차" not in old


def test_older_rounds_fold_into_one_card_with_plain_summaries():
    iid = _mk()
    conn = tracker.connect()
    for n in range(3):
        tracker.add_session(conn, iid, f"t{n}", bg_id=f"b{n}")
        conn.execute("UPDATE issue_session SET created=? WHERE bg_id=?",
                     (f"2026-09-2{n + 1} 10:00:00", f"b{n}"))
    conn.commit()
    conn.close()
    html = verdict.render_session_cards("tok", iid)
    assert html.count("<h3>") == 1 and "<h3>3회차" in html     # 최근 회차만 펼친 카드
    old = html[html.index('class="card oldrounds"'):]
    assert "이전 회차" in old and old.count("<details") == 2
    assert "&lt;span" not in old                               # 시각 html 이 글자로 새지 않는다
    assert old.index("2회차") < old.index("1회차")


# ── 세션 목록 ────────────────────────────────────────────────────────────

def _sessions(n):
    return [{"id": i, "tmux": f"s{i}", "bg_id": f"bg{i}", "created": "2026-09-29 10:00:00",
             "claude_sid": ""} for i in range(n)]


def test_session_list_opens_recent_three_and_keeps_live_old_ones_open():
    rows = _sessions(5)
    out = issues._sessions_list(1, "tok", rows, {}, "t")
    head, fold = out.split("<details", 1)
    assert head.count("회차 · s") == 3 and "이전 세션 2개" in fold
    assert ">5회차 · s0<" in head and ">1회차 · s4<" in fold       # 회차는 오래된 것이 1(이슈 #1487 결정 21)
    live = {"bg4": {"state": "working", "pid": "1", "sid": "s-4"}}
    head, fold = issues._sessions_list(1, "tok", rows, live, "t").split("<details", 1)
    assert "s4" in head and "이전 세션 1개" in fold
    ended = {"bg4": {"state": "blocked", "pid": "", "sid": "s-4"}}              # 막힌 채 끝난 세션은 접는다(이슈 #20150)
    assert "이전 세션 2개" in issues._sessions_list(1, "tok", rows, ended, "t")
    # 목록을 못 물어봤으면 누가 살았는지 모르니 접지 않는다.
    assert "<details" not in issues._sessions_list(1, "tok", rows, None, "t")


# ── 빈 카드 합치기 ───────────────────────────────────────────────────────

def test_empty_cards_collapse_into_one_line_that_still_holds_the_forms():
    html = _html(_mk())
    card = html[html.index('class="card emptycards"'):]
    card = card[:card.index("</details></div>") + 16]
    assert "첨부 0 · 채팅 전달 0 · 선행 없음" in card
    assert f'action="/issues/' in card and "/file" in card and "/dep" in card
    assert html.count("선행 이슈</span>") == 1                 # 제자리 카드와 둘이 되지 않는다


# ── 세션 대화 ────────────────────────────────────────────────────────────

def _frag(agents, rows, tmp_path, monkeypatch, registry):
    """조각 하나를 그린다. 기록 파일은 tmp_path 에 쓴 것(`WATCHDOG_CLAUDE_PROJECTS`)을 읽는다. 등록부는 늘 넘긴다
    (None 은 못 읽음)."""
    d = tmp_path / "projects" / "-home-x"
    d.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "projects"))
    (d / f"{sd.SID}.jsonl").write_text(td.lines(rows))
    conn = tracker.connect()
    try:
        iid = sd.issue_with_session(conn)
        return sessionchat.render_fragment(
            conn, iid, sd.SID, token="tok", agents=agents, agents_err="", registry=registry, now=sd.NOW)[1]
    finally:
        conn.close()


def test_ended_session_chat_folds_but_a_live_one_stays_open_even_when_idle(tmp_path, monkeypatch):
    """리뷰 Important 2 — 살아 있는 세션이 턴을 마치고 쉬면(idle) 그 조각이 막 도착한 답이다.
    끝 턴까지 접는 것은 끝난 세션(등록부에 산 행 없음)뿐이다(이슈 #2112 턴 접기). 등록부를 못 읽었으면 접지 않는다."""
    rows = [td.user("질문"), td.answer("마지막 답 첫 줄\n길게 이어짐")]
    fold = '<details class="turn" data-k="u:'      # 턴 접기 줄 — 발사 프롬프트 줄(`data-k` 가 uuid)과 가른다
    with sd.pinned_tz("Asia/Seoul"):
        done = _frag({}, rows, tmp_path, monkeypatch, [])
        busy = _frag(sd.live(status="busy"), rows, tmp_path, monkeypatch, [sd.reg(status="busy")])
        idle = _frag(sd.live(state="done", status="idle"), rows, tmp_path, monkeypatch, [sd.reg(status="idle")])
        unknown = _frag(None, rows, tmp_path, monkeypatch, None)
    assert done.count(fold) == 1
    assert "마지막 답: 마지막 답 첫 줄" in done[done.index(fold):]
    for html in (busy, idle, unknown):
        assert fold not in html and "마지막 답 첫 줄" in html


_FOLD_DOM = r"""
  var fold = null;
  w.body.querySelector = function(s){
    if (s.indexOf('details.scfold') !== 0) return null;
    if (this._html.indexOf('class="fold-inline scfold"') < 0) return null;
    if (!fold || fold.html !== this._html) fold = {html: this._html, open: false};
    return (s === 'details.scfold[open]' && !fold.open) ? null : fold;
  };
  var isOpen = function(){ var f = w.body.querySelector('details.scfold'); return !!f && f.open; };
  var folded = function(n){
    return frag(0, 0, 0, n).replace('<div class="rows"></div>',
      '<details class="fold-inline scfold"><summary>지난 대화</summary><div class="rows"></div></details>');
  };
"""


def test_redraw_opens_the_fold_when_the_chat_was_on_screen():
    """보던 대화(접이 없음 · 편 접이)가 다시 그린 조각에서 접혀 오면 편다. 처음 받은 조각과
    닫혀 있던 접이는 닫힌 채 둔다(리뷰 Important 2 의 JS 쪽)."""
    got = _run(r"""
      var w = boot(SRC), r = {};
    """ + _FOLD_DOM + r"""
      w.reply(w.lastLoad(), 200, frag(0, 1, 1, 1)); await flush();      // 도는 세션 — 펴 있다
      w.fire();
      w.reply(w.lastLoad(), 200, folded(1)); await flush();              // 끝나 접혀 왔다
      r.afterShown = isOpen();
      var w2 = boot(SRC); w = w2; fold = null;
    """ + _FOLD_DOM + r"""
      w.reply(w.lastLoad(), 200, folded(1)); await flush();              // 처음부터 접힘
      r.first = isOpen();
      w.sel.value = SID2; w.emit(w.sel, 'change');
      w.reply(w.lastLoad(), 200, folded(2)); await flush();              // 닫힌 채 다시 그림
      r.stillClosed = isOpen();
      return r;
    """)
    assert got == {"afterShown": True, "first": False, "stillClosed": False}


# ── 목록: 대기 상위 20건 ─────────────────────────────────────────────────

def _row(i):
    return {"id": i, "title": f"이슈 {i}", "state": "open", "prio": "normal", "due": "",
            "tags": "", "owner": "me", "size": "M", "kind": "normal"}


def test_wait_section_folds_after_twenty_but_rows_stay_direct_children():
    waits = [_row(i) for i in range(1, 26)]
    html = issues.issue_rows([], "tok", "/issues", reorder=True,
                             sections=[("doing", "play_circle", "진행", [_row(99)]),
                                       ("wait", "schedule", "대기", waits)],
                             fold_after=issues.WAIT_FOLD_AFTER)
    assert html.count('<details class="fold-inline rankmore"') == 1
    assert "나머지 5건 — 순위 21~25" in html
    assert html.count("rankover") == 5
    assert 'data-after="20"' in html and 'data-keep="rankmore"' in html
    fold_at = html.index("rankmore")
    assert html.index("#20 이슈 20") < fold_at < html.index("#21 이슈 21")
    # 손잡이는 행을 품지 않는다 — reorder.js 의 형제 걷기·parentNode===list 계약.
    assert re.search(r'rankmore"[^>]*><summary>[^<]*</summary></details>', html)
    assert "display:none" in _rule(ui.CSS, ".rows>details.rankmore:not([open])~.row.rankover")


def test_fold_handle_counts_hidden_decisions_and_live_sessions():
    """숨긴 행의 「결정 N」·세션 알약이 손잡이에서 사라지면 답할 것을 놓친다(리뷰 Minor)."""
    waits = [_row(i) for i in range(1, 26)]
    html = issues.issue_rows([], "tok", "/issues", sections=[("wait", "schedule", "대기", waits)],
                             fold_after=20, dcounts={3: 1, 22: 2, 24: 1}, live={23: "working"})
    summary = re.search(r'rankmore"[^>]*><summary>([^<]*)</summary>', html).group(1)
    assert summary == "나머지 5건 — 순위 21~25 · 결정 3 · 세션 1"


def test_no_fold_without_fold_after_or_when_wait_is_short():
    waits = [_row(i) for i in range(1, 26)]
    sect = [("wait", "schedule", "대기", waits)]
    assert "rankmore" not in issues.issue_rows([], "tok", "/issues", sections=sect)
    sect = [("wait", "schedule", "대기", waits[:20])]
    assert "rankmore" not in issues.issue_rows([], "tok", "/issues", sections=sect,
                                               fold_after=20)
