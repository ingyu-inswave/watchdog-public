"""「닫힘 · 일 아직」 칩(이슈 #20270) — 닫혔는데 이어 생긴 이슈가 열려 일이 안 끝난 처음 이슈를 만든 순 「끝남」에서 빼고
제 칩으로 센다. 저장된 상태는 `done` 그대로다. 칩 수, 칩을 눌러 서는 행, 행 글자가 같은 판정(`workspan.pill_word`)이어야 한다."""
import re

import pytest

import made_view as mv
import tracker
import workspan
from helpers import new_issue

PEND = workspan.PILL_CLOSED_PENDING
TODAY = "2026-12-04"


def _mk(conn, title, *, up=None, done=None, launched=True):
    i = new_issue(conn, title)
    conn.execute("UPDATE issue SET created='2026-12-01T09:00:00', from_id=? WHERE id=?", (up, i))
    if launched:
        tracker.add_session(conn, i, "t", bg_id=f"s{i:07d}")
        conn.execute("UPDATE issue_session SET created='2026-12-01T09:30:00' WHERE issue_id=?", (i,))
    if done:
        conn.execute("UPDATE issue SET state='done', done_at=? WHERE id=?", (done, i))
    conn.commit()
    return i


@pytest.fixture
def ids():
    """first — 닫힌 처음 이슈(이어 생긴 nxt 가 열림). whole·whole2 — 둘 다 닫힘. lone — 혼자 닫힘."""
    c = tracker.connect()
    out = {"first": _mk(c, "감 처음", done="2026-12-03T17:17:00")}
    out["nxt"] = _mk(c, "감 이어", up=out["first"])
    out["whole"] = _mk(c, "귤 처음", done="2026-12-03T10:00:00")
    out["whole2"] = _mk(c, "귤 이어", up=out["whole"], done="2026-12-03T11:00:00")
    out["lone"] = _mk(c, "배 혼자", done="2026-12-03T12:00:00")
    c.close()
    return out


def _made(**qs):
    return mv.render_page({k: [v] for k, v in {"view": "made", **qs}.items()}, today=TODAY)


def _made_ids(h):
    return {int(x) for x in re.findall(r'class="mv-row"[^>]*data-id="(\d+)"', h)}


def _chip_n(h):
    return dict(re.findall(r'([^<>]+) <span class="mv-n">([\d,]+)</span>', h))


@pytest.mark.parametrize("order", ["", "done"])
def test_made_chips_split_and_add_up(ids, order):
    if order:
        c = tracker.connect()
        for k in ("first", "whole", "whole2", "lone"):
            c.execute("INSERT INTO session_event(at, kind, issue_id) VALUES ('2026-12-03T18:00:00','close',?)", (ids[k],))
        c.commit()
        c.close()
    done, pend = _made(state="done", order=order), _made(state="pend", order=order)
    assert _made_ids(done) == {ids["whole"], ids["whole2"], ids["lone"]} and _made_ids(pend) == {ids["first"]}
    n = _chip_n(done)
    assert (n["끝남"], n[PEND]) == ("3", "1")
    assert sum(int(n[k]) for k in ("진행", "예약", "대기", "보류", PEND, "끝남", "보관")) == int(n["전체"])
    assert f" selected>{PEND} 1</option>" in pend                      # 폰의 상태 고르기 칸


def test_made_row_says_closed_not_ended(ids):
    h = _made(state="pend")
    assert re.search(r'<span class="mv-dt">닫힘 12-03 17:17</span>', h)
    assert f'<b class="mv-mut">{PEND}</b> · 12-03 17:17' in h
    assert '<span class="mv-dt">12-03 12:00</span>' in _made(state="done")


def test_chip_moves_to_done_when_the_work_ends(ids):
    c = tracker.connect()
    c.execute("UPDATE issue SET state='done', done_at='2026-12-04T08:00:00' WHERE id=?", (ids["nxt"],))
    c.commit()
    c.close()
    assert _chip_n(_made())[PEND] == "0" and ids["first"] in _made_ids(_made(state="done"))


def test_pending_is_not_cut_by_the_page_size(ids, monkeypatch):
    """「닫힘 · 일 아직」은 조회에서 먼저 거른 뒤 쪽을 자른다 — 첫 쪽이 다른 닫힌 이슈로 차서 0건이 되면 안 된다."""
    monkeypatch.setattr(mv, "PAGE", 1)
    assert _made_ids(_made(state="pend")) == {ids["first"]}


def test_without_the_work_layer_closed_issues_stay_done(ids, monkeypatch):
    def boom(_conn):
        raise RuntimeError("x")
    monkeypatch.setattr(workspan, "index", boom)
    n = _chip_n(_made())
    assert (n["끝남"], n[PEND]) == ("4", "0")
    assert ids["first"] in _made_ids(_made(state="done"))
