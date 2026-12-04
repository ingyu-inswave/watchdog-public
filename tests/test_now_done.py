"""「지금」 오늘 끝남 조각(이슈 #2349 Task 7, 설계 #2280 판단 7·문항 18~21·빈칸 13) — 순수 그림 `now_view.render_done`."""
import re

import now_view


def _g(iid, at, kinds, last=None):
    return {"issue_id": iid, "at": at, "kinds": kinds, "last": last or kinds[-1]}


COUNTS = {"close": 37, "merge": 21, "report": 25}


def _rows(h):
    return re.findall(r'<div class="rp-row rp-1[^"]*"[^>]*>', h)


def test_render_done_rows_and_words():
    groups = [_g(10, "2026-12-04T22:06:10", ["close", "merge"], "merge"), _g(11, "2026-12-04T21:00:00", ["report"])]
    h = now_view.render_done(groups, COUNTS, {10: "열 번", 11: "열한 번"}, {11: 7})
    assert h.startswith('<div class="nw-done" data-src="/now/done">')
    assert "<h2>오늘 끝남</h2>" in h and len(_rows(h)) == 2
    first = h[h.index('data-key="done-10"'):h.index('data-key="done-11"')]
    assert "닫힘 · 머지" in first and "22:06" in first and 'data-iid="10"' in first
    assert "리포트 열기" not in first and "이슈 열기" in first and 'href="/issues/10"' in first
    second = h[h.index('data-key="done-11"'):]
    assert "리포트 열기" in second and 'href="/issues/11/report/7"' in second and "description" in second
    # 행 안 보이는 단추 0 — 링크는 숨은 판 줄(.rp-acts) 안에만
    for row in re.split(r'(?=<div class="rp-row)', h)[1:]:
        assert "<a " not in row.split('<div class="rp-acts"')[0]


def test_render_done_hides_after_five():
    groups = [_g(i, f"2026-12-04T1{i % 10}:00:00", ["close"]) for i in range(1, 9)]
    h = now_view.render_done(groups, COUNTS, {i: f"t{i}" for i in range(1, 9)}, {})
    rows = _rows(h)
    assert len(rows) == 8 and sum(" hidden" in r for r in rows) == 3
    assert all(" hidden" not in r for r in rows[:5])


def test_render_done_empty():
    h = now_view.render_done([], {"close": 0, "merge": 0, "report": 0}, {}, {})
    assert "오늘 끝난 일이 아직 없다. 어제까지는 최근 처리에 있다" in h and 'href="/issues?view=made&amp;order=done"' in h
    assert "rp-row" not in h


def test_render_done_all_link_counts():
    h = now_view.render_done([_g(1, "2026-12-04T10:00:00", ["close"])], COUNTS, {1: "x"}, {})
    assert "오늘 처리 전부 — 닫힘 37 · 머지 21 · 리포트 25" in h and 'class="nw-link" href="/issues?view=made&amp;order=done"' in h
    assert "format_list_bulleted" in h


def test_deleted_issue_no_link():
    h = now_view.render_done([_g(99, "2026-12-04T10:00:00", ["close"])], COUNTS, {}, {99: 3})
    assert "#99(삭제됨)" in h and 'href="/issues/99' not in h


def test_done_fragment_reads_today_only(tmp_path, monkeypatch):
    """조각이 오늘 00:00 뒤 사건만 읽어 이슈마다 한 줄 — 리포트 있는 이슈만 「리포트 열기」, 수는 접기 전 사건 수."""
    import datetime as dt

    import tracker
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    # 날짜를 박지 않고 실제 시계로도 찍지 않는다 — 리포트 사건이 실행 시각(`_now`)에 찍히면 22:06 뒤나 다음 날부터
    # 그 사건이 「오늘 마지막」이 되어 늘 빨갛다(이슈 #2379, 12-04 22:19 공개 레포 발행 실패). 오늘 21:00 으로 고정한다.
    now = dt.datetime.combine(dt.date.today(), dt.time(22, 30))
    yesterday = now - dt.timedelta(days=1)
    monkeypatch.setattr(tracker, "_now", lambda: now.strftime("%Y-%m-%dT21:00:00"))
    c = tracker.connect()
    a = tracker.create(c, "어제 닫음", size="S")
    b = tracker.create(c, "오늘 닫음", size="S")
    tracker.add_report(c, b, "리포트", 10)
    for at, iid in ((yesterday.strftime("%Y-%m-%dT23:00:00"), a), (now.strftime("%Y-%m-%dT22:06:00"), b)):
        c.execute("INSERT INTO session_event(at,kind,issue_id,bg_id,detail) VALUES(?,?,?,?,?)", (at, "close", iid, "", ""))
    c.commit()
    c.close()
    h = now_view.render_done_fragment("T", now=now)
    assert f'data-key="done-{b}"' in h and f'data-key="done-{a}"' not in h and "22:06" in h
    assert f"/issues/{b}/report/" in h and "닫힘 1 · 머지 0" in h and "못 읽었다" not in h


def test_render_done_escapes_title():
    h = now_view.render_done([_g(5, "2026-12-04T10:00:00", ["close"])], COUNTS, {5: "<b>x</b>"}, {})
    assert "<b>x</b>" not in h and "&lt;b&gt;x&lt;/b&gt;" in h
