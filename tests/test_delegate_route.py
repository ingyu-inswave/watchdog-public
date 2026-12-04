"""맡길 거리 라우트와 POST 손잡이(이슈 #1228, Task 6) — 맡기기·묶어 맡기기·다시 띄우기, 낡은 탭 거절,
반쯤 만든 묶음의 정직한 문구(Review Focus 2·3·5)."""
import re
import sqlite3

import pytest

import console
import delegate_view as dv
import issues
import preflight
import sessionlist
import tracker
from helpers import LiveConsole

TOKEN = "delegate-route-token"


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def lc(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.setattr(sessionlist, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))
    monkeypatch.setattr(preflight, "check_body", lambda text: ([], ""))
    with LiveConsole() as c:
        yield c


def _mk(c, title, **kw):
    kw.setdefault("size", "S")
    return tracker.create(c, title, **kw)


def _fake_launch(seen, loc=True):
    def launch(iid, form, preflight_origin=None):
        seen.append((iid, {k: v[0] for k, v in form.items()}, preflight_origin))
        return (200, "", f"/issues/{iid}?back=/delegate") if loc else (200, '<div class="alert"><b>발사 실패</b>rc=1</div>', "")
    return launch


def test_parse_post_path():
    assert dv.parse_post_path("/delegate/give/12") == ("give", 12)
    assert dv.parse_post_path("/delegate/bundle") == ("bundle", None)
    assert dv.parse_post_path("/delegate/bundle/7/launch") == ("relaunch", 7)
    assert dv.parse_post_path("/delegate/give/x") == ("", None) and dv.parse_post_path("/delegate/nope") == ("", None)


def test_backs_has_delegate():
    assert issues.safe_back("/delegate") == "/delegate"


def test_get_routes(lc):
    code, body = lc.get("/delegate")
    assert code == 200 and "<title>관제소 · 맡길 거리</title>" in body
    code, body = lc.get("/delegate/list")
    assert code == 200 and body.lstrip().startswith('<div class="dlg dlg-l')


def test_give_success_redirects_back(lc, conn, monkeypatch):
    seen = []; monkeypatch.setattr(issues, "handle_session_launch", _fake_launch(seen))
    iid = _mk(conn, "맡길 일")
    code, loc, _ = lc.post(f"/delegate/give/{iid}", {}, TOKEN)
    assert code == 302 and loc == f"/delegate?gave={iid}"
    assert seen[0][1]["pf_force"] == "1" and seen[0][1]["notify"] == "1" and seen[0][1]["back"] == "/delegate"


def test_give_reachability_failure_does_not_launch(lc, conn, monkeypatch):
    seen = []; monkeypatch.setattr(issues, "handle_session_launch", _fake_launch(seen))
    monkeypatch.setattr(preflight, "check_body", lambda text: ([], "ssh host-x 닿지 않음"))
    code, _loc, body = lc.post(f"/delegate/give/{_mk(conn, '본문 있음')}", {}, TOKEN)
    assert code == 200 and "맡기지 않았다" in body and seen == []


def test_give_failure_page_passes_through(lc, conn, monkeypatch):
    monkeypatch.setattr(issues, "handle_session_launch", _fake_launch([], loc=False))
    code, loc, body = lc.post(f"/delegate/give/{_mk(conn, 'x')}", {}, TOKEN)
    assert code == 200 and loc == "" and "발사 실패" in body


def test_wrong_token_is_403(lc, conn):
    assert lc.post(f"/delegate/give/{_mk(conn, 'x')}", {}, "wrong")[0] == 403


def _chunk(conn, head="머리", n=3):
    return [_mk(conn, f"{head} — {i}") for i in range(n)]


def test_bundle_success_links_and_redirects(lc, conn, monkeypatch):
    seen = []; monkeypatch.setattr(issues, "handle_session_launch", _fake_launch(seen))
    ids = _chunk(conn)
    code, loc, _ = lc.post("/delegate/bundle", {"head": "머리", "ids": [str(i) for i in ids]}, TOKEN)
    bid = seen[0][0]
    assert code == 302 and loc == f"/delegate?bundled={bid}"
    assert seen[0][2][0] == f"/delegate/bundle/{bid}/launch" and seen[0][1]["pf_force"] == "1"
    row = tracker.get(conn, bid)
    assert row["kind"] == "normal" and row["owner"] == "claude" and "묶음" in row["tags"].split(",")
    assert {r[0] for r in conn.execute("SELECT issue_id FROM issue_dep WHERE dep_id=?", (bid,))} == set(ids)


def test_bundle_rejects_one_pick(lc, conn, monkeypatch):
    seen = []; monkeypatch.setattr(issues, "handle_session_launch", _fake_launch(seen))
    ids = _chunk(conn)
    before = conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0]
    code, _l, body = lc.post("/delegate/bundle", {"head": "머리", "ids": [str(ids[0])]}, TOKEN)
    assert code == 409 and "목록이 바뀌었다" in body and seen == []
    assert conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == before


def test_bundle_rejects_id_outside_chunk(lc, conn, monkeypatch):    # Review Focus 3
    seen = []; monkeypatch.setattr(issues, "handle_session_launch", _fake_launch(seen))
    ids = _chunk(conn); stray = _mk(conn, "다른 일", size="M")
    code, _l, _b = lc.post("/delegate/bundle", {"head": "머리", "ids": [str(i) for i in ids] + [str(stray)]}, TOKEN)
    assert code == 409 and seen == []


def test_bundle_head_round_trips_special_chars(lc, conn, monkeypatch):   # Review Focus 5
    seen = []; monkeypatch.setattr(issues, "handle_session_launch", _fake_launch(seen))
    head = 'A&B "#1"'
    ids = _chunk(conn, head)
    code, body = lc.get(dv.bundle_href(head))
    assert code == 200 and body.count('name="ids"') == 6
    assert lc.post("/delegate/bundle", {"head": head, "ids": [str(i) for i in ids]}, TOKEN)[0] == 302


def test_bundle_launch_failure_keeps_idea_and_offers_relaunch(lc, conn, monkeypatch):   # Review Focus 2
    seen = []; monkeypatch.setattr(issues, "handle_session_launch", _fake_launch(seen, loc=False))
    ids = _chunk(conn)
    code, _l, body = lc.post("/delegate/bundle", {"head": "머리", "ids": [str(i) for i in ids]}, TOKEN)
    bid = seen[0][0]
    assert code == 200 and "묶음 세션을 못 띄웠다" in body and "발사 실패" in body
    assert f'action="/delegate/bundle/{bid}/launch"' in body and f"/inbox/{bid}" in body
    assert tracker.get(conn, bid)["kind"] == "idea"
    assert conn.execute("SELECT COUNT(*) FROM issue_dep WHERE dep_id=?", (bid,)).fetchone()[0] == 0
    monkeypatch.setattr(issues, "handle_session_launch", _fake_launch(seen))
    code, loc, _ = lc.post(f"/delegate/bundle/{bid}/launch", {}, TOKEN)
    assert code == 302 and loc == f"/delegate?bundled={bid}"
    assert conn.execute("SELECT COUNT(*) FROM issue_dep WHERE dep_id=?", (bid,)).fetchone()[0] == 3


def test_bundle_attach_failure_is_honest(lc, conn, monkeypatch):
    monkeypatch.setattr(issues, "handle_session_launch", _fake_launch([]))
    def boom(*a, **k): raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "add_deps", boom)
    ids = _chunk(conn)
    code, _l, body = lc.post("/delegate/bundle", {"head": "머리", "ids": [str(i) for i in ids]}, TOKEN)
    assert code == 200 and "세션은 떴는데 묶음을 걸지 못했다" in body and "다시 맡기지 마라" in body


# ── 리뷰 반영 1: 낡은 탭의 맡기기 ─────────────────────────────────────────────

def test_give_from_stale_tab_after_bundle_is_refused(lc, conn, monkeypatch):     # 리뷰 시나리오 1(두 탭)
    seen = []; monkeypatch.setattr(issues, "handle_session_launch", _fake_launch(seen))
    ids = _chunk(conn)
    assert lc.post("/delegate/bundle", {"head": "머리", "ids": [str(i) for i in ids]}, TOKEN)[0] == 302
    n = len(seen)
    code, loc, body = lc.post(f"/delegate/give/{ids[0]}", {}, TOKEN)            # 옛 탭이 묶인 이슈를 맡긴다
    assert code == 409 and loc == "" and "목록이 바뀌었다" in body and len(seen) == n


@pytest.mark.parametrize("how", ["doing", "wait", "bundle_tag", "blocker"])
def test_give_refuses_issue_no_longer_in_population(lc, conn, monkeypatch, how):
    seen = []; monkeypatch.setattr(issues, "handle_session_launch", _fake_launch(seen))
    iid = _mk(conn, "맡길 일")
    if how == "doing":
        tracker.update(conn, iid, state="doing")
    elif how == "wait":
        tracker.update(conn, iid, tags="관제소,wait:merge")
    elif how == "bundle_tag":
        tracker.update(conn, iid, tags="묶음")
    else:
        tracker.add_dep(conn, iid, _mk(conn, "선행"))
    code, _l, body = lc.post(f"/delegate/give/{iid}", {}, TOKEN)
    assert code == 409 and "목록이 바뀌었다" in body and seen == []


def test_give_refuses_busy_issue_when_session_state_known(lc, conn, monkeypatch):
    from test_flow import _sess
    seen = []; monkeypatch.setattr(issues, "handle_session_launch", _fake_launch(seen))
    iid = _mk(conn, "끊긴 회차")
    monkeypatch.setattr(sessionlist, "_assembled",
                        lambda more, now, wait=True: (([_sess(iid, "wait", "relaunch", bg="abcd1234ffff0000")], [], 0), ""))
    assert lc.post(f"/delegate/give/{iid}", {}, TOKEN)[0] == 409 and seen == []


def test_give_when_session_state_unknown_still_launches(lc, conn, monkeypatch):   # 양 상태 — 모름이면 빼지 않는다
    seen = []; monkeypatch.setattr(issues, "handle_session_launch", _fake_launch(seen))
    monkeypatch.setattr(sessionlist, "_assembled", lambda more, now, wait=True: (([], [], 0), sessionlist.PENDING))
    iid = _mk(conn, "맡길 일")
    assert lc.post(f"/delegate/give/{iid}", {}, TOKEN)[:2] == (302, f"/delegate?gave={iid}") and len(seen) == 1


# ── 리뷰 반영 2: 떴을 수도 있는 발사 실패 ─────────────────────────────────────

import ui  # noqa: E402

MAYBE = [("발사를 확정하지 못했다", "TimeoutExpired", "세션이 떠 있을 수도 있다 — 시스템 탭 세션 목록에서 확인해라"),
         ("세션 id 를 못 읽었다", "(출력 없음)", "세션이 떠 있을 수도 있다 — 시스템 탭에서 확인하고")]


def _fail_launch(seen, title, detail, why, *, mark_doing=False, guard=False):
    def launch(iid, form, preflight_origin=None):
        seen.append(iid)
        if mark_doing:
            c = tracker.connect(); tracker.update(c, iid, state="doing"); c.close()
        if guard:
            body = f'<div class="card"><div class="card-head"><span class="card-title">{ui.esc(title)}</span></div></div>'
        else:
            body = ui.alert(title, detail, why)
        return 200, ui.page("이슈", body, active="/issues"), ""
    return launch


@pytest.mark.parametrize("title,detail,why", MAYBE)
def test_bundle_maybe_started_drops_relaunch(lc, conn, monkeypatch, title, detail, why):   # 리뷰 시나리오 2
    seen = []; monkeypatch.setattr(issues, "handle_session_launch", _fail_launch(seen, title, detail, why))
    ids = _chunk(conn)
    code, _l, body = lc.post("/delegate/bundle", {"head": "머리", "ids": [str(i) for i in ids]}, TOKEN)
    bid = seen[0]
    assert code == 200 and title in body and "떠 있을 수도 있다" in body and "다시 맡기지 마라" in body
    assert f'action="/delegate/bundle/{bid}/launch"' not in body and "아무것도 바뀌지 않아" not in body
    assert conn.execute("SELECT COUNT(*) FROM issue_dep WHERE dep_id=?", (bid,)).fetchone()[0] == 0
    assert 'href="/sessions?view=rounds">세션 목록</a>' in body        # 맨 /sessions 는 개인 모드에서 「대화」 보기 — 이슈 없는 세션이 안 보인다


def test_bundle_started_but_unrecorded_attaches(lc, conn, monkeypatch):
    seen = []
    monkeypatch.setattr(issues, "handle_session_launch",
                        _fail_launch(seen, "세션은 떴는데 기록하지 못했다", "database is locked",
                                     "세션 목록(/sessions)에서 확인해라 — 재발사는 중복 세션을 만든다", mark_doing=True))
    ids = _chunk(conn)
    code, _l, body = lc.post("/delegate/bundle", {"head": "머리", "ids": [str(i) for i in ids]}, TOKEN)
    bid = seen[0]
    assert code == 200 and "세션은 떴는데 기록하지 못했다" in body and f'action="/delegate/bundle/{bid}/launch"' not in body
    assert tracker.get(conn, bid)["kind"] == "normal"
    assert conn.execute("SELECT COUNT(*) FROM issue_dep WHERE dep_id=?", (bid,)).fetchone()[0] == 3


def test_bundle_guard_screen_keeps_relaunch_and_names_reason(lc, conn, monkeypatch):     # 확실히 안 뜬 갈래
    seen = []
    monkeypatch.setattr(issues, "handle_session_launch", _fail_launch(seen, "이 이슈에 산 세션이 있다", "", "", guard=True))
    ids = _chunk(conn)
    code, _l, body = lc.post("/delegate/bundle", {"head": "머리", "ids": [str(i) for i in ids]}, TOKEN)
    bid = seen[0]
    assert code == 200 and "묶음 세션을 못 띄웠다" in body and "이 이슈에 산 세션이 있다" in body
    assert f'action="/delegate/bundle/{bid}/launch"' in body and "발사가 거절됐다" not in body


def test_alert_title_is_not_double_escaped():
    import delegate_view as dvv
    assert dvv._alert_title(ui.alert('a "b" & c', "x")) == 'a "b" & c'


def test_relaunch_of_doing_chunk_attaches_without_launch(lc, conn, monkeypatch):
    seen = []; monkeypatch.setattr(issues, "handle_session_launch", _fake_launch(seen, loc=False))
    ids = _chunk(conn)
    lc.post("/delegate/bundle", {"head": "머리", "ids": [str(i) for i in ids]}, TOKEN)
    bid = seen[0][0]
    tracker.update(conn, bid, state="doing")                    # 그 사이 떴다고 확인된 조각
    n = len(seen)
    code, loc, _ = lc.post(f"/delegate/bundle/{bid}/launch", {}, TOKEN)
    assert code == 302 and loc == f"/delegate?bundled={bid}" and len(seen) == n
    assert conn.execute("SELECT COUNT(*) FROM issue_dep WHERE dep_id=?", (bid,)).fetchone()[0] == 3


# ── 리뷰 반영 3: 다시 띄우기도 모집단을 다시 잰다 ─────────────────────────────

def test_old_relaunch_refused_after_rebundle(lc, conn, monkeypatch):           # 리뷰 시나리오 3
    seen = []; monkeypatch.setattr(issues, "handle_session_launch", _fake_launch(seen, loc=False))
    ids = _chunk(conn)
    lc.post("/delegate/bundle", {"head": "머리", "ids": [str(i) for i in ids]}, TOKEN)
    old = seen[0][0]
    monkeypatch.setattr(issues, "handle_session_launch", _fake_launch(seen))
    assert lc.post("/delegate/bundle", {"head": "머리", "ids": [str(i) for i in ids]}, TOKEN)[0] == 302
    n = len(seen)
    code, _l, body = lc.post(f"/delegate/bundle/{old}/launch", {}, TOKEN)
    assert code == 409 and "목록이 바뀌었다" in body and f"#{old}" in body and len(seen) == n
    assert conn.execute("SELECT COUNT(*) FROM issue_dep WHERE dep_id=?", (old,)).fetchone()[0] == 0


def test_relaunch_keeps_only_ids_still_free(lc, conn, monkeypatch):
    seen = []; monkeypatch.setattr(issues, "handle_session_launch", _fake_launch(seen, loc=False))
    ids = _chunk(conn)
    lc.post("/delegate/bundle", {"head": "머리", "ids": [str(i) for i in ids]}, TOKEN)
    bid = seen[0][0]
    tracker.update(conn, ids[0], state="doing")                 # 하나는 그 사이 따로 맡겨졌다
    monkeypatch.setattr(issues, "handle_session_launch", _fake_launch(seen))
    assert lc.post(f"/delegate/bundle/{bid}/launch", {}, TOKEN)[0] == 302
    assert {r[0] for r in conn.execute("SELECT issue_id FROM issue_dep WHERE dep_id=?", (bid,))} == set(ids[1:])


def test_failure_page_warns_inbox_path_skips_links(lc, conn, monkeypatch):
    monkeypatch.setattr(issues, "handle_session_launch", _fake_launch([], loc=False))
    ids = _chunk(conn)
    body = lc.post("/delegate/bundle", {"head": "머리", "ids": [str(i) for i in ids]}, TOKEN)[2]
    assert "인박스에서 띄우면 승격만 하고 원래 이슈를 묶음에 걸지 않는다" in body


# ── 리뷰 반영 4: 세션 상태를 모르는 순간 ──────────────────────────────────────

def _pending(monkeypatch):
    monkeypatch.setattr(sessionlist, "_assembled", lambda more, now, wait=True: (([], [], 0), sessionlist.PENDING))


def test_bundle_refused_while_session_state_unknown(lc, conn, monkeypatch):
    seen = []; monkeypatch.setattr(issues, "handle_session_launch", _fake_launch(seen))
    ids = _chunk(conn)
    _pending(monkeypatch)
    before = conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0]
    code, _l, body = lc.post("/delegate/bundle", {"head": "머리", "ids": [str(i) for i in ids]}, TOKEN)
    assert code == 409 and "세션 상태를 모으는 중" in body and seen == []
    assert conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == before


def test_relaunch_refused_while_session_state_unknown(lc, conn, monkeypatch):
    seen = []; monkeypatch.setattr(issues, "handle_session_launch", _fake_launch(seen, loc=False))
    ids = _chunk(conn)
    lc.post("/delegate/bundle", {"head": "머리", "ids": [str(i) for i in ids]}, TOKEN)
    bid = seen[0][0]
    _pending(monkeypatch)
    monkeypatch.setattr(issues, "handle_session_launch", _fake_launch(seen))
    n = len(seen)
    code, _l, body = lc.post(f"/delegate/bundle/{bid}/launch", {}, TOKEN)
    assert code == 409 and "세션 상태를 모으는 중" in body and len(seen) == n


def test_first_boot_bundle_link_keeps_confirm_row(lc, conn, monkeypatch):      # 리뷰 시나리오 4
    _chunk(conn)
    _pending(monkeypatch)
    code, body = lc.get(dv.bundle_href("머리"))
    root = body[body.index('<div class="dlg dlg-l'):]
    root = root[:root.index(">")]
    assert code == 200 and body.count('name="ids"') == 6 and "data-refetch" not in root and "data-frag" not in root
    assert "세션 상태를 모으는 중" in body


def test_list_fragment_carries_bundle_and_more(lc, conn, monkeypatch):
    _chunk(conn)
    code, body = lc.get("/delegate/list?more=1&bundle=" + dv.bundle_href("머리").split("bundle=")[1])
    assert code == 200 and body.count('name="ids"') == 6
    assert 'data-src="/delegate/list?more=1&amp;bundle=%EB%A8%B8%EB%A6%AC"' in body


# ── 리뷰 반영(Minor): 묶기 직렬화·조각 만든 뒤의 예외 ───────────────────────────

def test_second_bundle_post_while_one_runs_is_409(lc, conn, monkeypatch):
    seen = []; monkeypatch.setattr(issues, "handle_session_launch", _fake_launch(seen))
    ids = _chunk(conn)
    assert dv._BUNDLE_LOCK.acquire(blocking=False)               # 첫 POST 가 도는 중인 것처럼
    try:
        code, _l, body = lc.post("/delegate/bundle", {"head": "머리", "ids": [str(i) for i in ids]}, TOKEN)
    finally:
        dv._BUNDLE_LOCK.release()
    assert code == 409 and "다른 묶기" in body and seen == []
    assert lc.post("/delegate/bundle", {"head": "머리", "ids": [str(i) for i in ids]}, TOKEN)[0] == 302


def test_unexpected_error_after_chunk_is_reported_honestly(lc, conn, monkeypatch):
    made = []
    real = dv.dm.create_bundle_idea
    monkeypatch.setattr(dv.dm, "create_bundle_idea", lambda c, h, r: made.append(real(c, h, r)) or made[-1])
    def boom(*a, **k): raise RuntimeError("뜻밖의 고장")
    monkeypatch.setattr(issues, "handle_session_launch", boom)
    ids = _chunk(conn)
    code, _l, body = lc.post("/delegate/bundle", {"head": "머리", "ids": [str(i) for i in ids]}, TOKEN)
    assert code == 200 and f"#{made[0]}" in body and "뜻밖의 고장" in body and "다시 맡기지 마라" in body
    assert not dv._BUNDLE_LOCK.locked()


def _lead_total(html):
    return sum(int(n) for n in re.findall(r'(?:바로|정리|그 밖) <b>(\d+)</b>', html))


def test_give_success_then_list_fragment_drops_row_and_total(lc, conn, monkeypatch):   # 리뷰 시나리오 5
    def launch(iid, form, preflight_origin=None):
        c = tracker.connect(); tracker.update(c, iid, state="doing"); c.close()   # 발사의 _mark_doing
        return 200, "", f"/issues/{iid}"
    monkeypatch.setattr(issues, "handle_session_launch", launch)
    a, b = _mk(conn, "하나"), _mk(conn, "둘")
    before = lc.get("/delegate/list")[1]
    assert lc.post(f"/delegate/give/{a}", {}, TOKEN)[0] == 302
    after = lc.get("/delegate/list")[1]
    assert _lead_total(before) == 2 and _lead_total(after) == 1      # 머리 줄 「바로·정리·그 밖」 합이 곧 총수다
    assert f'data-id="{a}"' not in after and f'data-id="{b}"' in after


def test_maybe_started_titles_still_exist_in_launch_path():
    # 문구가 issues.py 에서 바뀌면 「떴을 수도 있다」 판정이 소리 없이 「확실히 안 떴다」로 떨어져 다시 띄우기가 선다
    src = open(issues.__file__, encoding="utf-8").read()
    for title in dv.MAYBE_STARTED:
        assert title in src, title
