"""손짓 하네스 씨앗(`tests/live/gestures_fixture.py`)이 옛 「지금」 새 화면 갈래를 정말 세우나(이슈 #2349 Task 9).

씨앗이 조용히 비면 라이브 하네스가 행을 못 찾아 SKIP·엉뚱한 FAIL 로 무너진다(README #784) — 여기서 임시 DB 로 미리 잰다."""
import datetime as dt
import importlib.util
import os

import decisions
import recent
import tracker

_PATH = os.path.join(os.path.dirname(__file__), "live", "gestures_fixture.py")
if not os.path.exists(_PATH):  # 발행 트리는 tests/live 를 싣지 않는다 — 씨앗이 없으면 이 파일도 뜻이 없다(이슈 #2379)
    import pytest
    pytest.skip("tests/live/gestures_fixture.py 없음(발행 트리)", allow_module_level=True)


def _fixture():
    spec = importlib.util.spec_from_file_location("gestures_fixture_t", _PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _at(s):
    return dt.datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S")


def test_seed_now_lanes():
    c = tracker.connect()
    out = _fixture().seed(c, tracker)
    rows = c.execute("SELECT * FROM issue_decision").fetchall()
    assert len(rows) == 2
    assert sorted(bool(r["deferred_at"]) for r in rows) == [False, True]
    open_row = next(r for r in rows if not r["deferred_at"])
    assert decisions.parse_bundle(open_row)["picks"] == [0, 0]
    issue = tracker.get(c, out["dec"][0])
    assert issue["state"] == "doing" and tracker.WAIT_DECISION_TAG in issue["tags"].split(",")
    # 오늘 닫힘과 머지가 60초 안 — 오늘 끝남 한 줄 「닫힘 · 머지」
    since = recent.today_since()
    evs = [r for r in recent._rows(c, since, 50) if r["issue_id"] == out["done"][0]]
    kinds = {r["kind"]: _at(r["at"]) for r in evs}
    assert set(kinds) >= {"close", "merge"}
    assert abs((kinds["close"] - kinds["merge"]).total_seconds()) <= 60
    assert len(tracker.merge_reqs(c, "waiting")) == 1
    assert len(tracker.merge_reqs(c, "failed")) == 1


def test_seed_other_row_can_launch(tmp_path, monkeypatch):
    """이슈 #20355 — 「그 밖」 줄은 띄울 수 있는 저장소에 묶여야 시트에 「그래도 맡기기」가 선다(못 띄우면 「발사 준비 화면」, #20028).
    씨앗이 그 줄만 `repo:gest` 로 묶고, 사본 전용 `.claude.json`(`CLAUDE_CONFIG_DIR`)이 그 빈 폴더를 신뢰하면 `_stopped` 가 거짓이다."""
    import json

    import delegate_model
    import delegate_view
    repo = tmp_path / "repo"
    repo.mkdir()
    (tmp_path / ".claude.json").write_text(json.dumps({"projects": {os.path.realpath(repo): {"hasTrustDialogAccepted": True}}}))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    c = tracker.connect()
    out = _fixture().seed(c, tracker, repo_dir=repo)
    rows = [dict(tracker.get(c, i)) for i in out["other"] + out["plain"][:1]]
    delegate_model.place(c, rows)
    assert [delegate_view._stopped(r) for r in rows] == [False, False, True]   # 묶은 「그 밖」 줄만 뜬다 — 다른 행은 그대로


def test_seed_other_rows_two_and_ready_unchanged():
    """이슈 #20429 — 상세⑦~⑩ 은 「그 밖」 줄이 둘 미만이면 SKIP 이다. 씨앗이 「그 밖」 줄 둘을 세우고(앞 것이 ⑦b 가 누르는
    첫 줄), ③~⑥ 이 재는 「바로」 줄 수와 덩어리 머리는 그대로다(「그 밖」 줄을 더하기 전과 같은 11 줄 · 덩어리 없음)."""
    import delegate_model
    c = tracker.connect()
    fx = _fixture()
    out = fx.seed(c, tracker, jobs=None)
    m = delegate_model.build(c)
    assert [r["id"] for r in m["other"]] == out["other"] and len(out["other"]) >= 2
    assert [r["title"] for r in m["other"]] == list(fx.OTHER_TITLES)
    assert m["counts"]["ready"] == len(out["rep"]) + len(out["plain"]) + 3 and m["chunks"] == []
