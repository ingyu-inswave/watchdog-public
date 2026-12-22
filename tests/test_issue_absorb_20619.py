"""이슈 상세가 상태별 목록에서 넘겨받은 셋(이슈 #20619 작업 7) — 「안 함」 제안의 닫기, 보관 해제, 제안된 선행의 확정. 모두 조건이 맞을 때만 선다."""
import datetime as dt
import re

import pytest

import coord
import issues
import tracker


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _mk(conn, title="이슈", **kw):
    tracker.set_src("web", "t")
    try:
        return tracker.create(conn, title, size=kw.pop("size", "S"), **kw)
    finally:
        tracker.clear_src()


def _drop(conn, why="이미 #3 에서 고쳤다 — 남은 일이 없다", **kw):
    iid = _mk(conn, **kw)
    tracker.set_owner_hint(conn, iid, "drop")
    tracker.add_log(conn, iid, f"[분류 제안] 크기 S · 담당 제안 drop — {why}")
    return iid


def _detail(iid):
    code, html = issues.render_issue_detail("tok", iid)
    assert code == 200
    return re.sub(r"<(style|script)\b.*?</\1>", "", html, flags=re.S)


def _form(html, mark):
    """`mark` 가 든 폼 하나의 (주소, 칸)."""
    for m in re.finditer(r'<form\b[^>]*action="([^"]+)"[^>]*>(.*?)</form>', html, re.S):
        if mark in m.group(2):
            return m.group(1), {k: [v] for k, v in re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)"', m.group(2))}
    return None, None


def _logs(conn, iid):
    return [r["text"] for r in conn.execute("SELECT text FROM issue_log WHERE issue_id=? ORDER BY id", (iid,))]


# ── 안 하고 닫기 ───────────────────────────────────────────────────────

def test_drop_card_says_why_and_closes_with_the_reason_and_the_decisions(conn):
    iid = _drop(conn)
    d1 = tracker.add_decision(conn, iid, title="물음 하나", body="b")
    d2 = tracker.add_decision(conn, iid, title="답한 물음", body="b")
    tracker.set_decision_state(conn, d2, "answered")
    html = _detail(iid)
    assert "<strong>안 함</strong> — 이미 #3 에서 고쳤다 — 남은 일이 없다</p>" in html and "판정 목록" not in html
    card = html[html.index('class="rq-close pr-close"'):]
    assert "do_not_disturb_alt" in card[:600] and "안 하고 닫기" in card[:600] and "id-close" not in card[:600]
    url, f = _form(html, f'id="pr-why-{iid}"')
    assert url == f"/issues/{iid}/state" and f["end"] == ["절단"] and f["withdraw"] == ["1"]
    code, _b, loc = issues.handle_state(iid, {**f, "why": ["할 일이  없다"]})
    assert (code, loc) == (200, f"/issues/{iid}")                                   # 그 이슈에 머문다
    row = tracker.get(conn, iid)
    assert (row["state"], row["end_kind"]) == ("done", "절단")
    states = {r["id"]: r["state"] for r in conn.execute("SELECT id, state FROM issue_decision")}
    assert states == {d1: "dropped", d2: "answered"}
    assert _logs(conn, iid)[-2:] == ["[절단] 할 일이 없다", "[결정 폐기] 「안 하고 닫기」 — 미응답 1건"]
    assert "pr-close" not in _detail(iid)
    assert issues.handle_state(iid, f)[0] == 409                                    # 낡은 탭의 폼은 아무것도 안 바꾼다


def test_drop_close_without_decisions_leaves_one_line_and_plain_close_keeps_decisions(conn):
    iid = _drop(conn, why="")
    assert "이유는 기록의 [분류 제안] 줄에 있다" in _detail(iid)
    issues.handle_state(iid, _form(_detail(iid), f'id="pr-why-{iid}"')[1])
    assert _logs(conn, iid)[-1] == "[절단] 화면에서 닫음"
    other = _mk(conn)
    tracker.add_decision(conn, other, title="물음", body="b")
    issues.handle_state(other, {"state": ["done"], "end": ["절단"], "was": ["open"]})      # 이 카드의 폼만 결정을 거둔다
    assert conn.execute("SELECT state FROM issue_decision WHERE issue_id=?", (other,)).fetchone()[0] == "open"


def test_drop_close_stands_only_when_it_may_close(conn, monkeypatch):
    for hint in ("claude", "me"):
        iid = _mk(conn)
        tracker.set_owner_hint(conn, iid, hint)
        assert "pr-close" not in _detail(iid)
    run = _drop(conn)
    tracker.update(conn, run, state="doing")
    assert "pr-close" not in _detail(run)
    kid = _drop(conn)
    monkeypatch.setattr(coord, "parent_coord", lambda c, i, row=None: 1 if i == kid else None)
    assert "Claude 제안" in _detail(kid) and "pr-close" not in _detail(kid)
    code, body, _l = issues.handle_state(kid, {"state": ["done"], "end": ["절단"], "was": ["open"], "withdraw": ["1"]})
    assert code == 409 and "이슈 조정자" in body and tracker.get(conn, kid)["state"] == "open"


# ── 보관 해제 ──────────────────────────────────────────────────────────

def test_archived_row_only_while_archived_and_stays_on_the_issue(conn):
    iid = _mk(conn)
    assert "/unarchive" not in _detail(iid)
    until = (dt.date.today() + dt.timedelta(days=9)).isoformat()
    assert tracker.archive(conn, iid, until)
    html = _detail(iid)
    sect = html[html.index('id="iset"'):]
    assert f'<span class="v">{until[5:]} 까지</span>' in sect and "inventory_2" in sect
    url, f = _form(sect, "보관 해제")
    assert url == f"/issues/{iid}/unarchive"
    assert issues.handle_unarchive(iid, f)[2] == f"/issues/{iid}"
    assert not tracker.get(conn, iid)["archived_until"] and "/unarchive" not in _detail(iid)


def test_archived_row_leaves_recheck_days_to_their_own_card(conn):
    iid = _mk(conn)
    tracker.recheck_set(conn, iid, (dt.date.today() + dt.timedelta(days=9)).isoformat(), dt.date.today().isoformat(), "답 오면")
    assert "/unarchive" not in _detail(iid) and "rc-line" in _detail(iid)


# ── 선행 제안 확정 ─────────────────────────────────────────────────────

def test_proposed_blocker_is_marked_and_confirmed(conn):
    a, b, c = _mk(conn, "먼저 하나"), _mk(conn, "먼저 둘"), _mk(conn, "뒤")
    assert tracker.add_dep(conn, c, a) is None and tracker.add_dep(conn, c, b) is None
    assert ">확정</button>" not in _detail(c)
    conn.execute("UPDATE issue_dep SET proposed=1 WHERE dep_id=?", (b,))
    conn.commit()
    assert tracker.open_blockers_map(conn, [c]) == {c: [a]}
    html = _detail(c)
    assert html.count(">확정</button>") == 1 and ">제안 · " in html and html.count(">해제</button>") == 2
    url, f = _form(html, ">확정</button>")
    assert url == f"/issues/{c}/dep" and f["dep_id"] == [str(b)]
    assert issues.handle_dep(c, f)[0] == 200
    assert tracker.open_blockers_map(conn, [c]) == {c: [a, b]} and ">확정</button>" not in _detail(c)
    code, body, _l = issues.handle_dep(c, f)                                       # 두 번째는 고칠 제안이 없다
    assert code == 400 and "이미 확정된 제안" in body
