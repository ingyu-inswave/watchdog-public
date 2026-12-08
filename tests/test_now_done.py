"""「지금」 오늘 끝남 조각(이슈 #2349 Task 7, 설계 #2280 판단 7·문항 18~21·빈칸 13) — 순수 그림 `now_view.render_done`."""
import datetime as dt
import re

import now_view


def _g(iid, at, kinds, last=None):
    return {"issue_id": iid, "at": at, "kinds": kinds, "last": last or kinds[-1]}


COUNTS = {"close": 37, "merge": 21, "report": 25}


def _rows(h):
    return re.findall(r'<div class="rp-row rp-2[^"]*"[^>]*>', h)


def test_render_done_rows_and_words():
    groups = [_g(10, "2026-12-04T22:06:10", ["close", "merge"], "merge"), _g(11, "2026-12-04T21:00:00", ["report"])]
    h = now_view.render_done(groups, COUNTS, {10: "열 번", 11: "열한 번"}, {11: 7})
    assert h.startswith('<div class="nw-done" data-src="/now/done">')
    assert "<h2>오늘 끝남</h2>" in h and len(_rows(h)) == 2
    first = h[h.index('data-key="done-10"'):h.index('data-key="done-11"')]
    # 갈래 낱말·사건 시각은 행에서 빠지고 시트 「오늘 …」 줄로 간다(판단 6·R24)
    vis = first.split('<div class="rp-acts"')[0]
    assert "닫힘 · 머지" not in vis and "22:06" not in vis and 'data-iid="10"' in first
    assert '<p class="cd-evs">오늘 닫힘 22:06 · 머지 22:06</p>' in first
    assert "리포트 열기" not in first and "이슈 열기" in first and 'href="/issues/10#info"' in first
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


# ── 끝남 뒤 단계(이슈 #2415 Task 5) ──

NOW = dt.datetime(2026, 12, 5, 21, 18)
_IC = '<span class="msr" aria-hidden="true">{}</span>'


def _item(iid, k, word, *, det="", repo="edge", label="EdgeSquare", rid=2200, done=1, n=3, end="push", fix=""):
    return {"repo": repo, "label": label, "rid": rid, "iid": iid, "k": k, "word": word, "det": det, "done": done,
            "n": n, "end": end, "steps": [("ok", "머지 게이트", f"큐 {rid} 머지", "2026-12-05T18:30:00")],
            "fix": fix, "fix_at": "", "at": ""}


def _st(k, word, det="", items=None, none=False):
    items = items if items is not None else []
    worst = None if not items or k == "ok" else min(items, key=lambda x: x["done"])
    return {"k": k, "word": word, "det": det, "items": items, "worst": worst, "none": none}


def _ok(iid):
    return _st("ok", "쓸 수 있음", "관제소 21:08 배포",
               [_item(iid, "ok", "쓸 수 있음", repo="watchdog", label="관제소", done=3, end="배포 확인")])


def _wait(iid):
    det = "EdgeSquare 월 07:00 push 예정(시험 06:20) · 주말 쉼"
    return _st("wait", "배치 게이트 대기", det, [_item(iid, "wait", "배치 게이트 대기", det=det)])


def test_done_row_shape_r12():
    h = now_view.render_done([_g(2401, "2026-12-05T18:19:00", ["close"])], COUNTS, {2401: "배치 게이트 이슈"}, {},
                             stages={2401: _wait(2401)}, now=NOW)
    vis = h[h.index('data-key="done-2401"'):].split('<div class="rp-acts"')[0]
    assert f'<span class="nw-ic st-mute">{_IC.format("schedule")}</span>' in vis
    assert '<span class="num rp-dim">#2401</span> 배치 게이트 이슈' in vis
    assert ('<span class="nw-k st-mute">배치 게이트 대기</span> · EdgeSquare 월 07:00 push 예정(시험 06:20) · 주말 쉼'
            in vis)
    assert '<span class="cd-band" aria-hidden="true"><i class="d"></i><i class=""></i><i></i></span>' in vis
    assert 'data-cs="wait"' in vis and "<a " not in vis


def test_done_fold_counts_only_usable_rows():
    groups = [_g(i, f"2026-12-05T1{9 - i}:00:00", ["close"]) for i in range(1, 9)]
    stages = {i: _ok(i) for i in range(1, 7)}
    stages.update({7: _wait(7), 8: _wait(8)})
    h = now_view.render_done(groups, COUNTS, {i: f"t{i}" for i in range(1, 9)}, {}, stages=stages, now=NOW)
    rows = _rows(h)
    assert len(rows) == 8
    hidden = [r for r in rows if " hidden" in r]
    assert len(hidden) == 1 and 'data-key="done-6"' in hidden[0]
    assert all(" hidden" not in r for r in rows if 'data-cs="wait"' in r)


def test_render_done_without_stages_is_unknown():
    """단계를 모르면(조각이 단계를 못 쟀다) 행은 「단계 모름」 갈래 — 쓸 수 있다고 말하지 않는다(판단 16)."""
    h = now_view.render_done([_g(1, "2026-12-05T10:00:00", ["close"])], COUNTS, {1: "x"}, {}, now=NOW)
    vis = h.split('<div class="rp-acts"')[0]
    assert "단계 모름" in vis and 'data-cs="none"' in vis and "쓸 수 있음" not in vis
    assert f'<span class="nw-ic st-mute">{_IC.format("remove")}</span>' in vis


def test_head_counts_r10():
    fm = _item(1, "fail", "머지 실패", fix="merge", done=0)
    fg = dict(_item(2, "fail", "배치 게이트 실패", fix="gate"), fix_at="2026-12-07T08:20:00")    # 자동 수리가 잡힌 실패
    stages = {1: _st("fail", "머지 실패", "", [fm]), 2: _st("fail", "배치 게이트 실패", "", [fg]),
              3: _st("me", "머지 요청 전", "", none=True), 4: _st("run", "도는 중", "", none=True),
              5: _ok(5), 6: _st("none", "#2403 으로 넘김", "", none=True)}
    groups = [_g(i, f"2026-12-05T1{i}:00:00", ["close"]) for i in range(1, 7)]
    h = now_view.render_done(groups, COUNTS, {i: f"t{i}" for i in range(1, 7)}, {}, stages=stages, now=NOW)
    assert '<h2>오늘 끝남 <span class="nw-cnt">아직 못 씀 4 · 손댈 것 2</span></h2>' in h
    h = now_view.render_done(groups[4:], COUNTS, {5: "t5", 6: "t6"}, {}, stages=stages, now=NOW)
    assert "<h2>오늘 끝남</h2>" in h and "아직 못 씀" not in h


def test_earlier_layer_caps_six():
    earlier = [(100 + i, _wait(100 + i)) for i in range(8)]
    titles = {100 + i: f"옛 {i}" for i in range(8)}
    h = now_view.render_done([], {"close": 0, "merge": 0, "report": 0}, titles, {}, earlier=earlier, now=NOW)
    assert h.index("오늘 끝난 일이 아직 없다. 어제까지는 최근 처리에 있다") < h.index(
        '<div class="cd-layer">전에 끝남 · 아직 못 씀 8</div>')
    lay = h[h.index('class="cd-layer"'):]
    assert len(_rows(lay)) == 6 and 'data-key="early-100"' in lay and 'data-key="early-106"' not in lay
    assert '옛 0' in lay
    assert (f'<a class="nw-link" href="/merge">{_IC.format("format_list_bulleted")} 나머지 2건 — 머지 큐 줄에서</a>'
            in lay)
    # 전에 끝남 행은 오늘 끝남 다섯 상한·손댈 것 빼기(JS)에 안 든다 — 숨김 없음, data-iid·data-cs 없음
    for r in _rows(lay):
        assert " hidden" not in r and "data-iid" not in r and "data-cs" not in r
    assert h.index("나머지 2건") < h.index("오늘 처리 전부")         # 오늘 처리 전부 링크는 맨 끝 그대로
    h2 = now_view.render_done([], COUNTS, titles, {}, earlier=earlier[:3], now=NOW)
    assert "전에 끝남 · 아직 못 씀 3" in h2 and "나머지" not in h2
    assert "cd-layer" not in now_view.render_done([], COUNTS, {}, {}, now=NOW)


def test_sheet_has_next_steps_then_report_and_issue():
    it = _item(10, "fail", "배포 실패", det="관제소 복사 전에 멈춤 · 상주 콘솔은 앞 코드", repo="watchdog", label="관제소",
               rid=2191, fix="deploy", end="배포 확인")
    st = _st("fail", "배포 실패", it["det"], [it])
    meta = {"state": "done", "end_kind": "완료", "done_at": "2026-12-05T18:19:00"}
    h = now_view.render_done([_g(10, "2026-12-05T18:19:00", ["close"])], COUNTS, {10: "열 번"}, {10: 7},
                             stages={10: st}, metas={10: meta}, now=NOW)
    acts = h[h.index('<div class="rp-acts" hidden>'):h.index('<div class="rp-info"')]
    order = ["배포 기록 — 마지막 줄", "머지 큐 관제소 줄 — 손 배포 명령과 다시 배포", "리포트 열기", "이슈 열기"]
    idx = [acts.index(x) for x in order]
    assert idx == sorted(idx) and "<form" not in acts and "<button" not in acts
    info = h[h.index('<div class="rp-info" hidden>'):]
    assert info.index('<p class="cd-sub">코드: 배포 실패 · 이슈: 18:19 닫힘(완료)</p>') < info.index('class="cd-pipe"')


def test_done_fragment_wires_stages(tmp_path, monkeypatch):
    import codestage_facts
    import tracker
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    now = dt.datetime.combine(dt.date.today(), dt.time(22, 30))
    monkeypatch.setattr(tracker, "_now", lambda: now.strftime("%Y-%m-%dT21:00:00"))
    c = tracker.connect()
    b = tracker.create(c, "오늘 닫음", size="S")
    old = tracker.create(c, "어제 머지", size="S")
    c.execute("INSERT INTO session_event(at,kind,issue_id,bg_id,detail) VALUES(?,?,?,?,?)",
              (now.strftime("%Y-%m-%dT22:06:00"), "close", b, "", ""))
    c.commit()
    c.close()
    seen = {}

    def fake_for(conn, iids, now_, *, flows=None):
        seen["iids"], seen["flows"] = list(iids), flows
        return {b: _wait(b)}

    def fake_earlier(conn, today_ids, now_):
        seen["today"] = set(today_ids)
        return [(old, _wait(old))]

    monkeypatch.setattr(codestage_facts, "for_issues", fake_for)
    monkeypatch.setattr(codestage_facts, "earlier", fake_earlier)
    h = now_view.render_done_fragment("T", now=now)
    assert seen["iids"] == [b] and seen["today"] == {b} and b in (seen["flows"] or {})
    row = h[h.index(f'data-key="done-{b}"'):h.index('class="cd-layer"')]
    assert "배치 게이트 대기" in row and 'data-cs="wait"' in row
    assert '<p class="cd-evs">오늘 닫힘 22:06</p>' in row and "이슈: 진행 중" in row
    lay = h[h.index('class="cd-layer"'):]
    assert f'data-key="early-{old}"' in lay and "어제 머지" in lay and "못 읽었다" not in h

    def boom(*a, **k):
        raise RuntimeError("git 터짐")

    monkeypatch.setattr(codestage_facts, "for_issues", boom)
    monkeypatch.setattr(codestage_facts, "earlier", boom)
    h = now_view.render_done_fragment("T", now=now)
    assert h.startswith('<div class="nw-done" data-src="/now/done">') and "못 읽었다" not in h
    row = h[h.index(f'data-key="done-{b}"'):]
    assert "단계 모름" in row.split('<div class="rp-acts"')[0] and "cd-layer" not in h


def test_live_flows_reads_session_cache_only(monkeypatch):
    """리뷰 반영 1 — `_assembled` 에 `now` 를 주면 캐시를 건너뛰는 시험 갈래라 조각마다 세션 목록을 통째로 다시 모은다(실측 ~10초).
    지금 쪽은 캐시만 읽는다(`now=None`·`wait=False`), 잴 이슈가 없으면 부르지도 않는다, 캐시가 비면 산 세션 없음."""
    import sessionlist as sl
    calls = []

    def fake(more, now, *, wait=True):
        calls.append((more, now, wait))
        return ([{"iid": 7, "live": True}, {"iid": 8, "live": False}, {"iid": None, "live": True}], [], 0), ""
    monkeypatch.setattr(sl, "_assembled", fake)
    assert now_view._live_flows([]) == {}
    assert calls == []
    got = now_view._live_flows([7, 8])
    assert calls == [(False, None, False)]
    assert got[7]["live"] is True and got[8]["live"] is False
    monkeypatch.setattr(sl, "_assembled", lambda more, now, *, wait=True: (([], [], 0), sl.PENDING))
    assert now_view._live_flows([7]) == {7: {"bucket": "", "layer": "", "live": False}}
