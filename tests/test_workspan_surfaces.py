"""#20134 판 C Task 13 — 행 시트·검색 창(결과 줄·미리보기)·번호 이동·이름 색인이 닫힌 처음 이슈를 끝난 일로 말하지 않는다(판단 36·49).

규칙 전문은 시안 `specs/2026-12-10-work-span-mockups/decisions.md` 판단 27·36·44·49 다. 경우 둘 — 닫혔는데 일이 안 끝난 처음 이슈(「닫힘 · 일 아직」)와
일이 끝난 처음 이슈(지금 낱말 「완료」 그대로). 구성원·이슈 하나뿐인 일은 지금 그대로다. 시각은 지금에서 거꾸로 잰 값만 쓴다."""
import datetime
import re

import pytest

import chain_cli
import chain_state
import flow
import flow_view as fv
import jump
import namesrc
import search
import searchpreview
import textindex
import tracker
import workspan
from helpers import sync_index

PENDING = workspan.PILL_CLOSED_PENDING


def _ts(hours=0):
    return (datetime.datetime.now() - datetime.timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%S")


def _issue(conn, title, *, age=300, came_from=None):
    iid = tracker.create(conn, title, size="S")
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


@pytest.fixture
def cold(monkeypatch):
    import sessionlist as sl
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))


@pytest.fixture
def works(conn):
    """pend — 처음 이슈 닫힘 + 막는 것 열림(일 아직). ended — 둘 다 닫힘(일 끝남). lone — 혼자 닫힌 이슈."""
    c = {}
    c["pend"] = _issue(conn, "바늘구멍 일아직 처음", age=200)
    c["pend_b"] = _issue(conn, "바늘구멍 일아직 이어", age=190, came_from=c["pend"])
    _launch(conn, c["pend"], 199)
    _launch(conn, c["pend_b"], 180)
    c["pend_close"] = _close(conn, c["pend"], 150)
    c["ended"] = _issue(conn, "바늘구멍 일끝남 처음", age=120)
    c["ended_b"] = _issue(conn, "바늘구멍 일끝남 이어", age=110, came_from=c["ended"])
    _launch(conn, c["ended"], 119)
    _launch(conn, c["ended_b"], 100)
    _close(conn, c["ended"], 90)
    c["ended_end"] = _close(conn, c["ended_b"], 20)
    c["lone"] = _issue(conn, "바늘구멍 혼자", age=60)
    _close(conn, c["lone"], 30)
    return c


def _hits(q="바늘구멍"):
    return textindex.search(q, kinds=(textindex.KIND_ISSUE,), limit=50).hits


def _clock(stamp):
    return stamp[5:16].replace("T", " ")


# ── 행 시트(판단 36) ──────────────────────────────────────────────────

def _row(conn, iid):
    rows, _n, _s = flow.build(conn, now=datetime.datetime.now())
    got = [r for r in rows if r["iid"] == iid]
    assert len(got) == 1
    return got[0]


def _info(sheet):
    return sheet[sheet.index('<div class="rp-info" hidden>'):]


def _vt_dd(html, key):
    """값 표(이슈 #20284 S4) 한 줄의 값 html — 없으면 None."""
    m = re.search(rf'<div data-vt="{key}"><dt>[^<]+</dt><dd>(.*?)</dd></div>', html, re.S)
    return m.group(1) if m else None


def _two_lines(info, work, iid):
    """판단 36 의 세 줄 가운데 일 시작·일 끝(이슈 #20284 S4 — 처음 이슈 줄은 값 표 「처음 이슈」가 대신한다). 글은 계보 카드와 같은
    함수(`issues._work_span(skip_first=True)`)이고, 값 표 뒤에 선다. 옛 일 알약 줄(`wf-swk`)은 없다."""
    import issues
    dl = issues._work_span(work, iid, skip_first=True)
    assert dl in info and "<dt>처음 이슈</dt>" not in dl and "<dt>일 시작</dt>" in dl and "<dt>일 끝</dt>" in dl
    assert _clock(work["start"]) in dl and 'class="wf-swk"' not in info
    assert info.index('class="wf-vt"') < info.index('class="wk-span"')                               # 값 표 아래에 두 줄
    assert info.count("<dt>처음 이슈</dt>") <= 1                                                       # 같은 값이 두 번 서지 않는다


def _link(n):
    import ui
    return f'<a href="{ui.addr(f"/issues/{n}")}">#{n}</a>'


def test_sheet_top_line_for_a_closed_first_issue_is_the_value_table(conn, cold, works):
    """닫혔는데 일이 안 끝난 처음 이슈 — 시트 덧줄 맨 앞 값 표의 단계 「닫힘」과 「막는 것」 줄(일 아직 — 막는 것 번호 링크), 그 아래 일 두 줄."""
    c = works
    row = _row(conn, c["pend"])
    _lp, sheet = fv._sheet(row, token="T", now=datetime.datetime.now())
    info = _info(sheet)
    assert info.startswith('<div class="rp-info" hidden><dl class="wf-vt">')
    assert f"<b>{fv.BLOCK_WORD}</b>" in _vt_dd(info, "stage") and PENDING in _vt_dd(info, "stage")
    block = _vt_dd(info, "block")
    assert block.startswith(f"<b>{fv.WAIT_WORD}</b> — ") and _link(c["pend_b"]) in block
    assert _vt_dd(info, "first") is None                                                               # 처음 이슈 자신 — 「처음 이슈」 줄 없음
    _two_lines(info, row["work"], c["pend"])
    # 닫힌 때와 막는 것은 값 표에 한 번 — 일 끝 칸은 「아직」만, 처음 이슈 닫힌 때 작은 줄은 없다(이슈 #20284 S4, decisions.md 겹침 정리)
    assert '<dt>일 끝</dt><dd><b class="wk-end">아직</b></dd>' in info
    assert "막는 것 " not in info.replace('<dt>막는 것</dt>', "") and "에 닫혔지만 일은 아직이다" not in info
    assert _vt_dd(info, "closed") == row["closed_text"] and info.count(row["closed_text"]) == 1
    assert _clock(c["pend_close"]) not in info                                                         # 닫힌 시각 글은 「닫힌 때」 하나
    assert info.count(f"#{c['pend_b']}") == 1                                                          # 막는 것 번호도 한 번
    # 구성원 행 시트는 표가 처음 이슈 닫힌 때·막는 것 수를 싣지 않으므로 일 끝 칸이 그대로 말한다
    member = _info(fv._sheet(_row(conn, c["pend_b"]), token="T", now=datetime.datetime.now())[1])
    assert "에 닫혔지만 일은 아직이다" in member and f"막는 것 {len(row['work']['blocking'])}건" in member
    # 계보 카드(skip_first 거짓)는 지금 그대로 셋 다 싣는다
    import issues
    card = issues._work_span(row["work"], c["pend"])
    assert "<dt>처음 이슈</dt>" in card and "에 닫혔지만 일은 아직이다" in card and f"막는 것 {len(row['work']['blocking'])}건" in card


def test_sheet_top_line_for_members_and_ended_work_and_lone_issue(conn, cold, works):
    c, now = works, datetime.datetime.now()
    row = _row(conn, c["pend_b"])
    info = _info(fv._sheet(row, token="T", now=now)[1])
    assert _vt_dd(info, "first") == f"{_link(c['pend'])} 바늘구멍 일아직 처음"
    _two_lines(info, row["work"], c["pend_b"])
    row = _row(conn, c["ended"])
    info = _info(fv._sheet(row, token="T", now=now)[1])
    assert ">" + _clock(c["ended_end"]) + "<" in info                                                 # 일 끝 칸(굵게)
    _two_lines(info, row["work"], c["ended"])
    assert f"마지막으로 닫힌 것 #{c['ended_b']}" in info
    assert "처음 이슈는" not in info and _vt_dd(info, "closed")                                       # 처음 이슈 닫힌 때는 「닫힌 때」 줄에만
    lone = fv._sheet(_row(conn, c["lone"]), token="T", now=now)[1]
    assert "wk-span" not in lone and "wf-swk" not in lone                                            # 이슈 하나뿐인 일 — 일 줄 없음


def test_right_panel_carries_the_same_top_line(conn, cold, works):
    """데스크톱 `.` 로 여는 오른쪽 판도 제목 아래 같은 값 표와 일 두 줄을 단다 — 글은 같은 함수(`value_table`·`issues._work_span`)다."""
    c = works
    code, html = fv.render_panel("TOK", c["pend"])
    assert code == 200 and "data-fail" not in html
    assert '</h2><dl class="wf-vt">' in html and _link(c["pend_b"]) in _vt_dd(html, "block")
    _two_lines(html, workspan.work_of(conn, c["pend"]), c["pend"])
    lone = fv.render_panel("TOK", c["lone"])[1]
    assert 'class="wf-swk"' not in lone and "wk-span" not in lone


def test_right_panel_shows_the_work_block_for_ended_first_and_member_too(conn, cold, works):
    """판의 일 블록은 세 경우 모두 선다(판단 36 · 설계 8절) — `flow.one(exc=True)` 가 이슈 둘 이상인 일이면 늘 `work` 를 싣는다(머지 전 리뷰 Important 1)."""
    c = works
    html = fv.render_panel("TOK", c["ended"])[1]
    assert _clock(c["ended_end"]) in html and f"마지막으로 닫힌 것 #{c['ended_b']}" in html
    _two_lines(html, workspan.work_of(conn, c["ended"]), c["ended"])
    html = fv.render_panel("TOK", c["pend_b"])[1]
    assert _vt_dd(html, "first") == f"{_link(c['pend'])} 바늘구멍 일아직 처음"
    _two_lines(html, workspan.work_of(conn, c["pend_b"]), c["pend_b"])


def test_the_panel_and_the_sheet_name_the_closed_issue_that_waits(conn, cold, works):
    """닫혔는데 일이 안 끝난 처음 이슈가 이 이슈를 기다리면 값 표가 「기다리는 이슈」로 말한다 — 판(DB 에서)과 목록의 시트(행에서)가 같은 답이다.
    거르기에 처음 이슈가 빠져도 남고, 끝난 일과 막는 것이 아닌 이슈(안 띄운 것)에는 없다."""
    c = works
    left = _issue(conn, "안 띄운 이어", age=180, came_from=c["pend"])
    assert workspan.waiting_on(conn, [c["pend_b"]]) == [c["pend"]]
    assert _vt_dd(fv.render_panel("TOK", c["pend_b"])[1], "holds") == _link(c["pend"])
    rows, _n, _s = flow.build(conn, now=datetime.datetime.now())
    for q in ("", "일아직 이어"):
        h = fv.render_list(rows, token="T", now=datetime.datetime.now(), q=q)
        row = h[h.index(f'data-key="issue-{c["pend_b"]}"'):]
        assert _vt_dd(row[:row.index("</dl>")], "holds") == _link(c["pend"])
        assert _vt_dd(h, "holds") and h.count('data-vt="holds"') == 1
    for iid in (c["pend"], c["ended"], c["ended_b"], c["lone"], left):
        assert _vt_dd(fv.render_panel("TOK", iid)[1], "holds") is None, iid


# ── 검색 창(판단 49) ───────────────────────────────────────────────────

def test_search_words_say_pending_for_a_closed_first_issue_only(conn, works):
    c = works
    sync_index(["tracker"])
    words = search.issue_words(_hits())
    assert words[f"i:{c['pend']}"] == PENDING
    assert words[f"i:{c['ended']}"] == "완료"                                         # 일 끝난 처음 이슈는 지금 낱말 그대로
    assert words[f"i:{c['ended_b']}"] == "완료" and words[f"i:{c['lone']}"] == "완료"
    assert words[f"i:{c['pend_b']}"] != PENDING                                       # 열린 구성원 — 지금 낱말 그대로
    rows = {r["href"]: r["detail"] for r in search.search_all("바늘구멍", code=False)["이슈"]}
    assert rows[f"/issues/{c['pend']}"].startswith(PENDING)
    assert rows[f"/issues/{c['ended']}"].startswith("완료")


def test_search_words_fall_back_to_the_index_when_the_db_is_unreadable(conn, works, monkeypatch):
    c = works
    sync_index(["tracker"])
    hits = _hits()
    monkeypatch.setattr(tracker, "DB_PATH", tracker.DB_PATH + ".없음")
    assert search.issue_words(hits)[f"i:{c['pend']}"] == "완료"                       # 못 읽으면 색인의 상태 그대로(예외 없이)


def test_preview_meta_line_for_pending_and_ended(conn, works):
    c = works
    out = searchpreview._issue(c["pend"])
    assert f"이슈 닫힘 {_clock(c['pend_close'])} · 일 아직 — 막는 것 #{c['pend_b']} · 이 일 2건" in out
    assert "완료" not in out.split("</p>")[0]
    out = searchpreview._issue(c["ended"])
    assert "완료" in out and f"일 끝남 {_clock(c['ended_end'])}" in out
    assert "일 끝남" not in searchpreview._issue(c["lone"]) and "일 아직" not in searchpreview._issue(c["pend_b"])


# ── 번호로 가기·이름 색인 ──────────────────────────────────────────────

def test_jump_and_name_index_say_pending_when_built(conn, works):
    c = works
    assert jump._issue(conn, c["pend"])[1] == f"이슈 · {PENDING}"
    assert jump._issue(conn, c["ended"])[1] == "이슈 · 완료" and jump._issue(conn, c["lone"])[1] == "이슈 · 완료"
    locs = {it.key: it.loc for it in namesrc.issue_items(conn)}
    assert locs[f"i:{c['pend']}"] == f"#{c['pend']} · {PENDING}"
    assert locs[f"i:{c['ended']}"] == f"#{c['ended']} · 완료" and locs[f"i:{c['lone']}"] == f"#{c['lone']} · 완료"
    assert locs[f"i:{c['pend_b']}"] != f"#{c['pend_b']} · {PENDING}"


# ── bin/chain(판단 28나) ──────────────────────────────────────────────

def test_chain_text_says_the_work_is_still_open(conn, cold, works):
    c = works
    d = chain_state.build(conn, c["pend"], work=True)
    assert d["done"] is True and d["work"]["end"] is None
    lines = chain_cli.format_chain(d).splitlines()
    assert lines[0] == f"사슬 #{c['pend']}  (1단) · 모두 닫힘 — 일은 아직(막는 것 #{c['pend_b']})"
    start = _clock(d["work"]["start"])
    assert lines[1] == f"일: #{c['pend']} · {start} 시작 · 끝 아직 · 막는 것 #{c['pend_b']} · 남겨 둠 0건 · 이 일 2건"


def test_chain_text_for_an_ended_work_and_without_a_work():
    base = {"root": {"id": 7, "title": "끝", "state": "done"}, "open": [], "done": True, "live_unknown": False,
            "members": [{"id": 7, "title": "끝", "state": "done", "depth": 0, "role": "root", "cur": True, "outside": False}]}
    ended = dict(base, work={"first": {"id": 7}, "start": "2026-12-09T08:00:00", "end": "2026-12-10T10:19:00",
                             "blocking": [], "left": [8], "size": 3})
    lines = chain_cli.format_chain(ended).splitlines()
    assert lines[0] == "사슬 #7  (1단) · 모두 닫힘"                                   # 일이 끝났으면 머리는 지금 그대로
    assert lines[1] == "일: #7 · 12-09 08:00 시작 · 끝 12-10 10:19 · 남겨 둠 1건 · 이 일 3건"
    plain = chain_cli.format_chain(base).splitlines()                                  # work 키가 없으면 일 줄이 없다
    assert plain[0] == "사슬 #7  (1단) · 모두 닫힘" and len(plain) == 2 and not plain[1].startswith("일:")
    assert chain_cli.format_chain(dict(base, work={"error": "x"})).splitlines()[0] == "사슬 #7  (1단) · 모두 닫힘"
    assert len(chain_cli.format_chain(dict(base, work=dict(ended["work"], size=1))).splitlines()) == 2      # 이슈 하나뿐인 일은 줄을 안 단다


def test_chain_header_names_more_blockers_and_open_chain_keeps_its_header():
    work = {"first": {"id": 7}, "start": "2026-12-09T08:00:00", "end": None, "blocking": [11, 12, 13], "left": [], "size": 4}
    d = {"root": {"id": 7, "title": "끝", "state": "done"}, "open": [], "done": True, "live_unknown": False,
         "members": [{"id": 7, "title": "끝", "state": "done", "depth": 0, "role": "root", "cur": True, "outside": False}], "work": work}
    lines = chain_cli.format_chain(d).splitlines()
    assert lines[0] == "사슬 #7  (1단) · 모두 닫힘 — 일은 아직(막는 것 #11 외 2건)"
    assert lines[1].endswith("끝 아직 · 막는 것 #11 #12 #13 · 남겨 둠 0건 · 이 일 4건")
    open_d = dict(d, done=False)
    assert chain_cli.format_chain(open_d).splitlines()[0] == "사슬 #7  (1단)"          # 사슬이 안 닫혔으면 머리 끝은 그대로


def test_name_index_reads_work_through_its_plain_read_only_connection(conn, works):
    """이름 색인이 쓰는 읽기 전용 연결은 행이 튜플이다(`namesrc._tracker_ro`) — 일 색인이 그 연결로도 읽혀야 이슈 갈래가 통째로 안 죽는다."""
    c = works
    ro = namesrc._tracker_ro()
    try:
        assert ro.row_factory is None
        locs = {it.key: it.loc for it in namesrc.issue_items(ro)}
        assert ro.row_factory is None                                                  # 바꾼 행 꼴은 돌려놓는다
    finally:
        ro.close()
    assert locs[f"i:{c['pend']}"] == f"#{c['pend']} · {PENDING}" and locs[f"i:{c['ended']}"] == f"#{c['ended']} · 완료"
