"""조정 이슈 머리 줄의 「N회차 세션이 돌고 있다」 — 사슬 대표 행이 아니라 이슈 조정 세션 자신의 회차를 적는다(이슈 #20306).

`next_action.for_issue` 의 `run` 은 사슬 대표 행(`flow._pick_session`)이라 조각 세션일 수 있다. 머리 줄은 `own`(이 이슈 자신의
산 세션 행)이 있으면 그 회차를, 없으면 누구 세션인지(「조각 #N 1회차 세션」)를 적는다."""
import next_view as nv


def _what(monkeypatch, got):
    seen = {}

    def fake(got, ctx, kind, what, sub, go, **kw):
        seen["what"] = what
        return ""
    monkeypatch.setattr(nv, "_taken_head", fake)
    nv._coord_head(got, {"iid": 1}, token="T", fr="")
    return seen["what"]


def _got(run, own):
    return {"next": None, "sess": "ok", "issue": {"id": 1, "state": "doing"}, "run": run, "own": own}


def test_own_coordinator_session_round_wins_over_the_chain_row(monkeypatch):
    run = {"n": 1, "run": "", "session": {"iid": 4, "n": 1}}
    own = {"iid": 1, "n": 2, "run": "", "live": True}
    assert _what(monkeypatch, _got(run, own)) == "지금 할 일 없음 — 2회차 세션이 돌고 있다"


def test_without_own_session_names_the_fragment(monkeypatch):
    run = {"n": 1, "run": "", "session": {"iid": 4, "n": 1}}
    assert _what(monkeypatch, _got(run, None)) == "지금 할 일 없음 — 하위 이슈 #4 1회차 세션이 돌고 있다"


def test_own_row_from_the_chain_is_unchanged(monkeypatch):
    run = {"n": 3, "run": "", "session": {"iid": 1, "n": 3}}
    assert _what(monkeypatch, _got(run, None)) == "지금 할 일 없음 — 3회차 세션이 돌고 있다"
