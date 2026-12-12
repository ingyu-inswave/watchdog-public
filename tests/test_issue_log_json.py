"""기록 칸의 JSON 길(이슈 #20152 판 1 작업 3) — `POST /issues/<id>/log` 에 `fmt=json` 이면 남긴 줄 번호와 되돌리기 칸을
JSON 으로 답하고, `undo=1&lid=N` 은 그 이슈의 그 줄을 지운다. `fmt` 가 없으면 지금처럼 302 꼴이다."""
import json

import issues
import tracker
from helpers import new_issue


def _log(iid, src="web", **kw):
    """웹 요청처럼 — 출처는 `console.do_POST` 가 심는 자리를 흉내 낸다(`src="cli"` 면 세션 CLI)."""
    form = {"token": ["tok"]}
    form.update({k: [str(v)] for k, v in kw.items()})
    tracker.set_src(src, "t")
    try:
        return issues.handle_log(iid, form)
    finally:
        tracker.clear_src()


def _texts(conn, iid):
    return [r["text"] for r in conn.execute("SELECT text FROM issue_log WHERE issue_id=? ORDER BY id", (iid,))]


def test_log_json_and_undo(conn):
    a = new_issue(conn, "가나은행 전화", owner="me")
    b = new_issue(conn, "다른 이슈", owner="me")
    code, body, loc = _log(a, text="담당자가 금요일에 다시 준다", fmt="json")
    got = json.loads(body)
    assert (code, loc) == (200, "")
    assert got["ok"] is True and got["said"] == "메모를 남겼다" and isinstance(got["lid"], int)
    assert got["undo"] == {"undo": "1", "lid": got["lid"]}
    assert _texts(conn, a) == ["담당자가 금요일에 다시 준다"]
    # 다른 이슈의 번호로는 안 지운다
    code, body, _ = _log(b, undo="1", lid=got["lid"], fmt="json")
    assert code == 404 and json.loads(body)["ok"] is False and _texts(conn, a) == ["담당자가 금요일에 다시 준다"]
    # 그 이슈의 그 줄은 지운다
    code, body, loc = _log(a, **got["undo"], fmt="json")
    assert (code, loc) == (200, "") and json.loads(body) == {"ok": True, "said": "메모를 지웠다"}
    assert _texts(conn, a) == []
    # fmt 가 없으면 지금처럼 302 꼴
    code, body, loc = _log(a, text="화면 폼에서 남긴 줄")
    assert (code, body) == (200, "") and loc.startswith(f"/issues/{a}")


def test_log_json_refuses_empty_and_bracket(conn):
    a = new_issue(conn, "빈 메모", owner="me")
    code, body, _ = _log(a, text="   ", fmt="json")
    assert json.loads(body) == {"ok": False, "said": "빈 메모는 남기지 않는다"}
    # 대괄호 머리는 기록 머리라 메모로 못 쓴다(R16) — 남기면 메모 칸이 숨겨 사라진 것처럼 보인다
    code, body, _ = _log(a, text="[참고] 대괄호로 시작", fmt="json")
    got = json.loads(body)
    assert got["ok"] is False and got["said"] == "대괄호로 시작하는 글은 기록 머리라 메모로 못 쓴다"
    assert _texts(conn, a) == []


def test_log_json_undo_refuses_record_lines(conn):
    """JSON 되돌리기는 메모 줄만 지운다 — 대괄호 머리 기록(결정·옮김 줄)은 이 길로 안 지운다."""
    a = new_issue(conn, "기록 줄", owner="me")
    tracker.set_src("web", "t")
    try:
        lid = tracker.add_log(conn, a, "[옮김] 할 일 → 정할 것")
    finally:
        tracker.clear_src()
    code, body, _ = _log(a, undo="1", lid=lid, fmt="json")
    assert code == 409 and json.loads(body)["ok"] is False and _texts(conn, a) == ["[옮김] 할 일 → 정할 것"]


def test_log_json_undo_refuses_session_line(conn):
    """세션이 CLI 로 남긴 줄은 메모 되돌리기로 안 지운다."""
    a = new_issue(conn, "세션 기록", owner="me")
    code, body, _ = _log(a, src="cli", text="세션이 남긴 진행 줄", fmt="json")
    lid = json.loads(body)["lid"]
    code, body, _ = _log(a, undo="1", lid=lid, fmt="json")
    got = json.loads(body)
    assert code == 409 and got == {"ok": False, "said": issues.LOG_NOT_LAST}
    assert _texts(conn, a) == ["세션이 남긴 진행 줄"]


def test_log_json_undo_only_latest_web_memo(conn):
    """옛 웹 메모는 안 지우고, 마지막 웹 메모만 지운다 — 그 뒤에 붙은 세션 줄은 「마지막 메모」를 바꾸지 않는다."""
    a = new_issue(conn, "메모 둘", owner="me")
    old = json.loads(_log(a, text="첫 메모", fmt="json")[1])["lid"]
    new = json.loads(_log(a, text="둘째 메모", fmt="json")[1])["lid"]
    _log(a, src="cli", text="세션 줄", fmt="json")
    code, body, _ = _log(a, undo="1", lid=old, fmt="json")
    assert code == 409 and json.loads(body)["said"] == issues.LOG_NOT_LAST
    assert _texts(conn, a) == ["첫 메모", "둘째 메모", "세션 줄"]
    code, body, _ = _log(a, undo="1", lid=new, fmt="json")
    assert code == 200 and json.loads(body) == {"ok": True, "said": "메모를 지웠다"}
    assert _texts(conn, a) == ["첫 메모", "세션 줄"]


def test_log_json_undo_team_locked_409(conn, monkeypatch):
    a = new_issue(conn, "팀 기록", owner="me")
    code, body, _ = _log(a, text="서버에 간 메모", fmt="json")
    lid = json.loads(body)["lid"]

    def locked(*a, **kw):
        raise tracker.TeamRecordLocked()
    monkeypatch.setattr(tracker, "refuse_team_locked", locked)
    code, body, _ = _log(a, undo="1", lid=lid, fmt="json")
    got = json.loads(body)
    assert code == 409 and got["ok"] is False and got["said"]
    assert _texts(conn, a) == ["서버에 간 메모"]
