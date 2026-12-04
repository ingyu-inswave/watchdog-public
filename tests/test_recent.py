"""`/recent` 「최근 처리」 그물(이슈 #477 4항).

**제목 문자열로 자리를 단언하지 않는다** — 콘솔 껍데기에 「새 이슈」 같은 글자가
이미 있어 `html.index("…")` 가 카드가 아니라 내비 버튼을 잰다(이 판의 Task 1 이
실제로 밟았다). 앵커는 `href="/issues/<id>"`·`class="chip on"` 처럼 한 번만 나오는
마크업으로 잡는다.
"""
import datetime as dt
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import recent  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402
from helpers import LiveConsole  # noqa: E402

# `ui.page` 머리(`.top`)의 끝 — 본문 첫 요소를 짚는 앵커(test_phone_sheet 와 같은 값).
TOP_END = '<span class="tslbl">검색</span><kbd>/</kbd></a></div>'   # 머리 검색 단추 끝(#1409 — 칸 꼴 「검색」·`/`)


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    c = tracker.connect()
    yield c
    c.close()


def _ago(hours):
    return (dt.datetime.now() - dt.timedelta(hours=hours)).strftime(
        "%Y-%m-%dT%H:%M:%S")


def _event(conn, kind, at, issue_id=None, detail="", bg_id=""):
    """`at` 을 골라 박는 이벤트 — `tracker.add_event` 는 지금 시각만 찍는다.

    **오래된 것부터 박아라.** `session_event` 는 append-only 라 라이브에선
    `id` 순서가 곧 시각 순서이고, `tracker.events` 의 상한(`ORDER BY id DESC
    LIMIT ?`)이 그 전제 위에 선다. 거꾸로 박은 픽스처는 라이브에 없는 상태를
    만들어 **그물이 틀린 가정에 동의**하게 만든다(여러 건을 한 번에 심는
    테스트는 `_closes` 를 써라)."""
    conn.execute("INSERT INTO session_event(at,kind,issue_id,bg_id,detail)"
                 " VALUES(?,?,?,?,?)", (at, kind, issue_id, bg_id, detail))
    conn.commit()


def _closes(conn, hours_by_issue):
    """{이슈: 몇 시간 전} 를 **오래된 것부터** 박는다(위 `_event` 주석)."""
    for iid, h in sorted(hours_by_issue.items(), key=lambda kv: -kv[1]):
        _event(conn, "close", _ago(h), iid)


def _merge(conn, issue_id, branch, at, state="merged", repo="edge", detail=""):
    conn.execute(
        "INSERT INTO merge_request(issue_id,repo,branch,base,green,state,"
        "detail,created,updated) VALUES(?,?,?,'develop','초록',?,?,?,?)",
        (issue_id, repo, branch, state, detail, at, at))
    conn.commit()


def _rows_of(html):
    """카드 안 `.rows` 덩어리 — 칩·머리·껍데기와 섞이지 않게 잘라 온다.

    끝 표식은 `<nav>`(하단 탭)다 — `ui.page` 는 본문 바로 뒤에 그것을 낸다.
    `</div></div>` 으로 끊으면 **첫 행에서 잘린다**(행 자체가 그 꼴이다)."""
    return html[html.index('<div class="rows">'):html.index("<nav>")]


# ── 기간 칩 ──────────────────────────────────────────────────────────────

def test_chips_are_the_three_periods_and_default_is_7d(conn):
    html = recent.render_page({})
    for v, label, _d in recent.PERIODS:
        assert f'href="/recent?p={v}"' in html, v
        assert f">{label}</a>" in html, label
    assert 'class="chip on" href="/recent?p=7"' in html


def test_each_period_widens_the_window(conn):
    a = tracker.create(conn, "12시간 전", size="M")
    b = tracker.create(conn, "3일 전", size="M")
    c = tracker.create(conn, "20일 전", size="M")
    _closes(conn, {a: 12, b: 24 * 3, c: 24 * 20})
    seen = {}
    for p in ("1", "7", "30"):
        html = recent.render_page({"p": [p]})
        seen[p] = {i for i in (a, b, c) if f'href="/issues/{i}"' in html}
    assert seen["1"] == {a}
    assert seen["7"] == {a, b}
    assert seen["30"] == {a, b, c}


def test_bad_period_folds_to_the_default_instead_of_dying(conn):
    """옛 링크·손으로 친 값이 500 이 되면 안 된다."""
    assert recent.parse_period("nope") == recent.DEFAULT_PERIOD
    assert recent.parse_period("") == recent.DEFAULT_PERIOD
    assert 'class="chip on" href="/recent?p=7"' in recent.render_page(
        {"p": ["nope"]})


# ── 어떤 종류를 세는가 ───────────────────────────────────────────────────

def test_close_report_and_merge_are_listed(conn):
    a = tracker.create(conn, "닫힌 것", size="M")
    b = tracker.create(conn, "리포트 낸 것", size="M")
    c = tracker.create(conn, "머지된 것", size="M")
    _event(conn, "close", _ago(1), a)
    _event(conn, "report", _ago(2), b, detail="1차 결과")
    _merge(conn, c, "i9-branch", _ago(3))
    html = recent.render_page({})
    for i in (a, b, c):
        assert f'href="/issues/{i}"' in html, i
    assert "i9-branch" in html


def test_start_and_nag_and_undo_kinds_stay_out(conn):
    """시작(launch·attach)·독촉(decision_*)·취소(reopen)·세션 청소(cleanup)는
    '처리' 가 아니다 — 하나라도 새면 이 화면은 `/sessions` 타임라인의 사본이
    된다."""
    ghost = tracker.create(conn, "안 나와야 하는 것", size="M")
    for kind in ("launch", "auto_launch", "attach", "reopen",
                 "decision_reopen", "decision_warn", "decision_remind"):
        _event(conn, kind, _ago(1), ghost)
    _event(conn, "cleanup", _ago(1), None, detail="3개: aaaa bbbb")
    html = recent.render_page({})
    assert f'href="/issues/{ghost}"' not in html
    assert "aaaa bbbb" not in html
    assert "처리된 것이 없다" in html


def test_failed_and_canceled_merges_stay_out(conn):
    ok = tracker.create(conn, "머지됨", size="M")
    bad = tracker.create(conn, "머지 실패", size="M")
    gone = tracker.create(conn, "취소됨", size="M")
    _merge(conn, ok, "good-branch", _ago(1))
    _merge(conn, bad, "bad-branch", _ago(1), state="failed")
    _merge(conn, gone, "dead-branch", _ago(1), state="canceled")
    html = recent.render_page({})
    assert "good-branch" in html
    assert "bad-branch" not in html and "dead-branch" not in html


def test_merge_row_names_the_repo(conn):
    """카드가 어느 저장소 머지인지 말해야 한다 — 두 저장소가 같은 큐를 탄다."""
    i = tracker.create(conn, "저장소 표기", size="M")
    _merge(conn, i, "claude-branch", _ago(1), repo="claude")
    assert "claude-home" in recent.render_page({})


# ── 삭제된 이슈 ─────────────────────────────────────────────────────────

def test_deleted_issue_row_shows_but_never_links(conn):
    """이벤트 행은 감사 기록이라 이슈가 지워져도 남는다 — 링크를 감으면
    눌러서 404 다(오늘 화면·`/sessions` 타임라인과 같은 규칙)."""
    gone = tracker.create(conn, "곧 지울 이슈", size="M")
    alive = tracker.create(conn, "살아 있는 이슈", size="M")
    _event(conn, "close", _ago(1), gone)
    _event(conn, "close", _ago(2), alive)
    tracker.delete(conn, gone)
    html = recent.render_page({})
    assert f"#{gone}(삭제됨)" in html
    assert f'href="/issues/{gone}"' not in html
    assert f'href="/issues/{alive}"' in html          # 양 상태 — 산 이슈는 그대로 링크


def test_deleted_issue_merge_row_also_has_no_anchor(conn):
    gone = tracker.create(conn, "머지 뒤 지운 이슈", size="M")
    _merge(conn, gone, "orphan-branch", _ago(1))
    tracker.delete(conn, gone)
    html = recent.render_page({})
    assert "orphan-branch" in html and f'href="/issues/{gone}"' not in html


# ── 순서·페이징 ─────────────────────────────────────────────────────────

def test_newest_first_across_both_sources(conn):
    a = tracker.create(conn, "먼저", size="M")
    b = tracker.create(conn, "나중", size="M")
    _event(conn, "close", _ago(5), a)
    _merge(conn, b, "late-branch", _ago(1))
    rows = _rows_of(recent.render_page({}))
    assert rows.index("late-branch") < rows.index(f'href="/issues/{a}"')


def test_cap_and_more_link(conn):
    ids = [tracker.create(conn, f"일 {k}", size="M") for k in range(recent.PAGE + 10)]
    _closes(conn, {i: 1 + k / 100 for k, i in enumerate(ids)})
    html = recent.render_page({})
    assert len(re.findall(r'href="/issues/\d+"', _rows_of(html))) == recent.PAGE
    assert f'href="/recent?p=7&amp;n={recent.PAGE * 2}"' in html
    wide = recent.render_page({"n": [str(recent.PAGE * 2)]})
    assert len(re.findall(r'href="/issues/\d+"',
                          _rows_of(wide))) == recent.PAGE + 10
    assert "더 보기" not in wide                      # 끝까지 왔으면 버튼도 없다


def test_n_is_a_cap_not_an_offset(conn):
    """`?n=` 은 상한이다 — 늘린 목록이 앞 목록을 **포함**해야 새 행이 끼어들어도
    같은 행을 두 번 보이거나 건너뛰지 않는다(`/notifications` 관례)."""
    assert recent.parse_n("0") == recent.PAGE
    assert recent.parse_n("쓰레기") == recent.PAGE
    assert recent.parse_n("99999") == recent.MAX_N
    ids = [tracker.create(conn, f"행 {k}", size="M") for k in range(5)]
    _closes(conn, {i: 1 + k for k, i in enumerate(ids)})
    small = re.findall(r'href="/issues/(\d+)"', _rows_of(
        recent.render_page({"n": ["2"]})))
    big = re.findall(r'href="/issues/(\d+)"', _rows_of(
        recent.render_page({"n": ["4"]})))
    assert big[:len(small)] == small


def test_count_pill_says_more_when_capped(conn):
    """상한에 걸렸는데 알약이 그냥 `50` 이면 "그 창에 50건뿐" 이라는 거짓말이다.
    반대로 다 보여 준 화면에 `+` 가 붙으면 없는 꼬리를 있다고 말한다 — 양쪽을
    같이 잰다."""
    ids = [tracker.create(conn, f"건 {k}", size="M") for k in range(recent.PAGE + 3)]
    _closes(conn, {i: 1 + k / 100 for k, i in enumerate(ids)})
    capped = ui.pill("idle", f"{recent.PAGE}+")
    whole = ui.pill("idle", str(recent.PAGE + 3))
    assert capped in recent.render_page({})
    full = recent.render_page({"n": [str(recent.PAGE + 10)]})
    assert whole in full and capped not in full


# ── 폰 폭·껍데기 계약 ───────────────────────────────────────────────────

def test_period_chips_never_sit_in_the_subnav_slot(conn):
    """폰(≤1023px·pointer:coarse)은 `body > .top + .chips{display:none}` 로
    **`.top` 바로 뒤의 `.chips` 한 칸**을 걷는다 — 서브탭 자리라서다(폰은
    하단 시트가 그 몫을 한다). 기간 필터 띠가 그 칸에 앉으면 폰에서 통째로
    사라진다(`/decisions?chrome=0` 실측).

    #477 4항으로 `/recent` 가 SUBNAV 에 등재되면서 이 화면에도 그 칸이 생겼다
    — 그러니 재는 것은 "본문이 `.chips` 로 시작하나" 가 아니라 **그 칸에 든
    것이 기간 칩인가** 다. 등재 여부와 무관하게 성립하는 단언이다."""
    html = recent.render_page({})
    rest = html[html.index(TOP_END) + len(TOP_END):]
    if re.match(r'<div class="chips"(?: data-subnav="[^"]*")?>', rest):
        slot = rest[:rest.index("</div>") + 6]
        assert 'href="/recent?p=' not in slot, \
            f"기간 칩이 서브탭 칸에 앉았다 — 폰에서 사라진다: {slot[:120]}"
        assert 'href="/recent"' in slot, \
            f"서브탭 칸인데 /recent 가 안 켜져 있다: {slot[:120]}"
    assert 'href="/recent?p=' in html               # 기간 칩은 있다(사라진 게 아니다)


def test_period_chips_live_inside_the_card(conn):
    """기간 칩의 위치를 `.chips` 로 재지 마라 — 서브탭 띠도 `.chips` 라
    첫 히트가 서브탭이다. 앵커는 이 화면에만 있는 `href="/recent?p=` 다."""
    html = recent.render_page({})
    assert html.index('<div class="card">') < html.index('href="/recent?p=')


# ── 라우트 배선 ─────────────────────────────────────────────────────────

def test_route_serves_the_screen_and_passes_the_query(conn):
    """렌더 함수를 직접 부르는 그물은 `do_GET` 분기를 한 줄도 안 지난다 —
    라우트가 `q` 를 안 넘겨도 초록이다."""
    i = tracker.create(conn, "라우트 확인", size="M")
    _event(conn, "close", _ago(2), i)
    with LiveConsole() as con:
        status, html = con.get("/recent")
        assert status == 200 and f'href="/issues/{i}"' in html
        status, html = con.get("/recent?p=1")
        assert status == 200
        assert 'class="chip on" href="/recent?p=1"' in html


# ── 상한에 닿으면 버튼이 아니라 말이다 (독립 리뷰 I2) ────────────────────

def test_more_link_stops_at_the_cap_instead_of_looping(conn):
    """`parse_n` 이 `MAX_N` 에서 자르므로 상한을 넘는 링크는 **같은 행**을
    다시 낸다 — 눌러도 화면이 한 줄도 안 바뀌고 아무 말도 없다. 이 화면이
    생긴 이유가 "목록이 너무 짧다" 인데 똑같은 조용한 절단이 상한 자리에
    재현되는 꼴이라, 거기서는 기간을 좁히라고 말해야 한다."""
    assert f"n={recent.MAX_N + recent.PAGE}" not in recent._more_link("30", recent.MAX_N)
    assert "btn" not in recent._more_link("30", recent.MAX_N), "상한에선 버튼이 아니다"
    assert "기간 칩" in recent._more_link("30", recent.MAX_N)
    # 상한 아래는 종전대로 버튼이고, 다음 값이 상한을 안 넘는다.
    under = recent._more_link("30", recent.MAX_N - 10)
    assert 'class="btn' in under and f"n={recent.MAX_N}" in under


def test_cap_is_reachable_by_clicking_more(conn):
    """`n` 은 `PAGE` 배수로만 오르므로 상한이 그 격자 밖이면 버튼이 영영
    상한에 안 닿는다 — 그러면 위 그물이 도달 불가 코드를 재는 셈이 된다."""
    n = recent.PAGE
    for _ in range(100):
        if n >= recent.MAX_N:
            break
        nxt = recent._more_link("30", n)
        assert 'class="btn' in nxt
        n = recent.parse_n(nxt.split("n=")[1].split('"')[0])
    assert n == recent.MAX_N, f"더 보기로 상한에 정확히 닿지 못한다: {n}"


# ── 「지금 진행」 카드 (이슈 #770) ─────────────────────────────────────────
# 앵커는 「지금 진행」이다 — 콘솔 껍데기(`ui.py`)에 없는 글자라 카드만 잡는다.

def _agent(bg, state, name="", started=""):
    return {"id": bg, "state": state, "name": name or bg, "startedAt": started}


def _ms_ago(minutes):
    return str(int((dt.datetime.now() - dt.timedelta(minutes=minutes))
                   .timestamp() * 1000))


def test_now_card_lists_working_and_blocked_sessions(conn):
    """도는 세션과 입력 기다리는 세션이 이슈 링크와 함께 선다. done 세션은
    진행이 아니다. 「입력 기다림」 근거는 잡 tempo 다(이슈 #1024)."""
    from helpers import write_job_state
    write_job_state("bbbb2222", {"tempo": "blocked"})
    w = tracker.create(conn, "도는 일", size="M")
    b = tracker.create(conn, "막힌 일", size="M")
    tracker.add_session(conn, w, "w", bg_id="aaaa1111")
    tracker.add_session(conn, b, "b", bg_id="bbbb2222")
    agents = {"aaaa1111": _agent("aaaa1111", "working", started=_ms_ago(5)),
              "bbbb2222": _agent("bbbb2222", "blocked"),
              "cccc3333": _agent("cccc3333", "done", name="끝난 세션")}
    html = recent.now_card(agents, conn=conn)
    assert "도는 세션 1건" in html and "입력 기다림 1건" in html
    assert f'href="/issues/{w}"' in html and f'href="/issues/{b}"' in html
    assert '시작 <span class="ts"' in html          # startedAt 이 시작 시각으로 선다
    assert "끝난 세션" not in html


def test_unknown_start_time_is_left_out_not_drawn_as_1970(conn):
    """`startedAt` 이 비었거나 숫자가 아니면 시작 시각을 **안 그린다** — 0 으로
    접으면 1970 년 시작이 된다."""
    i = tracker.create(conn, "도는 일", size="M")
    tracker.add_session(conn, i, "w", bg_id="aaaa1111")
    for raw in ("", "abc", None):
        agents = {"aaaa1111": _agent("aaaa1111", "working", started=raw)}
        html = recent.now_card(agents, conn=conn)
        assert "도는 세션 1건" in html, raw
        assert '시작 <span class="ts"' not in html, raw


def test_session_without_issue_shows_its_name_without_anchor(conn):
    agents = {"dddd4444": _agent("dddd4444", "working", name="손으로 띄운 세션")}
    html = recent.now_card(agents, conn=conn)
    assert "손으로 띄운 세션" in html and 'href="/issues/' not in html


def test_doing_issue_is_listed_once_and_wait_tag_is_named(conn):
    """세션 절에 선 이슈는 진행 절에 또 세우지 않는다(라이브 #768 은 세션이
    돌고, #720 은 세션 없이 doing 이었다). 대기 표식은 사람 말로 선다."""
    both = tracker.create(conn, "세션도 돌고 진행 상태", size="M")
    alone = tracker.create(conn, "세션 없이 진행 상태", size="M")
    idle = tracker.create(conn, "그냥 열린 일", size="M")
    tracker.update(conn, both, state="doing")
    tracker.update(conn, alone, state="doing", tags="wait:decision")
    tracker.add_session(conn, both, "x", bg_id="aaaa1111")
    html = recent.now_card({"aaaa1111": _agent("aaaa1111", "working")},
                           conn=conn)
    assert html.count(f'href="/issues/{both}"') == 1, "한 이슈를 두 번 세웠다"
    assert "진행 상태 이슈 1건" in html and f'href="/issues/{alone}"' in html
    assert "결정 대기" in html
    assert f'href="/issues/{idle}"' not in html      # 세션 없는 open 은 진행이 아니다


def test_wait_words_cover_every_wait_tag():
    """대기 표식이 하나 늘었는데 사람 말이 없으면 그 표식은 카드에서 조용히
    안 보인다."""
    import issues
    assert set(recent._WAIT_WORD) == set(issues.WAIT_TAGS)


def test_open_merges_are_listed_in_queue_order_with_hold_reason(conn):
    """머지 큐 미결은 큐가 미는 순서(실행 중 → 대기열 → 승인 대기)로 서고,
    보류 사유와 등록 시각이 행에 실린다(라이브 #724·#725 가 사흘간 보류 사유를
    `/merge` 에만 두고 멈춰 있었다). 끝난 머지는 진행이 아니다."""
    a = tracker.create(conn, "승인 대기", size="M")
    b = tracker.create(conn, "보류된 것", size="M")
    c = tracker.create(conn, "도는 것", size="M")
    d = tracker.create(conn, "끝난 것", size="M")
    _merge(conn, a, "br-waiting", _ago(1), state="waiting")
    _merge(conn, b, "br-approved", _ago(72), state="approved",
           detail="미커밋 변경이 머지 대상과 겹친다(x.md) — 정리한 뒤 다시 집는다")
    _merge(conn, c, "br-running", _ago(2), state="running", detail="게이트 실행 중")
    _merge(conn, d, "br-merged", _ago(3), state="merged")
    _merge(conn, d, "br-failed", _ago(3), state="failed")
    html = recent.now_card({}, conn=conn)
    assert "머지 큐 3건" in html and 'href="/merge"' in html
    at = [html.index(x) for x in ("br-running", "br-approved", "br-waiting")]
    assert at == sorted(at), "큐가 미는 순서가 아니다"
    assert "br-merged" not in html and "br-failed" not in html
    assert "미커밋 변경이 머지 대상과 겹친다" in html
    assert "3일 전" in html                            # 며칠째인지 말한다


def test_halted_queue_is_named_even_without_rows(conn):
    import config
    import merge_worker
    tracker.setting_set(conn, merge_worker.halt_key("edge"), "게이트 red")
    html = recent.now_card({}, conn=conn)
    assert "머지 큐 정지" in html
    assert config.merge_repo("edge")["label"] in html


def test_unknown_sessions_are_said_not_hidden(conn):
    """세션을 못 물어봤으면 그렇다고 말하고, 나머지 절은 그대로 선다 —
    세션 절만 빠진 카드가 '도는 세션 없음'으로 읽히면 안 된다."""
    i = tracker.create(conn, "진행 중", size="M")
    tracker.update(conn, i, state="doing")
    html = recent.now_card(None, "ssh 실패", conn=conn)
    assert "세션 상태를 못 물어봤다" in html and "ssh 실패" in html
    assert f'href="/issues/{i}"' in html


def test_nothing_in_progress_says_so(conn):
    assert "지금 진행 중인 것이 없다" in recent.now_card({}, conn=conn)


def test_route_puts_now_card_above_the_recent_list(conn):
    """카드는 라우트가 얹는다 — `render_page` 를 직접 부르는 그물은 그 배선을
    한 줄도 안 지난다."""
    i = tracker.create(conn, "진행 중인 일", size="M")
    tracker.update(conn, i, state="doing")
    with LiveConsole() as con:
        status, html = con.get("/recent")
    assert status == 200
    assert html.index("지금 진행") < html.index('href="/recent?p=')
    assert f'href="/issues/{i}"' in html
    assert "진행·최근 처리" in html


def test_render_page_without_lead_keeps_its_old_title(conn):
    html = recent.render_page({})
    assert "지금 진행" not in html and "진행·최근 처리" not in html


# ── 오늘 끝남 재료(#2349 Task 3 — 문항 18~21, 판단 7·44) ──────────────────

def _r(at, kind, iid, seq=0):
    return {"at": at, "kind": kind, "issue_id": iid, "detail": "", "seq": seq}


def test_today_done_merges_within_60s():
    rows = [_r("2026-12-04T22:10:00", "report", 2), _r("2026-12-04T22:06:37", "close", 1),
            _r("2026-12-04T22:06:24", "merge", 1), _r("2026-12-04T21:00:00", "report", 1)]
    got = recent.today_done(rows)
    assert [g["issue_id"] for g in got] == [2, 1]
    assert got[0]["kinds"] == ["report"]
    assert got[1]["kinds"] == ["close", "merge"] and got[1]["at"] == "2026-12-04T22:06:37"
    assert got[1]["last"] == "close"


def test_today_done_kind_order_is_close_merge_report():
    rows = [_r("2026-12-04T10:00:30", "report", 1), _r("2026-12-04T10:00:10", "merge", 1),
            _r("2026-12-04T10:00:00", "close", 1)]
    (g,) = recent.today_done(rows)
    assert g["kinds"] == ["close", "merge", "report"] and g["last"] == "report"


def test_today_done_limit_and_none_issue():
    rows = [_r("2026-12-04T12:00:00", "close", None)] + [
        _r(f"2026-12-04T11:{59 - i:02d}:00", "report", 100 + i) for i in range(5)]
    got = recent.today_done(rows, limit=3)
    assert [g["issue_id"] for g in got] == [100, 101, 102]


def test_today_counts():
    rows = [_r("2026-12-04T22:10:00", "report", 2), _r("2026-12-04T22:06:37", "close", 1),
            _r("2026-12-04T22:06:24", "merge", 1), _r("2026-12-04T21:00:00", "report", 1),
            _r("2026-12-04T20:00:00", "close", None)]
    assert recent.today_counts(rows) == {"close": 2, "merge": 1, "report": 2}


def test_today_since_is_midnight():
    assert recent.today_since(dt.datetime(2026, 12, 4, 13, 5)) == "2026-12-04T00:00:00"
