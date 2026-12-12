"""DB 작업대는 이슈 DB 에 아무것도 쓰지 않는다(이슈 #20183 설계 6절 「팀 서버로 가지 않는다」) — 표·설정·행, 팀 보낼 칸 모두."""
import ast
import json
import os
import sys

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))   # dbb_fake
import console  # noqa: E402,F401 — 플러그인이 실린다
import dbb_api  # noqa: E402
import dbb_bridge  # noqa: E402
import dbb_drivers  # noqa: E402
import dbb_sql  # noqa: E402
import team_fixture  # noqa: E402
import tracker  # noqa: E402
from dbb_fake import FakeProc, ok  # noqa: E402

FORBIDDEN = {"tracker", "teamapi", "teamsync", "people"}


def _handler(req):
    if req["op"] == "test":
        return [(0, ok(req, product="P", version="1", driver="D", ms=1))]
    if req["op"] == "schemas":
        return [(0, ok(req, schemas=["public"], current="public"))]
    if req["op"] in ("query", "update_row"):
        resp = ok(req, count=1, warnings=[], sql="UPDATE t SET a = ?")
        resp["tx_pending"] = True
        return [(0, resp)]
    if req["op"] == "commit":
        return [(0, ok(req, committed=True, was_pending=True))]
    return [(0, ok(req))]


@pytest.fixture
def bridge(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_DBBENCH_DIR", str(tmp_path / "dbb"))
    dbb_api.reset_bridge()
    b = dbb_bridge.Bridge(lambda: FakeProc(_handler), idle_every=0)
    monkeypatch.setattr(dbb_api, "get_bridge", lambda: b)
    monkeypatch.setattr(dbb_drivers, "engine_status",
                        lambda env=None: {e: {"ready": True, "version": "", "source": "", "hint": ""} for e in dbb_sql.ENGINES})
    monkeypatch.setattr(dbb_drivers, "bridge_problem", lambda env=None, site_java="", engines=None: None)
    yield b
    b.stop()
    dbb_api.reset_bridge()


def _call(fn, **fields):
    code, body, _ct = fn("/dbbench/api/x", {k: [v] for k, v in fields.items()})
    return code, json.loads(body)


def test_workbench_writes_nothing_to_the_issue_db(bridge):
    conn = tracker.connect()
    team_fixture.joined(conn)

    def measure():
        outbox = conn.execute("SELECT COUNT(*) FROM sync_outbox").fetchone()[0]
        names = sorted(r[0] for r in conn.execute("SELECT name FROM sqlite_master"))
        return outbox, names

    before = measure()
    code, body = _call(dbb_api.conn_save, name="pg", engine="postgresql", host="db.example", secret="x" + "y")
    assert code == 200
    cid = body["conn"]["id"]
    assert _call(dbb_api.conns)[0] == 200
    assert _call(dbb_api.test, id=cid)[0] == 200
    assert _call(dbb_api.schemas, id=cid)[0] == 200
    assert _call(dbb_api.query, id=cid, sql="UPDATE t SET a = 1")[0] == 200
    assert _call(dbb_api.update_row, id=cid, schema="s", table="t", pk=json.dumps({"ID": "1"}),
                 set=json.dumps({"A": "2"}), before="1")[0] == 200
    assert _call(dbb_api.tx, id=cid)[1]["conns"][cid]["pending"] is True
    assert _call(dbb_api.commit, id=cid)[0] == 200
    assert _call(dbb_api.tx)[0] == 200
    assert _call(dbb_api.conn_delete, id=cid) == (200, {"ok": True, "deleted": True})
    assert measure() == before


def test_dbb_modules_do_not_import_issue_or_team_modules():
    hits = []
    for name in sorted(os.listdir(_PLUGIN)):
        if not name.endswith(".py"):
            continue
        tree = ast.parse(open(os.path.join(_PLUGIN, name), encoding="utf-8").read())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                mods = [node.module or ""]
            else:
                continue
            hits += [(name, m) for m in mods if m.split(".")[0] in FORBIDDEN]
    assert hits == []
