"""이슈 #1892 — bypass 로 띄운 줄 안 세션이 auto 로 떠 승인 대기로 서던 구멍 둘.

① 인박스 「띄우기」 폼에 권한 확인 생략 칸이 없어 늘 0 으로 떴다.
② 자동 발사가 발사분이 아닌 행(commit·attach·inherit·repair)이나 빈 `last` 의 값을 승계했다 —
   이제 발사분 값만 승계하고 나머지는 설정 `launch.skip_perms` 로 떨어진다."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from helpers import launch_from_registry  # noqa: E402
import inbox  # noqa: E402
import issues  # noqa: E402
import tracker  # noqa: E402


def _set(**kv):
    conn = tracker.connect()
    for k, v in kv.items():
        tracker.setting_set(conn, k, v)
    conn.close()


def _capture(monkeypatch, captured):
    def fake_run_claude(prompt, seq, cwd="~", model=None, once=False,
                        display="", effort=None, skip_perms=False,
                        perm_mode=None, issue_id=None, ctx_max=None):
        captured.update(skip_perms=skip_perms, perm_mode=perm_mode)
        return (f"subexec-{seq}-x", 0, "backgrounded · 0a1b2c34 · x")
    monkeypatch.setattr(issues.dispatch, "run_claude", fake_run_claude)
    monkeypatch.setattr(issues, "_launch_agents", lambda: [])


# ---- ① 인박스 발사 폼 ---------------------------------------------------------

@pytest.mark.parametrize("setting, checked", [("1", True), ("0", False)])
def test_inbox_launch_form_has_skip_perms_following_setting(setting, checked):
    _set(**{"launch.skip_perms": setting})
    conn = tracker.connect()
    iid = tracker.create(conn, "조각", kind="idea")
    conn.close()
    html = inbox.render_detail("tok", iid)
    box = '<input type="checkbox" name="skip_perms" value="1"'
    assert box in html
    assert ((box + " checked") in html) is checked


# ---- ② 승계 규칙 ---------------------------------------------------------------

ON, OFF = {"launch.skip_perms": True}, {"launch.skip_perms": False}


@pytest.mark.parametrize("last, d, want", [
    (None, ON, 1),                                              # 부모 없음 → 설정
    ({}, ON, 1),
    ({}, OFF, 0),
    ({"origin": "commit", "skip_perms": 0}, ON, 1),             # 대화형 세션 기록 행 → 설정
    ({"origin": "attach", "skip_perms": 0}, ON, 1),
    ({"origin": "inherit", "skip_perms": 0}, ON, 1),
    ({"origin": "repair", "skip_perms": 1}, OFF, 0),            # 머지 워커가 고른 1 은 승계 안 함
    ({"origin": "launch", "skip_perms": 0}, ON, 0),             # 사람이 끄고 띄운 발사분은 이긴다
    ({"origin": "launch", "skip_perms": 1}, OFF, 1),
    ({"skip_perms": 0, "model": "opus"}, ON, 0),                # origin 없는 옵션 dict = 발사분
])
def test_inherited_skip_perms(last, d, want):
    assert issues._inherited_skip_perms(last, d) == want


def test_auto_launch_from_commit_row_uses_setting(monkeypatch, tmp_path):
    """대화형 세션(commit 행, 스키마 기본 0)의 후속이 실제 발사 kwarg 까지 bypass 로 나간다."""
    _set(**{"launch.skip_perms": "1"})
    conn = tracker.connect()
    launch_from_registry(monkeypatch, conn, tmp_path)
    iid = tracker.create(conn, "후속", size="S", tags="repo:edge")  # 꼬리표 없는 이슈는 「안 정함」(이슈 #20179 판 2)
    conn.close()
    captured = {}
    _capture(monkeypatch, captured)
    conn = tracker.connect()
    line = issues._auto_launch(conn, iid, {"origin": "commit", "skip_perms": 0},
                               auto_next=False)
    row = tracker.sessions_for(conn, iid)[0]
    conn.close()
    assert line.startswith("launched"), line
    assert captured["skip_perms"] is True
    assert row["skip_perms"] == 1
