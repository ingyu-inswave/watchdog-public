"""알림함 판 3(이슈 #2308, 시안 `specs/2026-12-03-console-all-screens-mockups/A/decisions.md` 판단 7·8·9·17, 결정 2308.1 답 3).

- 제목 머리 이모지는 **화면에서만** 뗀다 — 원장 글과 폰으로 나가는 글은 그대로다.
- 행 머리 아이콘은 갈래 여섯(결정·막힘·실패·리포트·일정·그 밖) 가운데 하나다.
- 칩은 「모두」 + 결정·리포트·막힘·머지 실패 + 「갈래 더」(나머지 종류 체크 목록)이고 칩에 수가 없다. 처음 열면 「모두」다.
- 「발송」 알약은 없다. 보내지 못한 것만 꼬리 「못 보냄」(`--danger`), 게이트에 막힌 것은 회색 사유 낱말.
"""
import re
import sqlite3

import config
import notifications
import notify
import tracker
from helpers import LiveConsole, capture_notes


def _store(kind, title, *, sent=0, gate="", err="", at="2026-12-03T10:00:00"):
    c = tracker.connect()
    try:
        nid = notify._store(c, at, kind, title, "", "", 3, None, "", gate)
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

def test_emoji_is_stripped_on_screen_but_stored_and_sent_text_is_unchanged(monkeypatch):
    sent = capture_notes(monkeypatch)
    c = tracker.connect()
    try:
        notify.emit("decision", "🧭 결정 필요: #12 길 고르기", prio=4, now="2026-12-03T10:00:00", conn=c)
        stored = c.execute("SELECT title FROM notification").fetchone()[0]
    finally:
        c.close()
    assert stored == "🧭 결정 필요: #12 길 고르기"                  # 원장 글 그대로
    assert sent and sent[0]["title"] == "🧭 결정 필요: #12 길 고르기"   # 폰(ntfy)으로 나간 글 그대로
    html = notifications.render_page("tok")
    assert "🧭" not in html
    assert '<div class="row-name">결정 필요: #12 길 고르기</div>' in html


def test_strip_emoji_covers_the_measured_heads_and_keeps_text_heads():
    for head in ("■", "🧭", "🔀", "🏁", "⏸", "🔴", "✅", "▶", "🚀", "⛔", "🕒", "🗺️", "🗂", "⏫", "👩‍💻", "1️⃣"):
        assert notifications.strip_emoji(f"{head} 제목") == "제목", head
    assert notifications.strip_emoji("🔴✅  두 개") == "두 개"
    for keep in ("「한눈에」 보기", "#12 결정", "[판 밖] 등록", "/code 열기", "제목 ✅ 가운데"):
        assert notifications.strip_emoji(keep) == keep
    assert notifications.strip_emoji("🧭") == "🧭"              # 그림만 있는 제목은 지우지 않는다
    assert notifications.strip_emoji("") == ""


# ── 갈래 아이콘 ─────────────────────────────────────────────────────────────

def test_every_kind_maps_to_one_of_six_branches_with_the_decided_icons():
    icons = {k: v[1] for k, v in notifications.BRANCHES.items()}
    assert icons == {"decision": "call_split", "blocked": "pause_circle", "fail": "warning",
                     "report": "description", "sched": "event", "other": "notifications"}
    for k in notify.KINDS:
        assert notifications.branch_of(k) in notifications.BRANCHES
    assert {k for k in notify.KINDS if notifications.branch_of(k) == "decision"} == {"decision", "decision_resume"}
    assert {k for k in notify.KINDS if notifications.branch_of(k) == "report"} == {"report_done", "report_ask"}
    assert {k for k in notify.KINDS if notifications.branch_of(k) == "blocked"} == {"blocked", "launch_blocked"}
    assert notifications.branch_of("merge_fail") == "fail"
    assert notifications.branch_of("ci") == "fail"                # CI 빨강
    assert notifications.branch_of("watch_fail") == "fail"        # 감시 실패·실행기 꺼짐
    assert {k for k in notify.KINDS if notifications.branch_of(k) == "fail"} == {"merge_fail", "watch_fail", "ci"}
    assert notifications.branch_of("cal_soon") == "sched"
    assert notifications.branch_of("session_end") == "other"
    assert notifications.branch_of("처음 보는 종류") == "other"


def test_branch_chips_and_icon_branches_agree():
    """결정·리포트·막힘 칩이 거르는 종류 = 그 갈래 아이콘이 서는 종류 — 「결정」 아이콘인데 「결정」 칩에서 안 보이는 행이 없다."""
    chips = dict(notifications.CHIPS)
    for name, br in (("결정", "decision"), ("리포트", "report"), ("막힘", "blocked")):
        assert set(chips[name]) == {k for k in notify.KINDS if notifications.branch_of(k) == br}


def test_row_head_icon_and_tail_kind_word():
    _store("merge_fail", "머지 게이트 red", sent=1)
    _store("perm_ask", "권한 창: m98", sent=1, at="2026-12-03T10:01:00")
    html = notifications.render_page("tok")
    fail = _row_html(html, "머지 게이트 red")
    assert '<span class="nic" title="갈래: 실패"><span class="msr" aria-hidden="true">warning</span></span>' in fail
    assert '<div class="row-detail">' in fail and "· 머지 실패" in fail          # 꼬리 줄이 같은 말을 글로
    other = _row_html(html, "권한 창: m98")
    assert '>notifications</span>' in other and "· 권한 창" in other


# ── 칩 ────────────────────────────────────────────────────────────────────

def _chip_row(html):
    a = html.index('<div class="chips nchips">')
    return html[a:html.index("</details></div>", a)]


def test_first_open_is_all_and_chips_have_no_counts():
    for i in range(3):
        _store("decision", f"결정 {i}", sent=1, at=f"2026-12-03T10:0{i}:00")
    html = notifications.render_page("tok")
    chips = _chip_row(html)
    labels = re.findall(r'<a class="chip[^"]*"[^>]*>(?:<span class="msr"[^>]*>check</span>)?([^<]+)</a>', chips)
    assert labels == ["모두", "결정", "리포트", "막힘", "머지 실패"]
    assert '<a class="chip on" aria-current="true" href="/notifications"><span class="msr" aria-hidden="true">check</span>모두</a>' in chips
    assert not re.search(r"\d", "".join(labels))                       # 칩에 수가 없다(판단 17)
    assert "filter_list</span>갈래 더" in chips


def test_more_list_holds_every_remaining_kind_and_all_kinds_stay_reachable():
    html = notifications.render_page("tok")
    chips = _chip_row(html)
    boxes = re.findall(r'<input type="checkbox" name="kind" value="([^"]+)"', chips)
    assert boxes == notifications.more_kinds()
    assert set(boxes) | notifications.CHIP_KINDS == set(notify.KINDS)
    assert not set(boxes) & notifications.CHIP_KINDS


def test_chip_filters_two_kinds_and_lights_only_that_chip():
    _store("decision", "결정 하나", sent=1)
    _store("decision_resume", "결정 재개", sent=1, at="2026-12-03T10:01:00")
    _store("merge", "머지 끝", sent=0, gate="notice", at="2026-12-03T10:02:00")
    html = notifications.render_page("tok", kind=("decision", "decision_resume"))
    assert "결정 하나" in html and "결정 재개" in html and "머지 끝" not in html
    chips = _chip_row(html)
    assert chips.count('class="chip on"') == 1
    assert 'href="/notifications?kind=decision&amp;kind=decision_resume"><span class="msr" aria-hidden="true">check</span>결정</a>' in chips
    assert "결정 알림만 보는 중" in html


def test_old_single_chip_kind_bookmark_folds_into_its_chip():
    """옛 즐겨찾기 `?kind=decision`(판 3 전 칩 하나 = 종류 하나)은 그 종류가 든 칩 묶음으로 접힌다 — 「결정」 칩이 켜지고
    짝 종류(decision_resume)도 보인다. 접지 않으면 「갈래 더」가 아무 칸도 체크 안 된 채 켜진다(리뷰 Minor 5)."""
    _store("decision_resume", "결정 재개 하나", sent=1)
    for kind, chip in (("decision", "결정"), ("report_ask", "리포트"), ("launch_blocked", "막힘"), ("merge_fail", "머지 실패")):
        html = notifications.render_page("tok", kind=kind)
        chips = _chip_row(html)
        on = re.findall(r'<a class="chip on"[^>]*><span class="msr" aria-hidden="true">check</span>([^<]+)</a>', chips)
        assert on == [chip], kind
        assert '<summary class="chip on">' not in chips, kind
        assert f"{chip} 알림만 보는 중" in html, kind
    assert "결정 재개 하나" in notifications.render_page("tok", kind="decision")


def test_old_single_non_chip_kind_bookmark_checks_its_box_and_names_it():
    html = notifications.render_page("tok", kind="merge")
    chips = _chip_row(html)
    assert '<summary class="chip on">' in chips                       # 칩 밖 종류는 「갈래 더」가 켜진다
    assert 'value="merge" checked' in chips                           # 그 칸이 체크돼 있다
    assert "머지 알림만 보는 중" in html                                # 필터 줄이 종류 이름을 말한다


def test_parse_kinds_takes_repeats_and_commas_and_drops_unknown():
    assert notifications.parse_kinds(["merge", "decision,bogus", ""]) == ("decision", "merge")
    assert notifications.parse_kinds("cal_soon") == ("cal_soon",)
    assert notifications.parse_kinds("decision") == ("decision", "decision_resume")     # 칩 종류 하나는 칩 묶음으로
    assert notifications.parse_kinds(["merge_fail"]) == ("merge_fail",)
    assert notifications.parse_kinds([]) == ()


def test_route_passes_repeated_kind_params():
    _store("decision", "결정 길", sent=1)
    _store("report_done", "리포트 길", sent=1, at="2026-12-03T10:01:00")
    _store("merge", "머지 길", sent=1, at="2026-12-03T10:02:00")
    with LiveConsole() as c:
        code, html = c.get("/notifications?kind=decision&kind=report_done")
    assert code == 200 and "결정 길" in html and "리포트 길" in html and "머지 길" not in html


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


def test_team_mode_send_fail_word_only_on_real_send_failures(monkeypatch):
    """팀 모드는 사람별 사정(웹훅 없음·조용시간)이 `send_error` 에 접혀 `sent=0` 이어도 고장이 아니다 — 실제로 보내다 못 보낸
    묶음(`notify.SEND_FAILED`)이 있을 때만 「못 보냄」이다(`notify.sink_health` 와 같은 판정, 리뷰 Minor 3)."""
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    no_hook = {"sent": 0, "gate": "", "send_error": f"{notify.NO_WEBHOOK}: ann"}
    failed = {"sent": 0, "gate": "", "send_error": f"{notify.SEND_FAILED}: bob; {notify.NO_WEBHOOK}: ann"}
    assert notifications.status_word(no_hook) == ""
    assert notifications.status_word(failed) == '<span class="nst bad">못 보냄</span>'
    monkeypatch.setattr(config, "CONSOLE_MODE", "personal")             # 개인 모드는 게이트 통과 + 미발송이면 못 보냄
    assert notifications.status_word(no_hook) == '<span class="nst bad">못 보냄</span>'


# ── 빈·적재 실패 ────────────────────────────────────────────────────────────

def test_empty_lines_say_what_is_shown():
    assert notifications.EMPTY_ALL in notifications.render_page("tok")
    _store("decision", "결정 하나", sent=1)
    html = notifications.render_page("tok", kind=("merge_fail",))
    assert notifications.EMPTY_FILTER in html and notifications.EMPTY_ALL not in html


def test_load_failure_is_one_line_with_the_reason(monkeypatch):
    def boom(*_a, **_k):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(notify, "recent", boom)
    html = notifications.render_page("tok", kind=("decision", "decision_resume"))
    assert f"{notifications.LOAD_FAIL} — database is locked" in html
    assert 'href="/notifications?kind=decision&amp;kind=decision_resume">다시 읽기</a>' in html
    assert '<div class="chips nchips">' in html                     # 칩 줄은 산다
    assert "알림 설정" not in html
