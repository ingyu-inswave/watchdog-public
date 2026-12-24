"""알림함 판 3(이슈 #2308, 시안 `specs/2026-12-03-console-all-screens-mockups/A/decisions.md` 판단 7·8·9·17, 결정 2308.1 답 3).

- 제목 머리 이모지는 **화면에서만** 뗀다 — 원장 글과 폰으로 나가는 글은 그대로다.
- 행 머리 아이콘은 관심사 갈래 넷(답 필요·이상·결과·기록, 이슈 #20415 판 2) 가운데 하나다 — 갈래는 `notify.LANE_SQL` 이 낸다.
- 칩은 「모두」 + 갈래 넷 + 「종류 더」(모든 종류 체크 목록)이고 칩에 수가 없다. 처음 열면 「모두」다. 갈래 칩과 종류 고름은 AND.
- 「발송」 알약은 없다. 보내지 못한 것만 꼬리 「못 보냄」(`--danger`), 게이트에 막힌 것은 회색 사유 낱말.
"""
import re
import sqlite3

import notifications
import notify
import tracker
from helpers import LiveConsole, capture_notes


def _store(kind, title, *, sent=0, gate="", err="", at="2026-12-03T10:00:00", refs=""):
    c = tracker.connect()
    try:
        nid = notify._store(c, at, kind, title, "", "", 3, None, "", gate, refs)
        c.execute("UPDATE notification SET sent=?, send_error=? WHERE id=?", (sent, err, nid))
        c.commit()
        return nid
    finally:
        c.close()


def _row_html(html, title):
    i = html.index(title)
    a = html.rindex('<div class="row nrow', 0, i)
    return html[a:html.index("</div></div>", i) + len("</div></div>")]


# ── 이모지 ────────────────────────────────────────────────────────────────

def test_emoji_is_stripped_on_screen_and_in_sent_note_but_stored_text_is_unchanged(monkeypatch):
    sent = capture_notes(monkeypatch)
    c = tracker.connect()
    try:
        notify.emit("decision", "🧭 결정 필요: #12 길 고르기", prio=4, now="2026-12-03T10:00:00", conn=c)
        stored = c.execute("SELECT title FROM notification").fetchone()[0]
    finally:
        c.close()
    assert stored == "🧭 결정 필요: #12 길 고르기"                  # 원장 글 그대로
    # 발송 note 는 꼴 손질(판 3)을 거친다 — 그림 글자 없는 `답 필요 · #12` 머리와 요지(본문 첫 줄), 갈 곳 줄
    assert sent and sent[0]["title"] == "답 필요 · #12" and sent[0]["body"].startswith("결정 필요: 길 고르기")
    assert "🧭" not in sent[0]["title"]
    html = notifications.render_page("tok")
    assert "🧭" not in html
    # 화면 제목도 폰과 같은 꼴이다(이슈 #20425) — 원장 글이 아니라 발송 note 의 제목 그대로
    assert f'<div class="row-name" data-wd-name>{sent[0]["title"]}</div>' in html


def test_strip_emoji_covers_the_measured_heads_and_keeps_text_heads():
    for head in ("■", "🧭", "🔀", "🏁", "⏸", "🔴", "✅", "▶", "🚀", "⛔", "🕒", "🗺️", "🗂", "⏫", "👩‍💻", "1️⃣"):
        assert notifications.strip_emoji(f"{head} 제목") == "제목", head
    assert notifications.strip_emoji("🔴✅  두 개") == "두 개"
    for keep in ("「한눈에」 보기", "#12 결정", "[판 밖] 등록", "/code 열기", "제목 ✅ 가운데"):
        assert notifications.strip_emoji(keep) == keep
    assert notifications.strip_emoji("🧭") == "🧭"              # 그림만 있는 제목은 지우지 않는다
    assert notifications.strip_emoji("") == ""


# ── 갈래 아이콘 ─────────────────────────────────────────────────────────────

def test_every_kind_has_a_lane_icon():
    for k in notify.KINDS:
        assert notify.lane_of(k) in notifications.LANE_ICON
    assert set(notifications.LANE_ICON) == set(notify.LANES)
    assert {ic for _n, ic in notifications.LANE_ICON.values()} == {"contact_support", "warning", "check_circle", "history"}
    assert {k: n for k, (n, _ic) in notifications.LANE_ICON.items()} == notify.LANE_HEAD     # 칩·행이 같은 말


def test_row_head_icon_and_tail_kind_word():
    _store("merge_fail", "머지 게이트 red", sent=1)
    _store("perm_ask", "권한 요청: m98", sent=1, at="2026-12-03T10:01:00")
    _store("session_end", "세션 끝", sent=0, gate="lane", at="2026-12-03T10:02:00")
    html = notifications.render_page("tok")
    fail = _row_html(html, "머지 게이트 red")
    assert 'data-lane="alert"' in fail and "data-branch" not in fail
    assert '<span class="nic" title="갈래: 이상"><span class="msr" aria-hidden="true">warning</span></span>' in fail
    assert '<div class="row-detail">' in fail and "· 머지 실패" in fail          # 꼬리 줄이 같은 말을 글로
    ask = _row_html(html, "권한 요청: m98")
    assert 'data-lane="ask"' in ask and '>contact_support</span>' in ask and "· 권한 요청" in ask
    log = _row_html(html, "세션 끝")
    assert 'data-lane="log"' in log and '>history</span>' in log
    assert '<span class="nst">알림함만</span>' in log                          # 갈래 「알림함만」 막힘의 꼬리 낱말


def test_row_without_lane_column_falls_back_to_lane_of():
    row = {"id": 1, "kind": "report_done", "prio": 3, "url": "", "title": "리포트", "body": "", "at": "2026-12-03T10:00:00",
           "sent": 1, "gate": "", "is_read": 1}
    html = notifications._row(row)
    assert 'data-lane="result"' in html and '>check_circle</span>' in html


# ── 칩 ────────────────────────────────────────────────────────────────────

def _chip_row(html):
    a = html.index('<div class="chips nchips">')
    return html[a:html.index("</details></div>", a)]


def _labels(chips):
    return re.findall(r'<a class="chip[^"]*"[^>]*>(?:<span class="msr"[^>]*>check</span>)?([^<]+)</a>', chips)


def test_first_open_is_all_and_chips_have_no_counts():
    for i in range(3):
        _store("decision", f"결정 {i}", sent=1, at=f"2026-12-03T10:0{i}:00")
    html = notifications.render_page("tok")
    chips = _chip_row(html)
    labels = _labels(chips)
    assert labels == ["모두", "답 필요", "이상", "결과", "기록"]
    assert '<a class="chip on" aria-current="true" href="/notifications" data-keepq><span class="msr" aria-hidden="true">check</span>모두</a>' in chips
    assert not re.search(r"\d", "".join(labels))                       # 칩에 수가 없다(판단 17)
    assert '<summary class="chip" data-more-n>종류 더</summary>' in chips           # 아이콘은 거르기 칸의 것이다(이슈 #20007 판단 37)


def test_more_list_holds_every_kind():
    chips = _chip_row(notifications.render_page("tok"))
    boxes = re.findall(r'<input type="checkbox" name="kind" value="([^"]+)"', chips)
    assert boxes == notifications.more_kinds() == list(notify.KINDS)
    assert 'aria-label="더 볼 종류"' in chips and "고른 종류 보기" in chips


def test_lane_chip_filters_rows_by_sql_lane():
    _store("session_end", "세션 끝", sent=1)
    _store("decision", "결정 하나", sent=1, at="2026-12-03T10:01:00")
    _store("report_done", "리포트 하나", sent=1, at="2026-12-03T10:02:00")
    _store("merge_fail", "머지 실패 하나", sent=1, at="2026-12-03T10:03:00")
    _store("blocked", "머지 보류", sent=1, at="2026-12-03T10:04:00", refs='{"lane": "alert"}')
    html = notifications.render_page("tok", lane="alert")
    lanes = re.findall(r'<div class="row nrow[^"]*" id="n\d+" data-lane="([a-z]+)"', html)
    assert lanes == ["alert", "alert"]                                  # 덮은 blocked 와 merge_fail 둘
    assert "머지 보류" in html and "머지 실패 하나" in html and "결정 하나" not in html and "세션 끝" not in html
    chips = _chip_row(html)
    assert chips.count('class="chip on"') == 1
    assert 'href="/notifications?lane=alert" data-keepq><span class="msr" aria-hidden="true">check</span>이상</a>' in chips
    assert '<input type="hidden" name="lane" value="alert">' in chips     # 종류 더 폼이 갈래를 지닌다(AND)
    assert "이상 알림만 보는 중" in html


def test_lane_and_kind_are_and():
    _store("blocked", "세션 막힘", sent=1)
    _store("blocked", "머지 보류", sent=1, at="2026-12-03T10:01:00", refs='{"lane": "alert"}')
    _store("merge_fail", "머지 실패 하나", sent=1, at="2026-12-03T10:02:00")
    html = notifications.render_page("tok", lane="alert", kind=("blocked",))
    assert "머지 보류" in html and "세션 막힘" not in html and "머지 실패 하나" not in html
    chips = _chip_row(html)
    assert '<summary class="chip on" data-more-n>' in chips and 'value="blocked" checked' in chips
    assert 'href="/notifications?lane=ask&amp;kind=blocked"' in chips    # 갈래 칩은 고른 종류를 지닌다
    assert "이상 · 막힘 알림만 보는 중" in html


def test_head_counts_ask_and_alert_only():
    _store("decision", "결정 하나", sent=1)
    _store("merge_fail", "머지 실패 하나", sent=1, at="2026-12-03T10:01:00")
    _store("session_end", "세션 끝", sent=1, at="2026-12-03T10:02:00")
    html = notifications.render_page("tok")
    assert '<span class="card-title">답 필요·이상 2건</span>' in html
    assert 'data-wd-readall data-n="3"' in html
    assert "미확인 요구" not in html
    assert "결과·기록" not in html.split('data-wd-readall')[0].split('card-title')[-1]      # 답 필요·이상이 있으면 알약은 안 선다


def test_filter_name_joins_lane_and_kinds():
    """거르기 이름은 갈래 이름 다음에 고른 종류 이름들이다 — 갈래만·종류만·둘 다·아무것도 아님."""
    assert notifications._filter_name((), "alert") == "이상"
    assert notifications._filter_name(("blocked",), "") == notifications._label("blocked")
    assert notifications._filter_name(("blocked",), "alert") == f"이상 · {notifications._label('blocked')}"
    assert notifications._filter_name((), "") == ""


def test_load_failure_keeps_the_lane_in_the_line_chips_and_retry_link(monkeypatch):
    """적재 실패 화면도 고른 갈래를 남긴다 — 거르기 줄 「이상 알림만 보는 중」, 켜진 칩, 다시 읽기 주소의 `lane=`."""
    def boom(*_a, **_k):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(notify, "recent", boom)
    html = notifications.render_page("tok", lane="alert")
    assert "이상 알림만 보는 중" in html
    assert 'href="/notifications?lane=alert" data-keepq>다시 읽기</a>' in html
    assert notifications.LOAD_FAIL in html


def test_old_single_kind_bookmark_stays_a_kind_pick():
    """옛 즐겨찾기 `?kind=decision` 은 칩으로 접지 않는다 — 칩이 이제 종류 묶음이 아니라 갈래라 종류 고름 그대로다."""
    _store("decision_resume", "결정 재개 하나", sent=1)
    html = notifications.render_page("tok", kind="decision")
    chips = _chip_row(html)
    assert '<summary class="chip on" data-more-n>' in chips and 'value="decision" checked' in chips
    assert 'value="decision_resume" checked' not in chips
    assert "결정 알림만 보는 중" in html and "결정 재개 하나" not in html


def test_parse_kinds_takes_repeats_and_commas_and_drops_unknown():
    assert notifications.parse_kinds(["merge", "decision,bogus", ""]) == ("decision", "merge")
    assert notifications.parse_kinds("cal_soon") == ("cal_soon",)
    assert notifications.parse_kinds("decision") == ("decision",)                       # 접지 않는다
    assert notifications.parse_kinds([]) == ()


def test_parse_lane_drops_unknown():
    assert notifications.parse_lane("alert") == "alert" and notifications.parse_lane("x") == ""
    assert notifications.parse_lane("") == ""


def test_route_passes_repeated_kind_params():
    _store("decision", "결정 길", sent=1)
    _store("report_done", "리포트 길", sent=1, at="2026-12-03T10:01:00")
    _store("merge", "머지 길", sent=1, at="2026-12-03T10:02:00")
    with LiveConsole() as c:
        code, html = c.get("/notifications?kind=decision&kind=report_done")
    assert code == 200 and "결정 길" in html and "리포트 길" in html and "머지 길" not in html


def test_route_passes_lane_param():
    _store("blocked", "세션 막힘", sent=1)
    _store("blocked", "머지 보류", sent=1, at="2026-12-03T10:01:00", refs='{"lane": "alert"}')
    _store("merge_fail", "머지 실패 하나", sent=1, at="2026-12-03T10:02:00")
    with LiveConsole() as c:
        code, html = c.get("/notifications?lane=alert&kind=blocked")
        _c2, frag = c.get("/notifications?frag=list&lane=alert")
    assert code == 200 and "머지 보류" in html and "세션 막힘" not in html and "머지 실패 하나" not in html
    assert "머지 실패 하나" in frag and "세션 막힘" not in frag


# ── 상태 꼬리 낱말 ──────────────────────────────────────────────────────────

def test_no_sent_pill_and_send_fail_word_only_on_failed_rows():
    _store("decision", "보낸 결정", sent=1)
    _store("decision", "못 간 결정", sent=0, err="ntfy: 발송 실패", at="2026-12-03T10:01:00")
    _store("merge", "묶인 머지", sent=0, gate="notice", at="2026-12-03T10:02:00")
    _store("blocked", "겹친 막힘", sent=0, gate="dedup", at="2026-12-03T10:03:00")
    html = notifications.render_page("tok")
    assert "발송</span>" not in html and "pill ok" not in html
    assert html.count(notifications.SEND_FAIL_WORD) == 1
    assert '<span class="nst bad">못 보냄</span>' in _row_html(html, "못 간 결정")
    assert "nst" not in _row_html(html, "보낸 결정")
    assert '<span class="nst">낮 묶음</span>' in _row_html(html, "묶인 머지")
    assert '<span class="nst">중복</span>' in _row_html(html, "겹친 막힘")
    css = notifications._CSS
    assert ".row-detail .nst{color:var(--muted)}" in css
    assert "box-shadow:var(--pop-shadow)" in css and "rgba(" not in css        # 그림자는 토큰(리뷰 Minor 6)
    assert ".row-detail .nst.bad{color:var(--danger)" in css


# ── 빈·적재 실패 ────────────────────────────────────────────────────────────

def test_empty_lines_say_what_is_shown():
    assert notifications.EMPTY_ALL in notifications.render_page("tok")
    _store("decision", "결정 하나", sent=1)
    html = notifications.render_page("tok", lane="alert")
    assert notifications.EMPTY_FILTER in html and notifications.EMPTY_ALL not in html


def test_load_failure_is_one_line_with_the_reason(monkeypatch):
    def boom(*_a, **_k):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(notify, "recent", boom)
    html = notifications.render_page("tok", kind=("decision", "decision_resume"))
    assert f"{notifications.LOAD_FAIL} — database is locked" in html
    assert 'href="/notifications?kind=decision&amp;kind=decision_resume" data-keepq>다시 읽기</a>' in html
    assert '<div class="chips nchips">' in html                     # 칩 줄은 산다
    assert "알림 설정" not in html


# ── 이 갈래 읽음(이슈 #20485 8-2) ──────────────────────────────────────────

def _unread_titles(lane=""):
    c = tracker.connect()
    try:
        rows = notify.recent(c, lanes=(lane,) if lane else (), limit=-1, fold=True)
        return sorted(r["title"] for r in rows if not r["is_read"])
    finally:
        c.close()


def _lane_seed():
    _store("decision", "결정 하나", sent=1)                                     # ask
    _store("merge_fail", "머지 실패 하나", sent=1, at="2026-12-03T10:01:00")      # alert
    _store("blocked", "머지 보류", sent=1, at="2026-12-03T10:02:00", refs='{"lane": "alert"}')    # alert(덮음)
    _store("blocked", "세션 막힘", sent=1, at="2026-12-03T10:03:00")             # ask
    _store("session_end", "세션 끝", sent=1, at="2026-12-03T10:04:00")           # log


def test_lane_clear_button_stands_only_in_a_lane_with_unread():
    _lane_seed()
    clear = 'class="nlane-clear"'
    assert clear not in notifications.render_page("tok")                       # 거르지 않은 화면에는 없다
    assert clear not in notifications.render_page("tok", kind=("blocked",))    # 종류만 골라도 갈래가 아니다
    chips = _chip_row(notifications.render_page("tok", lane="alert", kind=("blocked",), q="보류"))
    form = chips[chips.index(clear) - len('<form '):chips.index("</form>", chips.index(clear)) + 7]
    assert 'action="/notifications/read"' in form and 'name="token" value="tok"' in form
    assert '<input type="hidden" name="lane" value="alert">' in form and '<input type="hidden" name="kind" value="blocked">' in form
    assert '<input type="hidden" name="q" value="보류" data-keepq>' in form and "이 갈래 읽음</button>" in form
    assert chips.index(clear) < chips.index('<details class="nmore">') # 칩 줄 끝 모양(`</details></div>`)은 그대로
    assert "order:2" in notifications._CSS.split(".nlane-clear{")[1].split("}")[0]
    # 거르기 글에 맞는 안 읽은 줄이 없으면 눌러도 바뀔 것이 없으니 단추도 없다
    assert clear not in notifications.render_page("tok", lane="alert", q="없는 글 zz")
    # 그 갈래에 안 읽은 줄이 없으면 단추도 없다
    c = tracker.connect()
    try:
        notify.mark_lane_read(c, "log")
    finally:
        c.close()
    assert clear not in notifications.render_page("tok", lane="log")
    assert clear in notifications.render_page("tok", lane="alert")


def _bare(loc):
    """돌아갈 주소에서 방금 읽은 표식(`read=`, 이슈 #20680)을 뗀 것 — 표식이 있어야 「되돌리기」가 선다."""
    got = re.sub(r"[?&]read=\d{4}-\d\d-\d\dT[\d:]{8}\.\d{6}$", "", loc)
    assert got != loc, loc
    return got


def test_handle_read_lane_marks_only_that_lane():
    _lane_seed()
    code, _b, loc = notifications.handle_read({"lane": ["alert"]})
    assert code == 200 and _bare(loc) == "/notifications?lane=alert"
    assert _unread_titles() == ["결정 하나", "세션 끝", "세션 막힘"]            # 이상 둘만 읽음, 나머지 갈래는 그대로
    code, _b, loc = notifications.handle_read({"all": ["1"]})
    assert _unread_titles() == []                                              # 「모두 읽음」은 그대로 전부


def test_handle_read_lane_honours_kind_and_text_filters():
    _lane_seed()
    _store("merge_fail", "머지 실패 둘", sent=1, at="2026-12-03T10:05:00")        # alert
    _store("blocked", "머지 보류 둘", sent=1, at="2026-12-03T10:06:00", refs='{"lane": "alert"}')    # alert
    _code, _b, loc = notifications.handle_read({"lane": ["alert"], "kind": ["blocked"]})
    assert _bare(loc) == "/notifications?lane=alert&kind=blocked"                       # 보던 화면으로 돌아간다
    assert _unread_titles("alert") == ["머지 실패 둘", "머지 실패 하나"]          # 종류 고름 안 것만
    _code, _b, loc = notifications.handle_read({"lane": ["alert"], "q": ["둘"]})
    assert _bare(loc) == "/notifications?lane=alert&q=%EB%91%98"
    assert _unread_titles("alert") == ["머지 실패 하나"]                         # 글에 맞는 줄만
    assert _unread_titles("ask") == ["결정 하나", "세션 막힘"] and _unread_titles("log") == ["세션 끝"]
    notifications.handle_read({"lane": ["nope"]})                                # 모르는 갈래는 아무것도 읽지 않는다
    assert _unread_titles("alert") == ["머지 실패 하나"]


def test_unread_count_takes_kinds():
    _lane_seed()
    c = tracker.connect()
    try:
        assert notify.unread_count(c, lanes=("alert",), fold=True) == 2
        assert notify.unread_count(c, lanes=("alert",), fold=True, kinds=("blocked",)) == 1
        assert notify.unread_count(c, lanes=("alert",), fold=True, kinds=("decision",)) == 0
    finally:
        c.close()
