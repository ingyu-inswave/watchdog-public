"""요청 카드의 「답 초안 세션」 줄(이슈 #20494 판 3 Task 6) — 받은 사람이 `waiting` 이고 열린 사실 물음이 있으면 물음 위에 선다.

줄의 상태는 `askdraft.last` 의 마지막 행(같은 차례의 것만)이고, 못 띄우는 까닭(`askdraft.blocked_why`)이 있으면 단추를 끄고 까닭을 단다.
누름은 `POST /issues/<번호>/ask-draft` 하나 — 사람이 화면에서 누른 폼만 받고 명령·세션 머리는 403, 행을 쓰지 않는다.
보내기 단추와 글 칸은 그대로다(초안은 칸에 미리 들어갈 뿐이다)."""
import datetime
import re

import pytest

import askcard
import askdraft
import askcopy
import tracker
from test_askcard import _op, _post, _view, ask, bob, call, card_of, handler, seqs_of, srv  # noqa: F401 — 픽스처를 이 파일에서도 쓴다


def _ago(seconds):
    return (datetime.datetime.now().replace(microsecond=0) - datetime.timedelta(seconds=seconds)).isoformat(timespec="seconds")


def _row(state, *, view=None, **kw):
    base = {"id": 1, "ask_id": 7, "turned_at": (view or _view("waiting"))["turned_at"], "how": "manual", "model": "sonnet",
            "state": state, "started": _ago(110), "ended": "", "cost_usd": None, "duration_ms": None, "error": "", "draft_rev": None,
            "from_login": "alice"}
    return base | kw


def _run(row=None, why="", model="sonnet"):
    return {"row": row, "why": why, "model": model}


def _draft(html):
    m = re.search(r'<div class="ak-draft".*?</div></div>', html, re.S)
    return m.group(0) if m else ""


def _text(html):
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


# ── 줄이 서는 자리 ────────────────────────────────────────────────────────

@pytest.mark.parametrize("state", ["waiting", "asked_back", "answered", "declined", "closed"])
@pytest.mark.parametrize("me", ["alice", "bob", "carol"])
def test_draft_button_only_for_recipient_waiting_with_facts(state, me):
    html = askcard.card(_view(state), me=me, token="tok", back="", run=_run())
    shown = (state, me) == ("waiting", "bob")
    assert ('class="ak-draft"' in html) == shown
    if shown:
        d = _draft(html)
        assert "답 초안 세션 띄우기" in d and "사실 물음 1개를 저장소에서 찾아 초안을 쓴다 · sonnet" in _text(d)
        assert f'action="/issues/7/{askcard.DRAFT_ACTION}"' in d and 'name="token" value="tok"' in d
        assert html.index('class="ak-draft"') < html.index('id="ak-q1"')            # 물음 위
    # 사실 물음이 없거나 모두 답했으면 서지 않는다
    v = _view(state)
    v["questions"] = [q for q in v["questions"] if q["kind"] != "fact"]
    assert 'class="ak-draft"' not in askcard.card(v, me=me, token="tok", back="", run=_run())
    v = _view(state)
    v["questions"][0] = {**v["questions"][0], "state": "answered", "answer": "있다"}
    assert 'class="ak-draft"' not in askcard.card(v, me=me, token="tok", back="", run=_run())


def test_no_run_material_no_row_and_forms_do_not_nest():
    """`run` 을 안 주면(합류 전 콘솔·옛 부르는 쪽) 줄이 없다. 줄의 폼은 답 폼 밖에 선다 — 폼 안 폼은 HTML 이 아니다."""
    assert 'class="ak-draft"' not in askcard.card(_view("waiting"), me="bob", token="tok", back="")
    html = askcard.card(_view("waiting"), me="bob", token="tok", back="", run=_run())
    depth, deepest = 0, 0
    for m in re.finditer(r"<(/?)form\b", html):
        depth += -1 if m.group(1) else 1
        deepest = max(deepest, depth)
    assert deepest == 1 and depth == 0
    # 보내기 단추와 글 칸은 그대로다
    assert 'name="do" value="answer"' in html and 'name="a-1"' in html


# ── 상태별 글 ─────────────────────────────────────────────────────────────

def test_running_and_queued_rows_reread_every_five_seconds():
    html = askcard.card(_view("waiting"), me="bob", token="tok", back="/x", run=_run(_row("running")))
    d = _text(_draft(html))
    assert "초안을 쓰는 중 · 2분째" in d and "답 초안 세션 띄우기" not in d and "다시 띄우기" not in d
    root = re.search(r'<div class="card askcard"[^>]*>', html).group(0)
    assert f'data-refetch="/issues/7/{askcard.FRAG_ACTION}?back=%2Fx"' in root and f'data-refetch-every="{askcard.POLL_MS}"' in root
    assert askcard.POLL_MS == 5000
    html = askcard.card(_view("waiting"), me="bob", token="tok", back="", run=_run(_row("queued", how="auto")))
    d = _text(_draft(html))
    assert "초안을 쓰는 중 · 곧 시작한다" in d and "저절로" in d and "data-refetch-every" in html
    for st in ("done", "error", "dropped"):
        html = askcard.card(_view("waiting"), me="bob", token="tok", back="", run=_run(_row(st)))
        assert "data-refetch-every" not in html


def test_queued_row_held_by_the_account_brake_says_why_and_stops_rereading():
    """줄 선 행이 계정 여유 브레이크에 막혀 있으면(며칠일 수 있다) 「곧 시작한다」 대신 그 까닭을 세우고 5초 다시 읽기를 걸지 않는다(최종 리뷰 I4)."""
    why = "계정 여유가 없다(a1 주간 95%, 기준 90%)"
    html = askcard.card(_view("waiting"), me="bob", token="tok", back="", run=_run(_row("queued", how="auto"), why=why))
    d = _text(_draft(html))
    assert f"{askcard.DRAFT_HELD} — {why} · 여유가 돌아오면 띄운다" in d and "곧 시작한다" not in d
    assert "data-refetch" not in html
    # 브레이크가 아닌 까닭(이미 다른 세션이 돈다)으로 줄 서 있으면 그대로 다시 읽는다 — 곧 풀린다
    html = askcard.card(_view("waiting"), me="bob", token="tok", back="", run=_run(_row("queued", how="auto"), why="이미 초안 세션이 돈다"))
    assert "곧 시작한다" in _text(_draft(html)) and "data-refetch-every" in html
    # 도는 행은 브레이크가 걸려도 다시 읽는다(끝나는 것을 보여야 한다)
    html = askcard.card(_view("waiting"), me="bob", token="tok", back="", run=_run(_row("running"), why=why))
    assert "data-refetch-every" in html


def test_done_row_shows_model_time_cost():
    row = _row("done", duration_ms=72_400, cost_usd=0.2134, ended=_ago(5))
    d = _draft(askcard.card(_view("waiting"), me="bob", token="tok", back="", run=_run(row)))
    assert "Claude 초안 · sonnet · 1분 12초 · 0.21달러" in _text(d) and "다시 띄우기" in d
    assert "disabled" not in d and "저절로" not in d
    # 비용·시간이 없는 행은 그 칸을 빼고 말한다
    d = _draft(askcard.card(_view("waiting"), me="bob", token="tok", back="", run=_run(_row("done", model="opus"))))
    assert "Claude 초안 · opus" in _text(d) and "달러" not in d


def test_error_row_shows_reason_and_retry():
    row = _row("error", error="세션이 넣을 답을 하나도 내지 않았다", how="auto")
    d = _draft(askcard.card(_view("waiting"), me="bob", token="tok", back="", run=_run(row)))
    assert "세션이 넣을 답을 하나도 내지 않았다" in _text(d) and "다시 띄우기" in d and "저절로" in d
    row = _row("abandoned", error=askdraft.ABANDONED)
    d = _draft(askcard.card(_view("waiting"), me="bob", token="tok", back="", run=_run(row)))
    assert askdraft.ABANDONED in _text(d) and "다시 띄우기" in d


def test_dropped_row_says_the_draft_was_dropped():
    d = _draft(askcard.card(_view("waiting"), me="bob", token="tok", back="", run=_run(_row("dropped"))))
    assert "먼저 답해 초안을 버렸다" in _text(d) and "<button" not in d


def test_a_row_of_an_earlier_turn_is_not_this_turn():
    """앞 차례의 행(다시 묻기 전)은 이 차례의 초안이 아니다 — 처음처럼 띄우기 단추가 선다."""
    row = _row("done", turned_at="2000-01-01T00:00:00", duration_ms=1000, cost_usd=0.1)
    d = _draft(askcard.card(_view("waiting"), me="bob", token="tok", back="", run=_run(row)))
    assert "답 초안 세션 띄우기" in d and "Claude 초안" not in d


@pytest.mark.parametrize("state", ["none", "done", "error"])
def test_blocked_reason_turns_the_button_off(state):
    why = "이 PC 에 edge 저장소가 없다 — 등록되지 않았다"
    row = None if state == "none" else _row(state, error="x" if state == "error" else "")
    d = _draft(askcard.card(_view("waiting"), me="bob", token="tok", back="", run=_run(row, why=why)))
    buttons = re.findall(r"<button[^>]*>", d)
    assert len(buttons) == 1 and "disabled" in buttons[0] and why in _text(d)
    # 서버에 닿지 않으면 다른 단추처럼 끈다
    d = _draft(askcard.card(_view("waiting"), me="bob", token="tok", back="", run=_run(row), down=True))
    assert all("disabled" in b for b in re.findall(r"<button[^>]*>", d)) and askcard.DOWN in _text(d)


# ── 조각과 폼(콘솔 라우트) ─────────────────────────────────────────────────

def _put_row(conn, iid, state, **kw):
    turned_at = askcopy.row(conn, iid)["turned_at"]
    cols = {"ask_id": iid, "turned_at": turned_at, "how": "manual", "model": "sonnet", "state": state, "started": _ago(110),
            "ended": "", "from_login": "alice", "error": ""} | kw
    conn.execute(f"INSERT INTO ask_draft_run({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", tuple(cols.values()))
    conn.commit()


@pytest.fixture
def bob_page(ask, bob, monkeypatch):
    """bob 의 카드 조각 — `put` 으로 행을 넣고 `get()` 으로 그린다. 저장소가 없어 기본은 「등록되지 않았다」로 막힌다."""
    class P:
        iid = ask

        def put(self, state, **kw):
            _put_row(bob, ask, state, **kw)

        def get(self):
            return card_of(ask)
    return P()


def test_fragment_draws_the_row_from_the_run_table(bob_page, monkeypatch):
    html = bob_page.get()
    d = _draft(html)
    assert "답 초안 세션 띄우기" in d and "disabled" in d and "edge 저장소가 없다" in _text(d)      # 이 PC 에 edge 가 없다
    monkeypatch.setattr(askdraft, "blocked_why", lambda conn, iid: None)
    bob_page.put("done", duration_ms=72_400, cost_usd=0.21)
    d = _draft(bob_page.get())
    assert "Claude 초안 · sonnet · 1분 12초 · 0.21달러" in _text(d) and "다시 띄우기" in d and "disabled" not in d
    bob_page.put("error", error="팀 서버에서 요청을 못 읽었다", how="auto")
    d = _draft(bob_page.get())
    assert "팀 서버에서 요청을 못 읽었다" in _text(d) and "저절로" in d and "다시 띄우기" in d


def test_lines_an_api_model_wrote_are_not_marked_claude(bob_page, srv, ask):
    s1 = seqs_of(srv, ask)[0]
    code, out = call(srv, "bob", "POST", f"/asks/{ask}/draft", {"op_id": _op(), "answers": [{"seq": s1, "answer": "있다 — a.sql 1행"}]})
    assert code in (200, 201), out
    bob_page.put("done", model="fake-small")
    html = bob_page.get()
    assert ">API 초안</span>" in html and "Claude 초안" not in html
    bob_page.put("error", model="fake-small", error="서버가 쉰다")          # 다시 띄운 것이 져도 칸의 글은 앞 실행의 것이다
    assert ">API 초안</span>" in bob_page.get()
    bob_page.put("done", model="opus")
    html = bob_page.get()
    assert ">Claude 초안</span>" in html and ">API 초안</span>" not in html


def test_the_changed_draft_message_names_who_changed_it():
    err = {"text": askcard.WHY["rev_changed"]}
    show = lambda run: askcard.card(_view("waiting"), me="bob", token="tok", back="", err=err, run=run)
    assert "그사이 API 모델이 답 초안을 고쳤다" in show({**_run(), "wrote": "fake-small"})
    assert "그사이 Claude 가 답 초안을 고쳤다" in show(_run())


def test_draft_post_refuses_cli_and_session_headers(ask, bob, handler, monkeypatch):
    calls = []
    monkeypatch.setattr(askdraft, "blocked_why", lambda conn, iid: None)
    monkeypatch.setattr(askdraft, "start", lambda conn, iid, how, runner=None: calls.append((iid, how)) or 1)
    path = f"/issues/{ask}/{askcard.DRAFT_ACTION}"
    for hdr in ({"X-Watchdog-Src": "cli:team-ask"}, {"X-Watchdog-Session": "ab12cd34"}, {"X-Watchdog-Src": "batch"}):
        assert _post(handler, path, {}, hdr)[0] == 403
    assert _post(handler, path, {}, token="wrong")[0] == 403
    assert calls == [] and bob.execute("SELECT COUNT(*) FROM ask_draft_run").fetchone()[0] == 0
    code, head, _ = _post(handler, path, {"back": ["/issues"]})
    assert code == 303 and head["location"].endswith(f"/issues/{ask}?back=%2Fissues#ask-card") and calls == [(ask, "manual")]


def test_draft_post_shows_the_reason_instead_of_launching(ask, bob, handler, monkeypatch):
    calls = []
    monkeypatch.setattr(askdraft, "start", lambda conn, iid, how, runner=None: calls.append(iid) or 1)
    path = f"/issues/{ask}/{askcard.DRAFT_ACTION}"
    code, _head, body = _post(handler, path, {})                     # 이 PC 에 edge 가 없다
    assert code == 409 and "edge 저장소가 없다" in body and calls == []
    assert bob.execute("SELECT COUNT(*) FROM ask_draft_run").fetchone()[0] == 0

    def busy(conn, iid, how, runner=None):
        raise RuntimeError(askdraft.BUSY)
    monkeypatch.setattr(askdraft, "blocked_why", lambda conn, iid: None)
    monkeypatch.setattr(askdraft, "start", busy)
    code, _head, body = _post(handler, path, {})
    assert code == 409 and askdraft.BUSY in body


def test_draft_post_on_a_plain_issue_or_not_my_turn(bob, handler, monkeypatch):
    calls = []
    monkeypatch.setattr(askdraft, "blocked_why", lambda conn, iid: None)
    monkeypatch.setattr(askdraft, "start", lambda conn, iid, how, runner=None: calls.append(iid) or 1)
    iid = tracker.create(bob, "보통 이슈", size="S")
    assert _post(handler, f"/issues/{iid}/{askcard.DRAFT_ACTION}", {})[0] == 404 and calls == []


def test_draft_post_when_it_is_not_my_turn(ask, bob, handler, monkeypatch):
    calls = []
    monkeypatch.setattr(askdraft, "blocked_why", lambda conn, iid: None)
    monkeypatch.setattr(askdraft, "start", lambda conn, iid, how, runner=None: calls.append(iid) or 1)
    bob.execute("UPDATE team_ask SET state='asked_back' WHERE issue_id=?", (ask,))
    bob.commit()
    code, _head, body = _post(handler, f"/issues/{ask}/{askcard.DRAFT_ACTION}", {})
    assert code == 409 and calls == []
