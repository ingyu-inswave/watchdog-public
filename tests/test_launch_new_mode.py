"""`issues.launch_new` 의 모드 칸(이슈 #20293 판 2) — 점검 맡기기는 설정 `launch.mode` 와 상관없이 조사 모드로 띄운다."""
import issues
import tracker


def _grab(monkeypatch):
    seen = {}

    def fake(conn, iid, row, opts, prompt, *, back="/issues", **_k):
        seen["mode"], seen["prompt"] = opts["mode"], prompt
        return 302, "/issues/1", None
    monkeypatch.setattr(issues, "_quick_launch", fake)
    return seen


def test_mode_overrides_setting(monkeypatch):
    seen = _grab(monkeypatch)
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "규칙 점검: 시험", body="본문", size="S")
        issues.launch_new(conn, iid, mode="probe")
        assert seen["mode"] == "probe"
        issues.launch_new(conn, iid)
        assert seen["mode"] == issues.launch_opts_default(conn)["mode"]
        issues.launch_new(conn, iid, mode="nonsense")                 # 목록 밖은 무시
        assert seen["mode"] == issues.launch_opts_default(conn)["mode"]
    finally:
        conn.close()
