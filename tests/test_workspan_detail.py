"""#20134 판 C Task 10 — 이슈 상세의 일 층(머리 알약·둘째 줄, 계보 카드 맨 위 세 줄·막는 것·남겨 둔 것·전체 나무, `l` 키).

규칙 전문은 시안 `specs/2026-12-10-work-span-mockups/decisions.md` 판단 11~21·26·27·30~32·35·38·44·47 이다. 상세는 `render_issue_detail`
을 그대로 불러 HTML 로 잰다. 시각은 지금에서 거꾸로 잰 상대값만 쓴다(픽스처 절대 날짜 금지)."""
import datetime
import os
import re

import pytest

import issues
import keytable
import tracker
import ui
import workspan

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _ts(hours=0):
    return (datetime.datetime.now() - datetime.timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%S")


def _issue(conn, title, *, age=10, parent=None, came_from=None):
    iid = tracker.create(conn, title, size="S", parent_id=parent)
    conn.execute("UPDATE issue SET created=?, updated=?, from_id=? WHERE id=?", (_ts(age), _ts(age), came_from, iid))
    conn.commit()
    return iid


def _launch(conn, iid, age):
    tracker.add_session(conn, iid, "t", bg_id=f"s{iid:07d}-{age}")
    conn.execute("UPDATE issue_session SET created=? WHERE issue_id=?", (_ts(age), iid))
    conn.commit()


def _close(conn, iid, age):
    stamp = _ts(age)
    conn.execute("UPDATE issue SET state='done', done_at=?, updated=? WHERE id=?", (stamp, stamp, iid))
    conn.commit()
    return stamp


def _detail(iid):
    code, html = issues.render_issue_detail("TOK", iid)
    assert code == 200
    return html


def _head(html):
    """상세 머리 카드(`.id-head`)만 — 본문 열 앞까지."""
    return html[html.index('class="card id-head"'):html.index('class="id-grid"')]


def _card(html):
    """계보 카드(`#lineage`)만 — 다음 카드 앞까지."""
    start = html.index('<div class="card" id="lineage">')
    return html[start:html.index("부모 이슈 지정", start)]


@pytest.fixture
def pending(conn):
    """닫힌 처음 이슈 a, 그 세션이 띄운 열린 b, 안 띄운 열린 c(남겨 둔 것)."""
    a = _issue(conn, "처음 이슈 A", age=30)
    b = _issue(conn, "띄운 이슈 B", age=20, came_from=a)
    c = _issue(conn, "남겨 둔 이슈 C", age=19, came_from=a)
    _launch(conn, a, 29)
    _launch(conn, b, 15)
    _close(conn, a, 10)
    return a, b, c


def test_closed_first_says_closed_but_work_pending(conn, pending):
    a, b, c = pending
    html = _detail(a)
    head = _head(html)
    assert f'<span class="pill idle">{workspan.PILL_CLOSED_PENDING}</span>' in head       # 판단 26 — 초록 「완료」 대신
    assert 'class="pill ok">완료' not in head
    work = workspan.work_of(conn, a)
    assert f'<p class="id-wk"><span>{workspan.head_line(work)}</span></p>' in head          # 둘째 줄은 같은 함수의 글(판단 27), 링크 없음
    assert "<a" not in re.search(r'<p class="id-wk">.*?</p>', head).group(0)
    card = _card(html)
    assert "계보" in card and 'title="이 일의 이슈 3개">3건</span>' in card                 # 판단 32
    # 맨 위 세 줄(판단 14) — 이 이슈가 처음 이슈라 줄 글만, 일 끝은 「아직 · 막는 것 n건」 + 닫힘 문장
    assert "<dt>처음 이슈</dt><dd>이 이슈</dd>" in card
    assert "<dt>일 끝</dt>" in card and '<b class="wk-end">아직</b> · 막는 것 1건' in card
    assert "에 닫혔지만 일은 아직이다" in card
    # 막는 것 묶음에 처음 이슈 자신과 띄운 b, 남겨 둔 것 묶음에 c(판단 17·19)
    block = card[card.index('<section class="wk-sec"><div class="wk-h">막는 것'):]
    block = block[:block.index("남겨 둔 것")]
    assert '<span class="cnt">1</span>' in block and f"#{b}" in block and block.count("cs-line") == 1
    assert f"#{a} 에서</p>" in block                           # 줄 아래 관계 작은 줄
    left = card[card.index('<div class="wk-h">남겨 둔 것'):]
    left = left[:left.index("전체")]
    assert f'href="/issues/{c}#launch"' in left.replace(ui.base(), "") and f"#{c}" in left and f"#{b}" not in left
    assert "띄우기 전에는 이 일의 끝을 막지 않는다" in left
    # 전체 나무 — 처음 이슈 줄은 「시작」 + 「닫힘 · 일 아직」, 초록 완료는 없다(판단 44)
    tree = card[card.index('<div class="wk-h">전체'):]
    first_row = tree[:tree.index(f"#{b}")]
    assert "시작" in first_row and workspan.PILL_CLOSED_PENDING in first_row and 'pill ok' not in first_row
    assert tree.count(">생김<") == 2


def test_member_side_shows_work_pill_and_first_link(conn, pending):
    a, b, c = pending
    html = _detail(b)
    head = _head(html)
    assert '<p class="id-wk"><span class="pill idle">일 아직</span>' in head
    assert f"처음 이슈 #{a} ·" in head and "막는 것 1건" in head
    card = _card(html)
    first = re.search(r"<dt>처음 이슈</dt><dd>(.*?)</dd>", card).group(1)
    assert f'<a class="first" href="/issues/{a}">' in first.replace(ui.base(), "") and "처음 이슈 A" in first
    tree = card[card.index('<div class="wk-h">전체'):]
    assert f'class="row d1 cur" aria-current="true"' in tree and f'href="/issues/{b}"' not in tree.replace(ui.base(), "")  # 지금 줄은 링크 없음(판단 38)
    assert workspan.PILL_CLOSED_PENDING in tree                                              # 어느 구성원 쪽에서 보든(판단 44)


def test_ended_work_shows_end_span_and_pill(conn):
    a = _issue(conn, "처음", age=50)
    b = _issue(conn, "띄움", age=40, came_from=a)
    _launch(conn, a, 49)
    _launch(conn, b, 39)
    _close(conn, a, 30)
    _close(conn, b, 20)
    html = _detail(b)
    head = _head(html)
    work = workspan.work_of(conn, b)
    assert f'<span class="pill ok">일 끝남</span>' in head
    assert workspan.span_words(work["start"], work["end"]) in head
    card = _card(html)
    assert f'<b class="wk-end">{workspan.span_lines(work)["end"][0]}</b>' in card and "시작부터" in card
    assert f"마지막으로 닫힌 것 #{b}" in card and "에 닫혔다" in card                        # 처음 이슈가 다른 분에 닫혔다(판단 14)
    assert "막는 것" not in card.replace("막는 것 n", "")                                      # 끝난 일에는 막는 것 묶음이 없다


def test_reopen_line(conn):
    a = _issue(conn, "처음", age=60)
    b = _issue(conn, "다시 띄움", age=40, came_from=a)
    _launch(conn, a, 59)
    _close(conn, a, 30)
    _launch(conn, b, 10)                       # 일이 한 번 끝난 뒤 남겨 둔 것을 띄웠다
    work = workspan.work_of(conn, a)
    assert work["reopen"] and work["reopen"]["by"] == b
    card = _card(_detail(a))
    assert f"에 한 번 끝났다가 #{b} 를" in card and "에 띄워 다시 열렸다" in card


def test_single_issue_has_no_work_layer(conn):
    a = _issue(conn, "혼자")
    html = _detail(a)
    assert 'class="id-wk"' not in html and "wk-span" not in html and "wk-sec" not in html     # 판단 21 — 새 층 없음
    assert "건</span>" not in _card(html).split("부모 이슈 지정")[0]
    assert workspan.PILL_CLOSED_PENDING not in html


def test_work_error_shows_fail_box_and_keeps_chain_lines(conn, monkeypatch):
    a = _issue(conn, "뿌리")
    b = _issue(conn, "후속", parent=a)
    _close(conn, a, 5)

    def boom(_conn, _iid):
        raise ValueError("읽다가 터졌다")
    monkeypatch.setattr(workspan, "work_of", boom)
    html = _detail(b)
    card = _card(html)
    assert issues.WORK_FAIL_TITLE in card and issues.WORK_FAIL_WHY in card
    assert '<details class="wk-why"><summary>자세히</summary><p>ValueError: 읽다가 터졌다</p></details>' in card
    assert "다시 받기" in card
    assert 'class="chain-state"' in card and "wk-span" not in card                           # 아래 사슬 줄은 그대로(판단 31)
    assert f"#{b}" in card and "id-wk" not in _head(html)                                    # 머리 둘째 줄은 지금 그대로(일 층 없이)


def test_tree_folds_from_nine_members(conn):
    a = _issue(conn, "처음", age=100)
    ids = [a] + [_issue(conn, f"조각 {n}", age=90 - n, came_from=a) for n in range(8)]      # 처음 + 8 = 9건
    for i in ids:
        _launch(conn, i, 50)
    _close(conn, ids[1], 5)
    card = _card(_detail(a))
    assert '<details class="fold-inline wk-tree"><summary>전체 9건 보기 · 닫힌 1건 포함</summary>' in card
    two = _issue(conn, "또", age=1, came_from=a)
    _launch(conn, two, 1)
    assert "전체 10건 보기 · 닫힌 1건 포함" in _card(_detail(a))


def test_blockers_order_first_then_parent_then_from(conn):
    a = _issue(conn, "처음", age=50)
    f1 = _issue(conn, "이어 생김", age=45, came_from=a)
    p1 = _issue(conn, "부모 칸 후속", age=40, parent=a)
    _launch(conn, a, 49)
    _launch(conn, f1, 44)
    _launch(conn, p1, 39)
    import chain_state
    state = chain_state.build(conn, a, work=True)
    order = [o["id"] for o in issues._work_blockers(state, state["work"])]
    assert order == [a, p1, f1]                                  # 처음 이슈 → 부모 칸 → 이어 생긴 것(판단 17)


def test_keytable_has_l_row_and_keys_js_lands():
    rows = [r for r in keytable.ROWS if r.keys == ("l",) and not r.by]   # Git 작업대 Pull(#20292)은 화면 줄(`by`)이라 따로
    assert len(rows) == 1 and rows[0].where == "이슈 상세" and rows[0].when == "#lineage"
    assert f"계보 카드" in rows[0].d
    keys_js = open(os.path.join(ROOT, "web", "keys.js"), encoding="utf-8").read()
    # 「내가 할 일」 가로 보기의 옆 칸 옮기기(#20152 판 1, `mineSide`)가 먼저 받고, 아니면 계보 카드로 간다
    assert "case 'l':if(mineSide(1)||(window.lineageLand&&window.lineageLand()))e.preventDefault();" in keys_js
    assert "window.lineageLand=land" in str(ui.LINEAGE_JS)


def test_span_words_forms():
    """기간 꼴(판단 15) — 60분 미만 분, 48시간 미만 시간(10시간 미만은 분까지), 그 위 일·시간."""
    def at(minutes):
        base = datetime.datetime(2026, 1, 1, 0, 0, 0)
        return base.isoformat(), (base + datetime.timedelta(minutes=minutes)).isoformat()
    assert workspan.span_words(*at(42)) == "42분"
    assert workspan.span_words(*at(5 * 60 + 20)) == "5시간 20분"
    assert workspan.span_words(*at(12 * 60 + 20)) == "12시간"
    assert workspan.span_words(*at(5 * 24 * 60 + 19 * 60)) == "5일 19시간"
    assert workspan.span_words(*at(3 * 24 * 60)) == "3일"


def test_head_work_none_for_single_or_error():
    assert workspan.head_work(None, 1) is None
    assert workspan.head_work({"error": "x"}, 1) is None


# ── 수정 1회차 — 나무 줄 전체 링크(판단 30) · 닫힌 처음 이슈 세 자리(판단 44) ────────────────────────────


def _state_v(html):
    """설정 카드 「상태」 값 칸(`data-rk-part="state-v"`) 안쪽."""
    start = html.index('data-rk-part="state-v">')
    return html[start:html.index("</span>", html.index("</span>", start) + 1) + 7]


def test_tree_rows_are_whole_row_links(conn, pending):
    a, b, c = pending
    card = _card(_detail(b))
    tree = card[card.index('<div class="wk-h">전체'):]
    link_rows = re.findall(r'<a class="row[^"]*" href="[^"]*">(.*?)</a>', tree, re.S)
    assert len(link_rows) == 2                                             # 지금 줄(b)을 뺀 a·c — 줄 전체가 링크 하나
    assert all("<a " not in r for r in link_rows)                          # 줄 안 글에는 링크가 없다(판단 30)
    assert any(workspan.PILL_CLOSED_PENDING in r for r in link_rows)        # 알약을 눌러도 같은 줄 링크
    assert f'href="/issues/{a}"' in tree.replace(ui.base(), "") and f'href="/issues/{b}"' not in tree.replace(ui.base(), "")
    assert 'class="row d1 cur" aria-current="true"' in tree


def test_pending_first_issue_settings_state_is_grey(conn, pending):
    a, b, c = pending
    v = _state_v(_detail(a))
    assert f'<span class="pill idle">{workspan.PILL_CLOSED_PENDING}</span>' in v and "완료" not in v
    assert "완료" in _state_v(_detail(b)) or "열림" in _state_v(_detail(b))      # 다른 이슈는 저장된 상태 그대로


def test_lone_closed_issue_settings_state_unchanged(conn):
    a = _issue(conn, "혼자", age=20)
    _close(conn, a, 5)
    v = _state_v(_detail(a))
    assert '<span class="pill ok">완료</span>' in v and workspan.PILL_CLOSED_PENDING not in v


def test_pending_first_issue_diag_band_says_issue_closed(conn, pending):
    a, b, c = pending
    html = _head(_detail(a))
    assert "이슈 닫힘 — " in html and "끝났다 — " not in html
    assert 'data-kind="pend"' in html and ">schedule<" in html.split('data-kind="pend"')[1][:600]   # 체크 아이콘 대신 기다림 시계


def test_lone_closed_issue_diag_band_unchanged(conn):
    a = _issue(conn, "혼자", age=20)
    _close(conn, a, 5)
    html = _head(_detail(a))
    assert "끝났다 — " in html and "이슈 닫힘 — " not in html and 'data-kind="pend"' not in html


def test_closed_member_that_is_not_first_keeps_diag_band(conn, pending):
    a, b, c = pending
    _close(conn, b, 1)                         # 막는 것 하나가 닫혔지만 c 는 남겨 둔 것이라 처음 이슈 a 의 일이 끝났다
    html = _head(_detail(b))
    assert "끝났다 — " in html and "이슈 닫힘 — " not in html


def _panel(iid, monkeypatch):
    """동작 판(`flow_view.render_panel`)의 「이 이슈의 단계」 — 정보 면의 단계 카드는 걷었다(#20283, 마킹 #20282)."""
    import flow_view as fv
    import sessionlist
    from helpers import fake_sessions
    fake_sessions(monkeypatch)
    monkeypatch.setattr(sessionlist, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))
    _code, html = fv.render_panel("TOK", iid, now=datetime.datetime.now())
    return html[html.index(fv.LADDER):]


def test_pending_first_issue_panel_ladder_line(conn, pending, monkeypatch):
    a, b, c = pending
    stage = _panel(a, monkeypatch)
    assert "내보낼 코드 없이 끝났다" not in stage and "끝남 —" not in stage
    assert "닫힘 — 이슈는 닫혔고 일은 아직이다" in stage


def test_lone_closed_issue_panel_ladder_unchanged(conn, monkeypatch):
    a = _issue(conn, "혼자", age=20)
    _close(conn, a, 5)
    stage = _panel(a, monkeypatch)
    assert "끝남 — 내보낼 코드 없이 끝났다" in stage and "일은 아직이다" not in stage
