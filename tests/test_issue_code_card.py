"""이슈 상세의 코드 자리(이슈 #20621 결정 13) — 쓸 수 있는 코드는 진단 안의 「코드」 줄이고, 안 끝났거나 실패한 코드는 「지금 할 일」 아래
한 줄(`div.nx-code#code`)이다. 단계 셈은 `codestage_facts.for_issues` 를 대역으로 갈아 끼워 잰다(실제 git 판정은 `test_codestage_facts.py` 몫)."""
import datetime as dt
import re

import pytest

import codestage_facts
import codestage_view
import issue_face
import issues
import next_view
import tracker

NOW = dt.datetime(2026, 12, 6, 12, 0)
LINE = '<div class="nx-code" id="code">'
BAND = 'aria-label="머지 진행"'


def _item(k, word, *, repo="watchdog", label="관제소", rid=1, fix="", at="", det="", step="배포", end="배포 확인", step_at=""):
    return {"repo": repo, "label": label, "rid": rid, "iid": 1, "k": k, "word": word, "det": det or f"{label} 까닭",
            "fix": fix, "fix_at": "", "at": at, "done": 1, "n": 3, "end": end,
            "steps": [("ok", "머지 게이트", "큐 7", "2026-12-04T10:00:00"), (k, step, "설명", step_at), ("none", end, "", "")]}


def _stage(items, k="fail", word="배포 실패", det="근거"):
    return {"k": k, "word": word, "det": det, "items": items, "worst": items[0] if items else None, "none": not items}


@pytest.fixture
def req(conn):
    """이슈 하나와 요청 하나 — (이슈 id, 요청 id). 요청은 머지됨으로 두고 끝난 때를 옛날로 옮긴다(머지 띠가 안 선다)."""
    iid = tracker.create(conn, "코드 줄 이슈", size="M", src=("web", "시험"))
    rid = tracker.merge_req_create(conn, iid, "worktree-a", "초록", pan=3)
    _state(conn, rid, "merged")
    return iid, rid


def _state(conn, rid, state, *, updated="2026-01-02T03:04:05"):
    conn.execute("UPDATE merge_request SET state=?, updated=? WHERE id=?", (state, updated, rid))
    conn.commit()


def _stub(monkeypatch, iid, stage, seen=None):
    def fake(_conn, iids, _now, **_kw):
        if seen is not None:
            seen.append(list(iids))
        return {iid: stage}
    monkeypatch.setattr(codestage_facts, "for_issues", fake)


def _page(iid):
    code, html = issues.render_issue_detail("T", iid, agents={})
    assert code == 200
    return html


def _head(html):
    """머리 줄(`#launch`) — 배치 상자가 시작하기 전까지."""
    return html[html.index('id="launch"'):html.index('<div class="ig-top">')]


def _ev(html):
    """진단의 근거."""
    m = re.search(r'<div class="dg-ev">.*?</dl></div>', _head(html), re.S)
    return m.group(0) if m else ""


def _text(h):
    return " ".join(re.sub(r"<[^>]+>", " ", re.sub(r'<span class="msr[^>]*>[^<]*</span>', "", h)).split())


# ── 자리 ──

def test_no_requests_are_never_measured(conn, monkeypatch):
    iid = tracker.create(conn, "요청 없는 이슈", size="M", src=("web", "시험"))
    called = []
    monkeypatch.setattr(codestage_facts, "for_issues", lambda *a, **k: called.append(1) or {})
    html = _page(iid)
    assert 'id="code"' not in html and "<dt>코드</dt>" not in html and not called
    assert issue_face.code_state(conn, iid, NOW) is None


@pytest.mark.parametrize("k,word,line", [("ok", "쓸 수 있음", False), ("none", "단계 모름", False), ("run", "배포 중", True),
                                         ("wait", "배포 전", True), ("me", "승인 대기", True), ("fail", "배포 실패", True)])
def test_state_picks_the_place(req, monkeypatch, k, word, line):
    iid, rid = req
    seen = []
    _stub(monkeypatch, iid, _stage([_item(k, word, rid=rid)], k, word), seen)
    html = _page(iid)
    assert seen == [[iid]]                                     # 쪽 하나에 한 번만 잰다
    assert (LINE in html) is line and ("<dt>코드</dt>" in _ev(html)) is not line
    assert html.count('id="code"') == 1                        # 주소 `#code` 는 줄이나 진단 하나에 산다
    if line:
        assert f"코드 · {word}" in _text(_head(html)[_head(html).index(LINE):])
    top = html[html.index('<div class="ig-top">'):html.index('<div class="ig-rep">')]
    assert "코드" not in _text(top) and "cd-card" not in html      # 옛 카드는 없다


def test_usable_code_says_pan_place_and_time_in_the_diagnosis(req, monkeypatch):
    iid, rid = req
    _stub(monkeypatch, iid, _stage([_item("ok", "쓸 수 있음", rid=rid, at="2026-01-05T23:08:00", step_at="2026-01-05T23:08:00")], "ok", "쓸 수 있음"))
    ev = _ev(_page(iid))
    t = _text(ev)
    assert "판 3 까지 쓸 수 있음 — 관제소 01-05 23:08 배포" in t
    assert ev.count("<li>") == 3 and "머지 게이트" in t and "배포 확인" in t
    assert f'href="/merge?all=1&amp;at={rid}#mq{rid}"' in ev and f"머지 큐 {rid} 열기" in t


def test_pan_zero_is_not_written():
    row = issue_face.code_row(_item("ok", "쓸 수 있음", at="2026-12-06T09:08:00"), {"id": 1, "pan": 0, "state": "merged"}, NOW)
    assert row["text"] == "쓸 수 있음 — 관제소 09:08 배포"


def test_unknown_stage_never_says_usable(req, monkeypatch):
    iid, rid = req
    it = _item("none", "단계 모름", rid=rid, det="관제소 머지 커밋을 못 쟀다")
    _stub(monkeypatch, iid, _stage([it], "none", "단계 모름"))
    t = _text(_ev(_page(iid)))
    assert "단계 모름 — 관제소 머지 커밋을 못 쟀다" in t and "쓸 수 있음" not in t


def test_failure_line_is_red_with_reason_time_and_links(req, monkeypatch):
    iid, rid = req
    tracker_log = _deploy_log(iid)
    it = _item("fail", "배포 실패", rid=rid, fix="deploy", det="관제소 복사 전에 멈춤", step_at="2026-01-05T07:58:00")
    _stub(monkeypatch, iid, _stage([it]))
    h = _head(_page(iid))
    line = h[h.index(LINE):]
    assert '<div class="nx-cl bad">' in line and ">warning<" in line
    assert "코드 · 배포 실패, 관제소 복사 전에 멈춤 · 01-05 07:58" in _text(line).replace(" ,", ",")
    assert f'href="#log{tracker_log}"' in line and "배포 기록 — 마지막 줄" in line      # 이 쪽의 그 줄로 — 제 쪽을 다시 열지 않는다
    assert 'href="/merge#lane-watchdog"' in line


def _deploy_log(iid):
    conn = tracker.connect()
    try:
        tracker.add_log(conn, iid, "[배포 실패] watchdog — rc=1 · 멈췄다", src=("web", "시험"))
        return conn.execute("SELECT MAX(id) FROM issue_log WHERE issue_id=?", (iid,)).fetchone()[0]
    finally:
        conn.close()


def test_time_is_not_said_twice():
    it = _item("run", "배포 중", det="관제소 10:01 머지 · 배포 도는 중", step_at="2026-12-06T10:01:00")
    row = issue_face.code_row(it, {"id": 1, "pan": 0, "state": "merged"}, NOW)
    assert row["when"] == ""


def test_running_line_is_plain_and_reaches_the_queue(req, monkeypatch):
    iid, rid = req
    _stub(monkeypatch, iid, _stage([_item("run", "배포 중", rid=rid)], "run", "배포 중"))
    h = _head(_page(iid))
    line = h[h.index(LINE):]
    assert '<div class="nx-cl">' in line and " bad" not in line and f"머지 큐 {rid} 열기" in line


def test_two_repositories_each_say_their_own(conn, req, monkeypatch):
    iid, rid = req
    items = [_item("ok", "쓸 수 있음", rid=rid, at="2026-01-05T23:08:00"),
             _item("wait", "push 대기", repo="edge", label="EdgeSquare", rid=rid + 1, step="push", end="push", det="EdgeSquare 18:00 push 예정")]
    _stub(monkeypatch, iid, _stage(items, "wait", "push 대기"))
    html = _page(iid)
    line = re.search(re.escape(LINE) + r".*?</div></div>", html, re.S).group(0)
    assert "코드 · push 대기" in _text(line) and "관제소" not in _text(line) and line.count('class="nx-cl') == 1
    assert "관제소 01-05 23:08 배포" in _text(_ev(html)) and "EdgeSquare" not in _text(_ev(html))
    assert html.count('id="code"') == 1
    both = [_item("ok", "쓸 수 있음", rid=rid), _item("ok", "쓸 수 있음", repo="edge", label="EdgeSquare", rid=rid + 1, end="push")]
    _stub(monkeypatch, iid, _stage(both, "ok", "쓸 수 있음"))
    html = _page(iid)
    assert _ev(html).count("<dt>코드</dt>") == 2 and html.count('id="code"') == 1


# ── 머지 띠와 나눠 말하기 ──

def test_the_band_speaks_first(conn, req, monkeypatch):
    """띠가 그 요청을 그리는 동안 줄은 없다 — 게이트 로그와 다시 올리기는 띠의 것이다. `#code` 는 진단에 남는다."""
    iid, rid = req
    _state(conn, rid, "failed")
    _stub(monkeypatch, iid, _stage([_item("fail", "머지 실패", rid=rid, fix="merge")], "fail", "머지 실패"))
    html = _page(iid)
    assert LINE not in html and '<section class="mp" data-state="fail' in html
    assert f'/merge/{rid}/retry' in html and '<dd id="code">' in _ev(html)


def test_merge_failure_without_a_band_names_its_links(conn, req, monkeypatch):
    iid, rid = req
    monkeypatch.setattr(next_view, "_bands", lambda *a: [])
    _stub(monkeypatch, iid, _stage([_item("fail", "머지 실패", rid=rid, fix="merge")], "fail", "머지 실패"))
    h = _head(_page(iid))
    t = _text(h[h.index(LINE):])
    assert "게이트 로그 열기" in t and "머지 큐에서 다시 올리기" in t


def test_deploy_wait_gets_a_line_after_the_band_is_gone(conn, req, monkeypatch):
    iid, rid = req
    _stub(monkeypatch, iid, _stage([_item("wait", "배포 전", rid=rid)], "wait", "배포 전"))
    _state(conn, rid, "merged", updated=dt.datetime.now().strftime("%Y-%m-%dT%H:%M:%S"))
    html = _page(iid)
    assert BAND in html and LINE not in html
    _state(conn, rid, "merged", updated=(dt.datetime.now() - dt.timedelta(minutes=31)).strftime("%Y-%m-%dT%H:%M:%S"))
    html = _page(iid)
    assert BAND not in html and LINE in html


def test_merged_band_does_not_hide_a_failed_deploy(conn, req, monkeypatch):
    """「머지됨」 띠는 배포를 말하지 않는다 — 머지 직후의 배포 실패를 30분 동안 감추지 않는다."""
    iid, rid = req
    _state(conn, rid, "merged", updated=dt.datetime.now().strftime("%Y-%m-%dT%H:%M:%S"))
    _stub(monkeypatch, iid, _stage([_item("fail", "배포 실패", rid=rid, fix="deploy")]))
    html = _page(iid)
    assert BAND in html and LINE in html


# ── 그 밖 ──

def test_broken_count_leaves_the_page_standing(req, monkeypatch, capsys):
    iid, _rid = req

    def boom(*a, **k):
        raise RuntimeError("git 깨짐")
    monkeypatch.setattr(codestage_facts, "for_issues", boom)
    html = _page(iid)
    assert 'id="code"' not in html and '<div class="id-main">' in html
    err = [x for x in capsys.readouterr().err.splitlines() if "git 깨짐" in x]
    assert len(err) == 1


def test_all_requests_canceled_is_a_fact_not_a_line(conn, req, monkeypatch):
    iid, rid = req
    _state(conn, rid, "canceled")
    _stub(monkeypatch, iid, _stage([], "me", "머지 요청 전", "닫거나 다음 회차를 정할 차례"))
    html = _page(iid)
    assert LINE not in html and "머지 요청 전 — 닫거나 다음 회차를 정할 차례" in _text(_ev(html))
    assert f"머지 큐 {rid} 열기" in _text(_ev(html))


@pytest.mark.parametrize("k", ["ok", "fail"])
def test_page_and_fragment_say_the_same(req, monkeypatch, k):
    iid, rid = req
    _stub(monkeypatch, iid, _stage([_item(k, "낱말", rid=rid, fix="deploy" if k == "fail" else "")], k, "낱말"))
    page = _page(iid)
    code, frag = next_view.render_line_fragment("T", iid)
    pick = (lambda h: h[h.index(LINE):h.index("</div></div>", h.index(LINE))]) if k == "fail" else _ev_part
    assert code == 200 and pick(page) == pick(frag)


def _ev_part(h):
    return re.search(r'<dt>코드</dt><dd id="code">.*?</dd>', h, re.S).group(0)


def test_line_survives_while_sessions_are_unknown(req, monkeypatch):
    """세션 목록을 모으는 중인 줄에도 실패는 선다 — 코드는 세션과 상관없이 안다."""
    iid, rid = req
    ctx = {"iid": iid, "state": "open", "look": "", "code": {
        "now": NOW, "line": [issue_face.code_row(_item("fail", "배포 실패", rid=rid), {"id": rid, "pan": 0, "state": "merged"}, NOW)], "facts": []}}
    monkeypatch.setattr(next_view, "_look_row", lambda c: "")
    assert LINE in next_view._bare_line(ctx, "확인 중", "")


def test_real_facts(conn):
    """대역 없이 — 머지 전 요청이면 띠가 말하고 진단에 단계가 선다."""
    iid = tracker.create(conn, "실물", size="M", src=("web", "시험"))
    assert tracker.merge_req_create(conn, iid, "worktree-b", "초록")
    html = _page(iid)
    assert LINE not in html and '<dd id="code">' in _ev(html) and "머지 게이트" in _text(_ev(html))


def test_the_old_card_is_gone():
    assert not hasattr(codestage_view, "issue_card") and not hasattr(issues, "_code_card")


def test_unread_sessions_use_the_unreachable_icon():
    assert ">cloud_off<" in next_view._ic("unknown")
