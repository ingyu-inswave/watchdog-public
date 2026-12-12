"""작업대의 로컬 저장(즐겨찾기·지운 기록)은 팀 서버로 동기화되지 않는다 — Review Focus 5."""
import ast
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_PLUGIN = os.path.dirname(_HERE)
_WD = os.path.dirname(os.path.dirname(_PLUGIN))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, _HERE)
sys.path.insert(0, _WD)
sys.path.insert(0, os.path.join(_WD, "tests"))

import team_fixture  # noqa: E402  (tests/)
import tracker  # noqa: E402
from gbfixture import SOLO_KEY, api_get, api_post, git, page_scene, scene, solo_scene  # noqa: E402,F401
from gbfixture import _isolated_gbstore  # noqa: E402,F401  (저장 폴더 격리 — 자동 고정물)

_TEAM_MODS = {"tracker", "teamsync", "teamschema"}


def _outbox(conn) -> int:
    return conn.execute("SELECT COUNT(*) FROM sync_outbox").fetchone()[0]


def _imports(name: str) -> set:
    src = open(os.path.join(_PLUGIN, name), encoding="utf-8").read()
    mods = set()
    for n in ast.walk(ast.parse(src)):
        if isinstance(n, ast.Import):
            mods |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            mods.add((n.module or "").split(".")[0])
    return mods


def test_no_team_sync(solo_scene, monkeypatch):
    s = solo_scene                                            # 지우기는 등록 저장소와 공통 폴더를 나누지 않는 작업 폴더에서
    conn = tracker.connect()
    try:
        team_fixture.joined(conn)
        team_fixture.team_issue(conn, 150, title="팀", assignee="alice", size="S")
        before = _outbox(conn)
        opened = []
        real = tracker.connect
        monkeypatch.setattr(tracker, "connect", lambda *a, **k: (opened.append(1), real(*a, **k))[1])

        key = "/gitbench/api/" + SOLO_KEY
        code, body = api_post(f"{key}/favorite", {"ref": "refs/heads/wtbranch", "on": "1"})
        assert code == 200 and body == {"favorites": ["refs/heads/wtbranch"]}
        assert api_get(f"{key}/favorites") == (200, {"favorites": ["refs/heads/wtbranch"]})
        code, body = api_post(f"{key}/favorite", {"ref": "refs/heads/wtbranch", "on": "0"})
        assert code == 200 and body == {"favorites": []}
        git(s.env, s.wt, "branch", "done", "main~1")
        sha = git(s.env, s.wt, "rev-parse", "refs/heads/done")
        code, body = api_get(f"{key}/delete-preview", branch="refs/heads/done")
        assert code == 200 and body["canDelete"] is True
        code, body = api_post(f"{key}/delete-branch", {"branch": "refs/heads/done", "expectSha": sha})
        assert code == 200 and body["ok"] is True, body
        code, body = api_get(f"{key}/deleted")
        assert code == 200 and [(d["name"], d["sha"]) for d in body["deleted"]] == [("done", sha)]
        code, body = api_get(f"{key}/restore-preview", name="done", sha=sha)
        assert code == 200 and body["canRestore"] is True
        code, body = api_post(f"{key}/restore-branch", {"name": "done", "sha": sha})
        assert code == 200 and body["ok"] is True, body
        assert api_get(f"{key}/deleted") == (200, {"deleted": []})

        assert _outbox(conn) == before
        assert opened == []                                   # tracker 연결 함수는 한 번도 안 불렸다
    finally:
        conn.close()


def test_store_and_http_layers_do_not_import_team_modules():
    for name in ("gbstore.py", "gbpage.py", "gbwrite.py"):
        assert not _imports(name) & _TEAM_MODS, name
