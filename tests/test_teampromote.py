"""사람 확인 올리기(이슈 #2294 판 C 작업 7, spec 3.6 「쌓인 개인 이슈 올리기」) — 진짜 서버(`ServerProc`)를 상대로.

올리기 몸통(`teampromote.promote`)의 요청 꼴은 `tests/test_team_entries.py` 가 `FakeApi` 로 잰다. 여기는 끝에서 끝이다 —
거절 차례(`refusal`), 카드의 수와 걸린 자리(`preview`), 새 팀 이슈에 같은 수의 기록이 붙고 옛 번호가 안내 행이 되는지,
끊긴 올리기를 다시 부르면 서버 기록이 두 번 생기지 않는지, 못 닿을 때 만든 팀 이슈의 자동 올리기가 그 뒤 바뀐 칸까지
싣는지, 이슈 상세의 카드와 `POST /issues/<id>/promote`, `bin/issue promote` 의 `--yes`·사람 터미널 조건을 잰다."""
import importlib.machinery
import importlib.util
import json
import os
import sys
import time
import urllib.parse

import pytest

import console
import customer
import issue_face
import issue_file
import issue_report
import migrate
import team_fixture
import teamapi
import teampromote
import teamrange
import teamschema
import teamsync
import tracker
from helpers import LiveConsole
from team_server import ServerProc, console_site

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOW = "2026-12-05T10:00:00"
TOKEN = "tok"
IMG_HTML = (b'<html><body><img src="data:image/png;base64,AAAA"><p>x</p>'
            b'<img src="data:image/jpeg;base64,BBBB"></body></html>')
WEB = ("web", "POST /issues/1/promote", "")


@pytest.fixture
def srv(tmp_path):
    s = ServerProc(tmp_path)
    yield s
    s.close()


@pytest.fixture
def registry(tmp_path):
    """세션 등록부 폴더(conftest 가 `WATCHDOG_CLAUDE_SESSIONS` 를 이리 돌린다) — 비어 있으면 산 세션이 없다."""
    d = tmp_path / "sessions"
    d.mkdir(exist_ok=True)
    return d


def _console(tmp_path, monkeypatch, srv):
    """합류한 콘솔 — 팀 레포 `edge`(org/edge), 개인 레포 `mine`(me/mine), 사이트 설정은 `srv` 를 가리킨다."""
    console_site(tmp_path, monkeypatch, srv)
    conn = tracker.connect()
    team_fixture.joined(conn, epoch=srv.epoch)
    for key, gh, team in (("edge", "org/edge", 1), ("mine", "me/mine", 0)):
        conn.execute("INSERT INTO repo(key, label, github, base, enabled, team, created, updated)"
                     " VALUES(?, ?, ?, 'develop', 1, ?, ?, ?)", (key, key, gh, team, NOW, NOW))
    conn.commit()
    teamsync.mark_up(conn)
    return conn


def _piled(conn, *, body="쌓인 본문"):
    """개인으로 지내며 기록이 쌓인 이슈 — 로그 셋, 답한 결정 하나(로그에 묶음), `data:` 이미지 둘 든 리포트 하나,
    첨부 하나(3바이트). 마지막에 팀 레포 태그를 얻는다 → (번호, {표: 옛 id 목록})."""
    iid = tracker.create(conn, "쌓인 일", body=body, size="S")
    assert iid >= migrate.PERSONAL_FIRST_ID
    logs = [tracker.add_log(conn, iid, f"한 줄 {n}") for n in range(3)]
    did = tracker.add_decision(conn, iid, log_id=logs[0], title="고를 것", body="", options=["가", "나"])
    assert tracker.answer_decision(conn, did, answer="가", answer_opt=0, by="user")
    rid = issue_report.save(conn, iid, "리포트", IMG_HTML)
    fid = issue_file.save(conn, iid, "a.txt", b"abc")
    assert tracker.update(conn, iid, tags="repo:edge")                       # 팀 조건을 얻었다
    return iid, {"log": logs, "decision": [did], "report": [rid], "file": [fid]}


def _srv_count(srv, sql, *args):
    db = srv.db()
    try:
        return db.execute(sql, args).fetchone()[0]
    finally:
        db.close()


def _srv_kids(srv, new_id):
    return {t: _srv_count(srv, f"SELECT COUNT(*) FROM {t} WHERE issue_id=?", new_id)
            for t in ("issue_log", "issue_decision", "issue_report", "issue_file")}


def _load_issue_cli():
    path = os.path.join(ROOT, "bin", "issue")
    name = "issue_cli_promote_7"
    spec = importlib.util.spec_from_loader(name, importlib.machinery.SourceFileLoader(name, path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


# ── 거절 ──────────────────────────────────────────────────────────────

def test_refusal_order_before_confirm():
    """앞 세 거절(합류·번호대·팀 조건)은 확인보다 먼저다 — 카드를 낼지도 이것이 가른다(`offer`)."""
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "혼자 일", size="S", tags="repo:edge")
        args = {"confirmed": True, "src": WEB, "registry_rows": []}
        assert teampromote.refusal(conn, iid, **args) == "팀에 합류하지 않았다"
        team_fixture.joined(conn)
        assert teampromote.refusal(conn, iid, **args) == "팀 조건(팀 레포 태그·팀 프로젝트)이 없다"   # edge 는 팀 레포가 아니다
        assert not teampromote.offer(conn, iid)
        team_fixture.team_issue(conn, 150, size="S", tags="repo:edge")
        assert teampromote.refusal(conn, 150, **args) == "이미 팀 이슈다"
        conn.execute("INSERT INTO repo(key, label, github, base, enabled, team, created, updated)"
                     " VALUES('edge', 'edge', 'org/edge', 'develop', 1, 1, ?, ?)", (NOW, NOW))
        conn.commit()
        assert teampromote.refusal(conn, iid, **args) == "" and teampromote.offer(conn, iid)
    finally:
        conn.close()


def test_secretary_never_reaches_team_server(tmp_path, monkeypatch, srv):
    """조수 이슈는 그 관제소의 것이다(#20243) — 팀 저장소 태그를 달아도 팀 판정·올리기·바퀴 어디에서도 서버에 안 간다."""
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        api = team_fixture.FakeApi(monkeypatch)
        iid = tracker.create(conn, "[조수] EdgeSquare", tags="조수,repo:edge", owner="me", size="S")
        assert api.calls == []
        assert teamrange.is_team_id(conn, "issue", iid) is False
        want = "팀 조건(팀 레포 태그·팀 프로젝트)이 없다"
        assert teampromote.refusal(conn, iid, confirmed=True, src=("web", "", ""), registry_rows=None) == want
        assert teampromote.ask_refusal(conn, iid) == want
        assert teamsync.on_idea_promoted(conn, iid) is False
        assert conn.execute("SELECT COUNT(*) FROM team_pending").fetchone()[0] == 0
        assert api.calls == []
    finally:
        conn.close()


def test_refuses_without_confirm(tmp_path, monkeypatch, srv, registry):
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid, _ = _piled(conn)
        assert teampromote.refusal(conn, iid, confirmed=False, src=WEB, registry_rows=[]) == \
            "확인(confirm=1 또는 --yes)이 없다"
        monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
        with LiveConsole() as c:
            code, loc, page = c.post(f"/issues/{iid}/promote", {}, token=TOKEN)
        assert code == 400 and loc == "" and "확인(confirm=1 또는 --yes)이 없다" in page
        assert _srv_count(srv, "SELECT COUNT(*) FROM issue") == 0                     # 아무것도 보내지 않았다
        assert migrate.sealed_link(conn, iid) is None
        assert conn.execute("SELECT COUNT(*) FROM team_pending").fetchone()[0] == 0
    finally:
        conn.close()


def test_refuses_session_source(tmp_path, monkeypatch, srv):
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid, _ = _piled(conn)
        for src in (("cli", "issue", "abcd1234"), ("session", "teampromote.py:1", ""), ("web", "POST", "abcd1234")):
            assert teampromote.refusal(conn, iid, confirmed=True, src=src, registry_rows=[]) == \
                "세션은 올리지 못한다 — 사람이 확인한다"
        assert teampromote.refusal(conn, iid, confirmed=True, src=("cli", "issue", ""), registry_rows=[]) == ""
    finally:
        conn.close()


def test_live_session_does_not_refuse(tmp_path, monkeypatch, srv):
    """이슈 #20080 — 산 세션은 거절 까닭이 아니다. 올린 뒤 새 번호로 잇는다. 세션 출처 요청은 여전히 거절."""
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid, _ = _piled(conn)
        tracker.add_session(conn, iid, "t", claude_sid="sid-1", bg_id="b1")
        rows = [{"sid": "sid-1", "bg": "b1", "pid": 1, "status": "busy", "status_at": 0, "sock": ""}]
        assert teampromote.refusal(conn, iid, confirmed=True, src=WEB, registry_rows=rows) == ""
        assert teampromote.refusal(conn, iid, confirmed=True, src=WEB, registry_rows=None) == ""
        sess = ("cli", "issue", "ab12cd34")
        assert teampromote.refusal(conn, iid, confirmed=True, src=sess, registry_rows=rows).startswith("세션은 올리지 못한다")
    finally:
        conn.close()


def test_confirmed_pending_line_skips_live_wait(tmp_path, monkeypatch, srv, registry):
    """사람이 확인한 올리기 줄(`confirmed`)은 산 세션을 기다리지 않는다 — 확인 전 줄은 기다린다."""
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        srv.stop()
        iid = tracker.create(conn, "끊긴 팀 일", size="S", tags="repo:edge")
        (pend,) = conn.execute("SELECT * FROM team_pending").fetchall()
        assert pend["state"] == "wait" and pend["confirmed"] == ""
        tracker.add_session(conn, iid, "t", claude_sid="sid-1", bg_id="b1")
        rows = [{"sid": "sid-1", "bg": "b1", "pid": 1, "status": "busy", "status_at": 0, "sock": ""}]
        assert teampromote._ready(conn, iid, rows) is False
        teampromote.mark_confirmed(conn, iid, "card")
        assert teampromote._ready(conn, iid, rows) is True
        assert conn.execute("SELECT confirmed FROM team_pending").fetchone()[0] == "card"
        teampromote.mark_confirmed(conn, 999999, "card")                              # 줄이 없으면 아무것도 안 한다
        assert conn.execute("SELECT COUNT(*) FROM team_pending").fetchone()[0] == 1
    finally:
        conn.close()


def test_team_pending_confirmed_column_migrates():
    import sqlite3
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE team_pending (issue_id INTEGER PRIMARY KEY, at TEXT NOT NULL, op_id TEXT NOT NULL,"
                 " body TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'wait', new_id INTEGER,"
                 " error TEXT NOT NULL DEFAULT '')")
    teamschema.ensure_tables(conn)
    teamschema.ensure_tables(conn)                                                    # 두 번째도 오류 없다
    assert "confirmed" in [r[1] for r in conn.execute("PRAGMA table_info(team_pending)")]


# ── 미리 보기 ─────────────────────────────────────────────────────────

def test_preview_counts_and_hits(tmp_path, monkeypatch, srv):
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid, _ = _piled(conn, body="VPN 192.0.2.7 로 들어간다")
        tracker.add_log(conn, iid, "zzhost-box 에서 돌렸다")                       # 로그는 넷
        tracker.add_log(conn, iid, teamsync.GAINED_LOG, src=("sync", ""))         # 안내 줄은 보내지 않는다
        assert tracker.commit_add(conn, iid, "a" * 40, "팀 커밋", at=NOW, gh_repo="org/edge")
        assert tracker.commit_add(conn, iid, "b" * 40, "개인 커밋", at=NOW, gh_repo="me/mine")
        rules = migrate.text_rules(identity=["zzhost-box"], personal=["192.0.2.7"])
        p = teampromote.preview(conn, iid, rules=rules, customers=[])
        assert {k: v for k, v in p.items() if k != "hits"} == {
            "logs": 4, "decisions": 1, "reports": 1, "report_data_images": 2, "files": 1, "file_bytes": 3,
            "commits_send": 1, "commits_keep": 1}
        assert p["hits"] == migrate.scan_issue(conn, tracker.get(conn, iid), rules)    # 같은 꼴
        assert any(h.startswith("본문") and "personal" in h and "192.0.2.7" in h for h in p["hits"])
        assert any(h.startswith("로그 #") and "identity" in h and "zzhost-box" in h for h in p["hits"])
    finally:
        conn.close()


def test_preview_hits_customer_names(tmp_path, monkeypatch, srv):
    """spec 3.6 — 카드는 고객사 이름이 걸린 자리도 보인다(조사가 붙어도). `migrate.text_rules` 는 그대로 고객사를 안 건다."""
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid, _ = _piled(conn, body="한빛은행에서 받은 요구")
        tracker.add_log(conn, iid, "다른고객 담당과 통화")
        rules = migrate.text_rules(identity=[], personal=[])
        assert all(name != "customer" for name, _rx in rules)
        p = teampromote.preview(conn, iid, rules=rules, customers=["한빛은행", "다른고객", "없는곳"])
        assert any(h.startswith("본문") and "customer" in h and "한빛은행" in h for h in p["hits"])
        assert any(h.startswith("로그 #") and "customer" in h and "다른고객" in h for h in p["hits"])
        assert not any("없는곳" in h for h in p["hits"])

        def broken():
            raise OSError("목록 파일을 못 읽었다")
        monkeypatch.setattr(migrate, "customer_names", broken)                   # site 목록을 못 읽어도 카드는 선다
        p = teampromote.preview(conn, iid, rules=rules)
        assert p["logs"] == 4 and not any("customer" in h for h in p["hits"])
    finally:
        conn.close()


# ── 끝에서 끝 ─────────────────────────────────────────────────────────

def test_promote_end_to_end(tmp_path, monkeypatch, srv):
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid, old = _piled(conn)
        new_id = teampromote.promote(conn, iid)
        assert 101 <= new_id <= 20_000
        assert _srv_kids(srv, new_id) == {"issue_log": 3, "issue_decision": 1, "issue_report": 1, "issue_file": 1}
        assert _srv_count(srv, "SELECT COUNT(*) FROM issue_decision WHERE issue_id=? AND state='answered'"
                               " AND answer='가'", new_id) == 1
        db = srv.db()
        try:
            (data,) = db.execute("SELECT data FROM team_change WHERE entity='issue' AND op='create'"
                                 " AND entity_id=?", (str(new_id),)).fetchone()
        finally:
            db.close()
        assert json.loads(data)["promoted_from"] == iid
        row = tracker.get(conn, iid)
        assert (row["state"], row["end_kind"]) == ("done", "인계")
        assert tracker.logs(conn, iid)[0]["text"] == f"팀 이슈 #{new_id} 로 올림"
        assert migrate.sealed_link(conn, iid) == f"/issues/{new_id}"
        for kind, ids in old.items():                                             # 옛 → 새 대응표
            for oid in ids:
                assert conn.execute("SELECT new_id FROM migrate_map WHERE kind=? AND old_id=?",
                                    (kind, oid)).fetchone() is not None
        assert conn.execute("SELECT COUNT(*) FROM team_pending").fetchone()[0] == 0
    finally:
        conn.close()


def test_promote_resumes_after_break(tmp_path, monkeypatch, srv):
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid, _ = _piled(conn)
        real = teamapi.call
        stopped = []

        def stop_at_decision(method, path, **kw):
            if method == "POST" and path.endswith("/decisions") and not stopped:
                stopped.append(path)
                srv.stop()                                                        # 결정 보내기에서 서버가 멈췄다
            return real(method, path, **kw)
        monkeypatch.setattr(teamapi, "call", stop_at_decision)
        with pytest.raises(teampromote.TeamPromoteBroken):
            teampromote.promote(conn, iid)
        assert stopped
        (pend,) = conn.execute("SELECT * FROM team_pending").fetchall()
        assert pend["state"] == "promoting" and pend["new_id"]
        srv.start()
        teamsync.mark_up(conn)
        new_id = teampromote.promote(conn, iid)
        assert new_id == pend["new_id"]
        assert _srv_kids(srv, new_id) == {"issue_log": 3, "issue_decision": 1, "issue_report": 1, "issue_file": 1}
        assert _srv_count(srv, "SELECT COUNT(*) FROM issue") == 1
        assert migrate.sealed_link(conn, iid) == f"/issues/{new_id}"
    finally:
        conn.close()


def test_auto_raise_carries_later_edits(tmp_path, monkeypatch, srv, registry):
    """Review Focus 4 — 못 닿는 동안 만든 팀 이슈를 그 사이 닫았다. 돌아온 서버에 처음 본문으로 한 번 만들고 닫힘을 싣는다."""
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        srv.stop()
        iid = tracker.create(conn, "끊긴 팀 일", size="S", tags="repo:edge")
        assert iid >= migrate.PERSONAL_FIRST_ID
        (pend,) = conn.execute("SELECT * FROM team_pending").fetchall()
        assert tracker.update(conn, iid, state="done", end_kind="완료")
        srv.start()
        teamsync.mark_up(conn)
        assert teampromote.auto_pending(conn) == 1
        new_id = int(migrate.sealed_link(conn, iid).rsplit("/", 1)[1])
        db = srv.db()
        try:
            assert db.execute("SELECT state FROM issue WHERE id=?", (new_id,)).fetchone()[0] == "done"
            assert db.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == 1
            creates = db.execute("SELECT data FROM team_change WHERE entity='issue' AND op='create'").fetchall()
        finally:
            db.close()
        assert len(creates) == 1
        created = json.loads(creates[0][0])
        assert created["state"] == "open" and "promoted_from" not in created         # 처음 본문
        assert json.loads(pend["body"])["fields"]["state"] in ("", "open")
    finally:
        conn.close()


def test_auto_pending_drops_when_condition_gone(tmp_path, monkeypatch, srv, registry):
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        srv.stop()
        iid = tracker.create(conn, "끊긴 팀 일", size="S", tags="repo:edge")
        assert conn.execute("SELECT COUNT(*) FROM team_pending").fetchone()[0] == 1
        assert tracker.update(conn, iid, tags="")                                  # 사람이 태그를 뗐다
        srv.start()
        teamsync.mark_up(conn)
        assert teampromote.auto_pending(conn) == 0
        assert conn.execute("SELECT COUNT(*) FROM team_pending").fetchone()[0] == 0
        assert _srv_count(srv, "SELECT COUNT(*) FROM issue") == 0
        assert migrate.sealed_link(conn, iid) is None
    finally:
        conn.close()


def test_auto_pending_finishes_half_raised_when_condition_gone(tmp_path, monkeypatch, srv, registry):
    """판 5 결함 5 — 서버 팀 이슈가 이미 생긴(`new_id`) 줄은 팀 조건이 사라져도 지우지 않고 마저 올린다. 지우면 서버에
    고아 팀 이슈가 남고 옛 번호는 봉하지 않아 로컬에 둘이 된다."""
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid, _ = _piled(conn)
        real = teamapi.call

        def stop_at_logs(method, path, **kw):
            if method == "POST" and path.endswith("/logs"):
                return 0, {"error": "net", "message": "끊김"}, {}
            return real(method, path, **kw)
        monkeypatch.setattr(teamapi, "call", stop_at_logs)
        with pytest.raises(teampromote.TeamPromoteBroken):
            teampromote.promote(conn, iid)
        (pend,) = conn.execute("SELECT * FROM team_pending").fetchall()
        assert pend["state"] == "promoting" and pend["new_id"]                    # 서버엔 이미 생겼다
        monkeypatch.setattr(teamapi, "call", real)
        assert tracker.update(conn, iid, tags="")                                  # 그 사이 사람이 태그를 뗐다
        teamsync.mark_up(conn)
        assert teampromote.auto_pending(conn) == 1
        assert migrate.sealed_link(conn, iid) == f'/issues/{pend["new_id"]}'
        assert conn.execute("SELECT COUNT(*) FROM team_pending").fetchone()[0] == 0
        assert _srv_count(srv, "SELECT COUNT(*) FROM issue") == 1
        assert _srv_kids(srv, pend["new_id"]) == {"issue_log": 3, "issue_decision": 1, "issue_report": 1,
                                                  "issue_file": 1}
    finally:
        conn.close()


# ── 화면과 라우트 ─────────────────────────────────────────────────────

def test_detail_card_route_and_sealed_link(tmp_path, monkeypatch, srv, registry):
    conn = _console(tmp_path, monkeypatch, srv)
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    try:
        iid, _ = _piled(conn)
        with LiveConsole() as c:
            code, page = c.get(f"/issues/{iid}")
            assert code == 200 and "팀으로 올리기" in page and f"/issues/{iid}/promotecard" in page
            code, card = c.get(f"/issues/{iid}/promotecard")                      # 카드는 조각이 채운다(결함 7)
            assert code == 200 and "되돌릴 수 없다" in card
            assert "로그 3" in card and "data: 이미지 2" in card and 'name="confirm" value="1"' in card
            code, loc, _page = c.post(f"/issues/{iid}/promote", {"confirm": "1"}, token=TOKEN)
            assert code == 302
            new_id = int(loc.split("/issues/", 1)[1].split("?", 1)[0])
            assert migrate.sealed_link(conn, iid) == f"/issues/{new_id}"
            code, page = c.get(f"/issues/{iid}")
            assert code == 200 and f"팀 이슈 #{new_id}" in page and f'/issues/{new_id}"' in page
            assert 'name="confirm" value="1"' not in page and "/promotecard" not in page   # 봉한 이슈엔 카드가 없다
            assert c.get(f"/issues/{iid}/promotecard") == (200, "")
    finally:
        conn.close()


def test_detail_first_render_skips_preview(tmp_path, monkeypatch, srv):
    """판 5 결함 7 — 상세 첫 그림은 미리 보기를 셈하지 않는다(리포트 본문 읽기·`text_rules`·이슈 전체 훑기 0). 카드는
    조각 `GET /issues/<id>/promotecard` 가 채운다 — 자리에서부터 카드 제목이 서고 확인 폼은 조각에만 있다."""
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid, _ = _piled(conn)
        calls = {"text_rules": 0, "report_body": 0, "scan_issue": 0}

        def counted(name, fn):
            def wrap(*a, **k):
                calls[name] += 1
                return fn(*a, **k)
            return wrap
        monkeypatch.setattr(migrate, "text_rules", counted("text_rules", migrate.text_rules))
        monkeypatch.setattr(issue_report, "path_for", counted("report_body", issue_report.path_for))
        monkeypatch.setattr(migrate, "scan_issue", counted("scan_issue", migrate.scan_issue))
        # 리포트 행의 확인 수(#20621 결정 17)는 맨 위 한 건의 앞 64KB 만 읽는다 — 미리 보기 셈이 아니라 여기서 뺀다
        monkeypatch.setattr(issue_face, "_sumline", lambda *a: (None, None, None, False))
        with LiveConsole() as c:
            code, page = c.get(f"/issues/{iid}")
            assert code == 200
            assert calls == {"text_rules": 0, "report_body": 0, "scan_issue": 0}
            assert f"/issues/{iid}/promotecard" in page and "팀으로 올리기" in page
            assert 'name="confirm" value="1"' not in page
            code, frag = c.get(f"/issues/{iid}/promotecard?back=/issues")
        assert code == 200 and frag.startswith('<div class="card team-promote"')
        assert "로그 3" in frag and "data: 이미지 2" in frag and 'name="confirm" value="1"' in frag
        assert calls["text_rules"] == 1 and calls["report_body"] == 1 and calls["scan_issue"] == 1
    finally:
        conn.close()


def test_promote_card_caps_hits(tmp_path, monkeypatch, srv):
    """판 5 결함 7 — 걸린 자리는 50줄까지 보이고 나머지는 「외 N건」 한 줄이다(머리 알약은 모든 수)."""
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid, _ = _piled(conn)
        real = teampromote.preview
        monkeypatch.setattr(teampromote, "preview",
                            lambda c, i, **k: dict(real(c, i, rules=[], customers=[]),
                                                   hits=[f"로그 #{n}: personal 걸림{n}" for n in range(60)]))
        with LiveConsole() as c:
            code, frag = c.get(f"/issues/{iid}/promotecard")
        assert code == 200 and "걸린 자리 60" in frag
        assert frag.count("<li>") == 50 and "걸림49" in frag and "걸림50" not in frag and "외 10건" in frag
    finally:
        conn.close()


def test_promote_card_fragment_empty_when_no_card(tmp_path, monkeypatch, srv):
    """카드를 낼 이슈가 아니면(이미 봉함·팀 조건 없음) 조각은 200 빈 글 — `web/frag.js` 가 자리를 걷는다. 없는 이슈는 404."""
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid = tracker.create(conn, "혼자 일", size="S")
        with LiveConsole() as c:
            assert c.get(f"/issues/{iid}/promotecard") == (200, "")
            code, page = c.get(f"/issues/{iid}")
            assert code == 200 and "/promotecard" not in page
            assert c.get("/issues/999999/promotecard")[0] == 404
    finally:
        conn.close()


def test_detail_survives_preview_failure(tmp_path, monkeypatch, srv):
    """카드 재료(개인 값 규칙)를 못 읽어도 상세는 선다 — 상세는 미리 보기를 부르지 않고, 카드 조각이 그 자리에 까닭을
    보이고 확인 폼은 내지 않는다."""
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid, _ = _piled(conn)

        def broken(*a, **k):
            raise ValueError("personal_values 가 글 목록이 아니다")
        monkeypatch.setattr(teampromote, "preview", broken)
        with LiveConsole() as c:
            code, page = c.get(f"/issues/{iid}")
            assert code == 200 and "글 목록이 아니다" not in page
            code, card = c.get(f"/issues/{iid}/promotecard")
        assert code == 200 and "팀으로 올리기 카드를 그리지 못했다" in card and "글 목록이 아니다" in card
        assert "personal_values" in card and "싣지 않았다" not in card
        assert 'name="confirm" value="1"' not in card
    finally:
        conn.close()


def test_card_says_undeployed_when_scrub_rules_missing(tmp_path, monkeypatch, srv):
    """비밀 거름 규칙 파일이 없는 트리(배포 누락, 이슈 #20019) — 카드는 막힌 채로 배포를 가리키고, 개인 값 규칙·DB 를
    가리키지 않는다. 확인 폼도 없다."""
    import pubgate
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid, _ = _piled(conn)
        monkeypatch.setattr(pubgate, "_SCRUB", [])
        monkeypatch.setattr(pubgate, "HERE", str(tmp_path / "no-scrub"))
        with LiveConsole() as c:
            code, card = c.get(f"/issues/{iid}/promotecard")
        assert code == 200 and "팀으로 올리기 카드를 그리지 못했다" in card
        assert "비밀 거름 규칙 파일이 없다" in card and "싣지 않았다" in card
        assert "personal_values" not in card and "DB 를" not in card
        assert 'name="confirm" value="1"' not in card
    finally:
        conn.close()


def test_route_break_shows_pending_line(tmp_path, monkeypatch, srv, registry):
    """끊긴 올리기는 500 이 아니다 — 상세로 돌아가 「서버에 닿으면 이어서 올라간다」 머리 줄을 보인다."""
    conn = _console(tmp_path, monkeypatch, srv)
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    try:
        iid, _ = _piled(conn)
        real = teamapi.call

        def cut_logs(method, path, **kw):
            if method == "POST" and path.endswith("/logs"):
                return 0, {"error": "net", "message": "끊김"}, {}
            return real(method, path, **kw)
        monkeypatch.setattr(teamapi, "call", cut_logs)
        with LiveConsole() as c:
            code, loc, _page = c.post(f"/issues/{iid}/promote", {"confirm": "1"}, token=TOKEN)
            assert code == 302 and loc.split("?", 1)[0].endswith(f"/issues/{iid}")
            (pend,) = conn.execute("SELECT * FROM team_pending").fetchall()
            assert pend["state"] == "wait" and pend["new_id"]
            code, page = c.get(f"/issues/{iid}")
            assert code == 200 and "서버에 닿으면 이어서 올라간다" in page
    finally:
        conn.close()


def test_promote_now_returns_sealed_id(tmp_path, monkeypatch, srv):
    """다른 스레드가 먼저 올려 봉했으면 `promote_now` 는 None(옛 번호로 띄우기)이 아니라 그 새 번호다."""
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid, _ = _piled(conn)
        new_id = teampromote.promote(conn, iid)
        assert teampromote.promote_now(conn, iid) == new_id
    finally:
        conn.close()



# ── 올린 뒤 산 세션 잇기(이슈 #20080 작업 2) ────────────────────────────

LIVE_ROWS = [{"sid": "sid-1", "bg": "b1", "pid": 1, "status": "busy", "status_at": 0, "sock": "/x.sock"}]


def _live_promoted(tmp_path, monkeypatch, srv):
    """산 세션 b1(소켓 /x.sock)이 묶인 쌓인 이슈를 올린다 → (conn, 옛 번호, 새 번호, 소켓에 넣은 글 목록)."""
    conn = _console(tmp_path, monkeypatch, srv)
    iid, _ = _piled(conn)
    tracker.add_session(conn, iid, "t", claude_sid="sid-1", bg_id="b1", model="opus", effort="high")
    posted = []
    monkeypatch.setattr(teampromote, "_registry_quiet", lambda: [dict(r) for r in LIVE_ROWS])
    import batch
    monkeypatch.setattr(batch, "_post_live", lambda live, text: posted.append((live["sock"], text)) or False)
    return conn, iid, teampromote.promote(conn, iid), posted


def test_promote_rebinds_live_session_and_owner(tmp_path, monkeypatch, srv, registry):
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid, _ = _piled(conn)
        assert (tracker.get(conn, iid)["assignee"] or "") == ""
        tracker.add_session(conn, iid, "t", claude_sid="sid-1", bg_id="b1", model="opus", effort="high")
        customer.fix(conn, "issue", str(iid), 1)                                    # 고객 연결도 새 번호로(이슈 #20796)
        posted = []
        monkeypatch.setattr(teampromote, "_registry_quiet", lambda: [dict(r) for r in LIVE_ROWS])
        import batch
        monkeypatch.setattr(batch, "_post_live", lambda live, text: posted.append((live["sock"], text)) or False)
        new = teampromote.promote(conn, iid)
        assert [r[0] for r in conn.execute("SELECT key FROM customer_fix WHERE kind='issue'")] == [str(new)]
        rows = conn.execute("SELECT origin, bg_id, model, effort FROM issue_session WHERE issue_id=?",
                            (new,)).fetchall()
        assert [tuple(r) for r in rows] == [("promote", "b1", "opus", "high")]
        assert tracker.last_launch_session(conn, new)["bg_id"] == "b1"
        assert tracker.get(conn, new)["assignee"] == teamsync.login(conn)
        assert _srv_count(srv, "SELECT COUNT(*) FROM issue WHERE id=? AND assignee=?", new,
                          teamsync.login(conn)) == 1                                # 서버 쪽도 올린 사람
        assert len(posted) == 1 and posted[0][0] == "/x.sock"
        assert f"#{new}" in posted[0][1] and f"#{iid}" in posted[0][1] and "{wd_" not in posted[0][1]
        assert f"commit-renumber {iid} {new}" in posted[0][1]
        assert any(f"옛 #{iid} 의 세션에 새 번호를 알렸다 — b1 전했다" in r["text"] for r in tracker.logs(conn, new))
        assert _srv_count(srv, "SELECT COUNT(*) FROM issue WHERE id=?", new) == 1   # 서버에는 세션 표가 없다
        assert conn.execute("SELECT COUNT(*) FROM issue_session WHERE issue_id=?", (iid,)).fetchone()[0] == 1
    finally:
        conn.close()


def test_rebind_runs_once(tmp_path, monkeypatch, srv, registry):
    conn, iid, new, posted = _live_promoted(tmp_path, monkeypatch, srv)
    try:
        assert teampromote.promote(conn, iid) == new                                # 이미 봉했다 — 요청 없이 그 번호
        assert len(posted) == 1
        assert conn.execute("SELECT COUNT(*) FROM issue_session WHERE issue_id=?", (new,)).fetchone()[0] == 1
        assert teampromote.rebind_after_promote(conn, iid, new) == []                # 멱등
        assert conn.execute("SELECT COUNT(*) FROM issue_session WHERE issue_id=?", (new,)).fetchone()[0] == 1
    finally:
        conn.close()


def test_sessguard_live_bound_sees_promote_rows(tmp_path, monkeypatch, srv, registry):
    import batch
    import sessguard
    conn, iid, new, _posted = _live_promoted(tmp_path, monkeypatch, srv)
    try:
        assert sessguard.live_bound(conn, new, LIVE_ROWS) == [
            {"bg": "b1", "sid": "sid-1", "status": "busy", "busy": True, "cwd": "", "sock": "/x.sock", "kind": ""}]
        assert batch._decision_resume_opts(conn, new)[0]["bg_id"] == "b1"
    finally:
        conn.close()


def test_announce_live_results(tmp_path, monkeypatch, srv, registry):
    """소켓 결과 셋(전했다·승인 창·실패)과 등록부를 못 읽은 경우의 로그."""
    import batch
    conn, iid, new, _posted = _live_promoted(tmp_path, monkeypatch, srv)
    try:
        monkeypatch.setattr(batch, "_post_live", lambda live, text: True)
        assert teampromote.announce_live(conn, iid, new, LIVE_ROWS) == ["b1 승인 창에 걸렸다"]
        assert tracker.logs(conn, new)[0]["text"] == (
            f"[팀으로 올림] 옛 #{iid} 의 세션에 새 번호를 알렸다 — b1 승인 창에 걸렸다")

        def boom(live, text):
            raise OSError("연결 거부")
        monkeypatch.setattr(batch, "_post_live", boom)
        assert teampromote.announce_live(conn, iid, new, LIVE_ROWS) == ["b1 소켓 실패: 연결 거부"]
        assert tracker.logs(conn, new)[0]["text"] == (
            f"[팀으로 올림] 옛 #{iid} 의 세션에 새 번호를 알렸다 — b1 소켓 실패: 연결 거부")
        assert teampromote.announce_live(conn, iid, new, []) == []                    # 산 세션이 없으면 로그 없음
        n = len(tracker.logs(conn, new))
        assert teampromote.announce_live(conn, iid, new, None) == []
        assert tracker.logs(conn, new)[0]["text"] == (
            f"[팀으로 올림] 세션 등록부를 못 읽어 옛 #{iid} 의 세션에 새 번호를 알리지 못했다")
        assert len(tracker.logs(conn, new)) == n + 1
    finally:
        conn.close()



def test_announce_live_leaves_paths_for_the_far_pc(tmp_path, monkeypatch, srv, registry):
    """다른 PC 의 세션에는 자리표시를 채우지 않은 글을 넣는다 — 거기서 제 자리로 채운다(이슈 #20676)."""
    import batch
    conn, iid, new, _posted = _live_promoted(tmp_path, monkeypatch, srv)
    try:
        got = []
        monkeypatch.setattr(batch, "_post_live", lambda live, text: got.append(text) or False)
        teampromote.announce_live(conn, iid, new, LIVE_ROWS)
        teampromote.announce_live(conn, iid, new, [dict(LIVE_ROWS[0], pc="w1", lost="", cwd="", kind="bg")])
        assert len(got) == 2 and "{wd_bin}" not in got[0] and "{wd_bin}/commit-renumber" in got[1], got
    finally:
        conn.close()


def test_last_launch_skips_attach_sourced_promote_rows(tmp_path, monkeypatch, srv, registry):
    """붙인 세션에서 온 복사 행은 발사 옵션이 아니다 — 발사분이 없는 이슈는 새 번호에서도 {}(결정 580.6)."""
    import batch
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid, _ = _piled(conn)
        tracker.attach_session(conn, iid, "b2", {"sid": "sid-2", "started": "2026-12-05T11:00:00"})
        monkeypatch.setattr(teampromote, "_registry_quiet", lambda: [])
        new = teampromote.promote(conn, iid)
        assert [tuple(r) for r in conn.execute("SELECT origin, bg_id FROM issue_session WHERE issue_id=?",
                                               (new,))] == [("promote", "b2")]
        assert tracker.last_launch_session(conn, new) == {}
        assert batch._decision_resume_opts(conn, new) == ({}, "")
    finally:
        conn.close()


def test_last_launch_prefers_launch_sourced_promote_row(tmp_path, monkeypatch, srv, registry):
    """옛 번호에 발사분 b1(먼저)과 붙인 b2(나중)가 있으면 새 번호의 발사 옵션은 b1 에서 온 행이다."""
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid, _ = _piled(conn)
        tracker.add_session(conn, iid, "t", claude_sid="sid-1", bg_id="b1", model="opus", effort="high")
        tracker.attach_session(conn, iid, "b2", {"sid": "sid-2", "started": "2999-01-01T00:00:00"})
        monkeypatch.setattr(teampromote, "_registry_quiet", lambda: [])
        new = teampromote.promote(conn, iid)
        assert {r[0] for r in conn.execute("SELECT bg_id FROM issue_session WHERE issue_id=?", (new,))} == {"b1", "b2"}
        got = tracker.last_launch_session(conn, new)
        assert (got["bg_id"], got["origin"], got["model"], got["effort"]) == ("b1", "promote", "opus", "high")
    finally:
        conn.close()


def test_sealed_path_heals_missing_rebind(tmp_path, monkeypatch, srv, registry):
    """봉한 뒤 묶기 전에 끊겼어도 다음 `promote` 가 묶음을 메운다 — 알림은 다시 안 나간다."""
    conn, iid, new, posted = _live_promoted(tmp_path, monkeypatch, srv)
    try:
        conn.execute("DELETE FROM issue_session WHERE issue_id=?", (new,))
        conn.commit()
        assert teampromote.promote(conn, iid) == new
        assert [tuple(r) for r in conn.execute("SELECT origin, bg_id FROM issue_session WHERE issue_id=?",
                                               (new,))] == [("promote", "b1")]
        assert len(posted) == 1
    finally:
        conn.close()

def test_attach_origins_excludes_promote():
    import sessguard
    assert "promote" in tracker.ORIGINS and "promote" not in tracker.ATTACH_ORIGINS
    assert "promote" in sessguard.BOUND_ORIGINS
    assert teampromote.PROMOTE_ORIGIN == "promote"


def test_promote_carries_wait_tags(tmp_path, monkeypatch, srv, registry):
    """`wait:decision` 은 따로 옮기지 않고 만들기 본문으로 새 번호에 간다(spec 5.3-3)."""
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid, _ = _piled(conn)
        assert tracker.update(conn, iid, tags="repo:edge,wait:decision")
        new = teampromote.promote(conn, iid)
        assert "wait:decision" in tracker.get(conn, new)["tags"]
    finally:
        conn.close()


def test_promote_keeps_assignee_when_set(tmp_path, monkeypatch, srv, registry):
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid, _ = _piled(conn)
        assert tracker.update(conn, iid, assignee="bob")
        new = teampromote.promote(conn, iid)
        assert tracker.get(conn, new)["assignee"] == "bob"
    finally:
        conn.close()

# ── 다른 PC 를 기다리며 맡겨 둔 것(이슈 #20676) ─────────────────────────────────

def _parked(tmp_path, monkeypatch, srv):
    """닿지 않는 w1 의 세션에 갈 답 하나와 요청 답 하나를 맡겨 둔 쌓인 이슈 → (conn, 옛 번호, 결정, 세션에 넣은 글 목록)."""
    import batch
    import farwait
    import sessguard
    conn = _console(tmp_path, monkeypatch, srv)
    iid, ids = _piled(conn)
    did = ids["decision"][0]
    tracker.add_session(conn, iid, "t", claude_sid="sid-1", bg_id="b1", model="opus", effort="high")
    farwait.put(conn, iid, pc="w1", why="w1 이 닿지 않는다", at="2026-12-25T09:00:00", dids=[did], asks=[5001])
    posted = []
    monkeypatch.setattr(teampromote, "_registry_quiet", lambda: [])
    monkeypatch.setattr(batch, "_pc_still", lambda *a: ("", ""))
    monkeypatch.setattr(batch, "_again_ask", lambda c, i, a, at: posted.append((i, a)) or "delivered")
    monkeypatch.setattr(sessguard, "away_why", lambda pc: "")
    monkeypatch.setattr(batch, "_decision_live_session",
                        lambda c, i, only=None: {"bg": "b1", "sid": "sid-1", "sock": "/x.sock", "status": "idle"}
                        if c.execute("SELECT 1 FROM issue_session WHERE issue_id=? AND bg_id='b1'", (i,)).fetchone() else None)
    monkeypatch.setattr(batch, "_post_live", lambda live, text: posted.append((live["sock"], text)) or False)
    return conn, iid, did, posted


def test_promote_carries_what_waits_for_another_pc(tmp_path, monkeypatch, srv, registry):
    import batch
    import farwait
    conn, iid, did, posted = _parked(tmp_path, monkeypatch, srv)
    try:
        new = teampromote.promote(conn, iid)
        got = farwait.read(conn, new)
        assert list(got.dids) == [str(teampromote._mapped(conn, "decision", did))] and list(got.asks) == ["5001"]
        assert farwait.read(conn, iid) is None and tracker.WAIT_PC_TAG in tracker.get(conn, new)["tags"]
        assert teampromote.promote(conn, iid) == new and teampromote.rescan_recent(conn) == 0      # 다시 돌아도 하나다
        batch.resume_on_acct()
        batch.resume_on_acct()
        assert len(posted) == 2 and f"{new}.1 " in posted[0][1] and posted[1] == (new, 5001)
        assert tracker.WAIT_PC_TAG not in tracker.get(conn, new)["tags"]
    finally:
        conn.close()


@pytest.mark.parametrize("sent", [True, False])
def test_promote_while_a_batch_delivers_does_not_send_twice(tmp_path, monkeypatch, srv, registry, sent):
    """배치가 옛 번호로 집은 채 올렸다 — 이미 넣은 답은 다시 안 가고, 못 넣은 답은 집은 때가 지난 뒤 한 번 간다."""
    import batch
    import farwait
    conn, iid, did, posted = _parked(tmp_path, monkeypatch, srv)
    try:
        held = farwait.take(conn, iid)
        text = batch._decision_answer_text(conn, iid, 0, [did])
        new = teampromote.promote(conn, iid)
        if sent:
            conn.execute("INSERT INTO work(executor_id,kind,payload,state,created,updated) VALUES('local','chat',?,'done',?,?)",
                         (json.dumps({"text": text}), held.taken["at"], held.taken["at"]))
            conn.commit()
        farwait.done(conn, iid, dids=[did])                                       # 옛 번호는 이미 봉해졌다
        batch.resume_on_acct()
        assert posted == []                                                       # 아직 다른 배치의 것이다
        monkeypatch.setattr(farwait, "TAKE_SEC", -1)
        batch.resume_on_acct()
        batch.resume_on_acct()
        assert [p for p in posted if p[0] == "/x.sock"] == ([] if sent else [("/x.sock", batch._decision_answer_text(
            conn, new, 0, [teampromote._mapped(conn, "decision", did)]))])
    finally:
        conn.close()


def test_promote_does_not_revive_what_was_dropped_before(tmp_path, monkeypatch, srv, registry):
    """닫을 때는 표식만 떨어지고 사건이 남는다 — 다시 열어 올려도 옛 답은 안 간다."""
    import farwait
    conn, iid, _did, posted = _parked(tmp_path, monkeypatch, srv)
    try:
        tracker.update(conn, iid, state="done")
        tracker.update(conn, iid, state="open")
        new = teampromote.promote(conn, iid)
        assert farwait.read(conn, new) is None and tracker.WAIT_PC_TAG not in tracker.get(conn, new)["tags"] and posted == []
    finally:
        conn.close()


def test_rescan_carries_a_late_decision_answer(tmp_path, monkeypatch, srv, registry):
    """짝이 늦게 생긴 결정의 답은 동기화 바퀴가 마저 옮긴다."""
    import farwait
    conn, iid, did, _posted = _parked(tmp_path, monkeypatch, srv)
    try:
        real = teampromote._mapped
        with monkeypatch.context() as m:
            m.setattr(teampromote, "_mapped", lambda c, kind, old: None if kind == "decision" else real(c, kind, old))
            m.setattr(teampromote, "resend_stragglers", lambda *a: 0)
            new = teampromote.promote(conn, iid)
        assert farwait.read(conn, new).dids == {}
        teampromote.rescan_recent(conn)
        assert list(farwait.read(conn, new).dids) == [str(real(conn, "decision", did))]
    finally:
        conn.close()


# ── bin/issue promote ────────────────────────────────────────────────

def test_cli_promote_requires_yes_and_human(tmp_path, monkeypatch, srv, registry, capsys):
    cli = _load_issue_cli()
    calls = []
    monkeypatch.setattr(cli, "cli_request", lambda *a, **kw: calls.append(a) or pytest.fail("요청을 보냈다"))
    monkeypatch.setenv("WATCHDOG_TOKEN", TOKEN)
    with pytest.raises(SystemExit) as e:
        cli.main(["issue", "promote", "20001"])
    assert "--yes" in str(e.value) and calls == []                               # 요청 없이 거절

    cli = _load_issue_cli()
    conn = _console(tmp_path, monkeypatch, srv)
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    try:
        iid, _ = _piled(conn)
        with LiveConsole() as c:
            monkeypatch.setenv("WATCHDOG_OPS", c.base)
            monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "abcdef12-3456")        # 세션 셸 — 헤더에 세션이 실린다
            with pytest.raises(SystemExit) as e:
                cli.main(["issue", "promote", str(iid), "--yes"])
            assert "세션은 올리지 못한다" in str(e.value)
            assert _srv_count(srv, "SELECT COUNT(*) FROM issue") == 0 and migrate.sealed_link(conn, iid) is None
            monkeypatch.delenv("CLAUDE_CODE_SESSION_ID")                         # 사람 터미널
            cli.main(["issue", "promote", str(iid), "--yes"])
        out = capsys.readouterr().out
        link = migrate.sealed_link(conn, iid)
        assert link and f"팀 이슈 #{link.rsplit('/', 1)[1]}" in out
    finally:
        conn.close()


def test_straggler_log_reaches_new_issue(tmp_path, monkeypatch, srv):
    """올리는 동안(로그를 다 보낸 뒤) 옛 번호에 들어온 줄 — 봉한 직후 다시 훑어 새 번호로 보낸다."""
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid, _ = _piled(conn)
        real, fired = teampromote._send_child, []

        def wrapped(conn_, iid_, new_id, table, r, *, op_id):
            if table == "file" and not fired:
                fired.append(1)
                tracker.add_log(conn_, iid_, "올리는 중에 쓴 줄")
            return real(conn_, iid_, new_id, table, r, op_id=op_id)
        monkeypatch.setattr(teampromote, "_send_child", wrapped)
        new_id = teampromote.promote(conn, iid)
        assert fired
        assert any(r["text"] == "올리는 중에 쓴 줄" for r in tracker.logs(conn, new_id))
        assert _srv_count(srv, "SELECT COUNT(*) FROM issue_log WHERE issue_id=? AND text=?", new_id,
                          "올리는 중에 쓴 줄") == 1
        # 봉하기가 남긴 안내 줄은 새 번호로 가지 않는다
        assert _srv_count(srv, "SELECT COUNT(*) FROM issue_log WHERE issue_id=? AND text=?", new_id,
                          migrate.PROMOTED_LOG.format(new_id=new_id)) == 0
        assert teampromote.resend_stragglers(conn, iid, new_id) == 0              # 멱등
    finally:
        conn.close()


def _late_log(conn, iid, text):
    conn.execute("INSERT INTO issue_log(issue_id, at, text, src_kind) VALUES(?, ?, ?, 'direct')",
                 (iid, tracker._now(), text))
    conn.commit()


def test_rescan_recent_sends_late_row(tmp_path, monkeypatch, srv):
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid, _ = _piled(conn)
        new_id = teampromote.promote(conn, iid)
        _late_log(conn, iid, "늦게 들어온 줄")
        assert teampromote.rescan_recent(conn) == 1
        assert _srv_count(srv, "SELECT COUNT(*) FROM issue_log WHERE issue_id=? AND text=?", new_id,
                          "늦게 들어온 줄") == 1
        assert teampromote.rescan_recent(conn) == 0
        _late_log(conn, iid, "더 늦은 줄")
        far = "2099-01-01T00:00:00"                                               # 창(RESCAN_WINDOW_S)을 넘겼다
        assert teampromote.rescan_recent(conn, now=far) == 0
        assert teampromote.rescan_recent(conn) == 1
    finally:
        conn.close()


def test_rescan_recent_without_map_table_is_zero(tmp_path):
    import sqlite3
    c = sqlite3.connect(":memory:")
    assert teampromote.rescan_recent(c) == 0


def test_rescan_recent_swallows_broken(tmp_path, monkeypatch, srv):
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid, _ = _piled(conn)
        teampromote.promote(conn, iid)
        _late_log(conn, iid, "끊길 줄")

        def boom(*a, **k):
            raise teampromote.TeamPromoteBroken("끊김", "net")
        monkeypatch.setattr(teampromote, "_send_child", boom)
        assert teampromote.rescan_recent(conn) == 0                               # 삼키고 다음 바퀴에 맡긴다
    finally:
        conn.close()


def test_run_cycle_rescans_recent(tmp_path, monkeypatch, srv):
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid, _ = _piled(conn)
        new_id = teampromote.promote(conn, iid)
        _late_log(conn, iid, "바퀴가 보낼 줄")
        assert teamsync.run_cycle(conn) in ("ok", "stopped")
        assert _srv_count(srv, "SELECT COUNT(*) FROM issue_log WHERE issue_id=? AND text=?", new_id,
                          "바퀴가 보낼 줄") == 1
    finally:
        conn.close()


def test_straggler_break_does_not_lose_rebind_or_announce(tmp_path, monkeypatch, srv, registry):
    """봉한 뒤 늦은 기록 보내기가 끊겨도 올리기는 끝난다 — 새 번호 반환·세션 묶기·알림(fresh)이 그대로이고 늦은 줄은 바퀴가 맡는다."""
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid, _ = _piled(conn)
        tracker.add_session(conn, iid, "t", claude_sid="sid-1", bg_id="b1", model="opus", effort="high")
        posted = []
        monkeypatch.setattr(teampromote, "_registry_quiet", lambda: [dict(r) for r in LIVE_ROWS])
        import batch
        monkeypatch.setattr(batch, "_post_live", lambda live, text: posted.append((live["sock"], text)) or False)
        real, state = teampromote._send_child, {"cut": True}

        def wrapped(conn_, iid_, new_id, table, r, *, op_id):
            if table == "file" and "injected" not in state:
                state["injected"] = tracker.add_log(conn_, iid_, "올리는 중에 쓴 줄")
            if state["cut"] and table == "log" and r["id"] == state.get("injected"):
                raise teampromote.TeamPromoteBroken("끊김", "net")
            return real(conn_, iid_, new_id, table, r, op_id=op_id)
        monkeypatch.setattr(teampromote, "_send_child", wrapped)
        new = teampromote.promote(conn, iid)                                       # 올리지 못했다는 예외 없이
        assert new >= 101 and migrate.sealed_link(conn, iid) == f"/issues/{new}"
        assert [r["bg_id"] for r in conn.execute("SELECT bg_id FROM issue_session WHERE issue_id=?", (new,))] == ["b1"]
        assert len(posted) == 1 and f"#{new}" in posted[0][1]                      # fresh — 알렸다
        assert conn.execute("SELECT COUNT(*) FROM team_pending").fetchone()[0] == 0
        state["cut"] = False
        assert teampromote.rescan_recent(conn) == 1                                # 다음 바퀴가 보낸다
        assert _srv_count(srv, "SELECT COUNT(*) FROM issue_log WHERE issue_id=? AND text=?", new,
                          "올리는 중에 쓴 줄") == 1
    finally:
        conn.close()


# ── 세션이 올리기 결정을 올리고 사람 답이 확인이 된다(이슈 #20080 작업 5) ─────────

SESS_HDRS = {"X-Watchdog-Src": "cli:issue-promote-ask", "X-Watchdog-Session": "ab12cd34",
             "Content-Type": "application/x-www-form-urlencoded"}


def test_ask_text_and_refusals(tmp_path, monkeypatch, srv):
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid, _ = _piled(conn)
        text, why = teampromote.ask_text(conn, iid)
        assert why == "" and text.startswith(tracker.DECISION_PREFIX)
        for part in ("팀으로 올리기", "되돌릴 수 없다", "(권장", "기본값(답 없으면): 없음"):
            assert part in text
        lone = tracker.create(conn, "팀 조건 없는 일", size="S", tags="")
        text2, why2 = teampromote.ask_text(conn, lone)
        assert text2 == "" and "팀 조건" in why2
        did = tracker.add_decision(conn, iid, title=teampromote.ASK_TITLE, body="", options=["가", "나"])
        teampromote.record_ask(conn, did, iid)
        assert teampromote.is_ask(conn, did) and not teampromote.is_ask(conn, did + 999)
        seq = tracker.get_decision(conn, did)["seq"]
        text3, why3 = teampromote.ask_text(conn, iid)
        assert text3 == "" and why3 == f"올리기 결정 {iid}.{seq} 가 답을 기다린다"
    finally:
        conn.close()


def test_is_ask_without_table():
    conn = tracker.connect()
    try:
        assert teampromote.is_ask(conn, 1) is False
    finally:
        conn.close()


def _ask_setup(tmp_path, monkeypatch, srv, *, asking=True):
    """산 세션 b1 이 묶인 쌓인 이슈 + 소켓·재개 기록기 → (conn, 옛 번호, 사건 목록). `asking` 이면 묻지 않고 올리기를
    끈다(이슈 #20092 — 결정 길을 재는 시험)."""
    import batch
    conn = _console(tmp_path, monkeypatch, srv)
    if asking:
        _auto_setting(tmp_path, "false")
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    iid, _ = _piled(conn)
    tracker.add_session(conn, iid, "t", claude_sid="sid-1", bg_id="b1", model="opus", effort="high")
    events = []
    monkeypatch.setattr(teampromote, "_registry_quiet", lambda: [dict(r) for r in LIVE_ROWS])
    monkeypatch.setattr(batch, "_post_live", lambda live, text: events.append(("post", text)) or False)
    monkeypatch.setattr(batch, "resume_on_decision",
                        lambda conn_, iid_, **kw: events.append(("resume", iid_, list(kw.get("dids") or ())))
                        or ("", ""))
    return conn, iid, events


def _ask(c, iid):
    body = urllib.parse.urlencode({"token": TOKEN}).encode()
    return c.request("POST", f"/issues/{iid}/promote-ask", headers=SESS_HDRS, body=body)


def _ask_did(conn, iid):
    (did,) = [r[0] for r in conn.execute("SELECT did FROM promote_ask WHERE issue_id=?", (iid,))]
    return did


def test_human_answer_promotes_and_resumes_on_new(tmp_path, monkeypatch, srv, registry):
    conn, iid, events = _ask_setup(tmp_path, monkeypatch, srv)
    try:
        before = len(tracker.unanswered_decisions(conn, iid))
        with LiveConsole() as c:
            code, _h, page = _ask(c, iid)
            assert code == 200 and page.startswith(f"asked #{iid}.")
            assert len(tracker.unanswered_decisions(conn, iid)) == before + 1
            did = _ask_did(conn, iid)
            row = tracker.get_decision(conn, did)
            assert row["title"] == teampromote.ASK_TITLE and row["default_opt"] is None
            code, _h, page = _ask(c, iid)                                             # 두 번째는 답을 기다린다
            assert code == 400 and "답을 기다린다" in page
            code, loc, _p = c.post(f"/decisions/{did}/answer", {"opt": "1", "back": "issue"}, token=TOKEN)
            assert code == 302
        new = teampromote._sealed_id(conn, iid)
        assert new is not None and new != iid and tracker.get(conn, new) is not None
        assert loc.split("?", 1)[0].endswith(f"/issues/{new}")                          # 새 이슈 상세로 돌아간다
        resumes = [e for e in events if e[0] == "resume"]
        assert [e[1] for e in resumes] == [new]                                        # 재개는 새 번호로
        assert resumes[0][2] == [teampromote._mapped(conn, "decision", did)]           # 새 번호의 결정 번호
        posts = [i for i, e in enumerate(events) if e[0] == "post"]
        assert posts and posts[0] < events.index(resumes[0])                           # 새 번호 알림이 먼저
        assert f"#{new}" in events[posts[0]][1]
    finally:
        conn.close()


def test_session_answer_does_not_promote(tmp_path, monkeypatch, srv, registry):
    conn, iid, events = _ask_setup(tmp_path, monkeypatch, srv)
    try:
        with LiveConsole() as c:
            assert _ask(c, iid)[0] == 200
            did = _ask_did(conn, iid)
            body = urllib.parse.urlencode({"token": TOKEN, "opt": "1"}).encode()
            hdrs = dict(SESS_HDRS, **{"X-Watchdog-Src": "cli:issue-answer"})
            code, _h, _p = c.request("POST", f"/decisions/{did}/answer", headers=hdrs, body=body)
            assert code == 302
        assert teampromote._sealed_id(conn, iid) is None
        seq = tracker.get_decision(conn, did)["seq"]
        assert any(r["text"] == f"[팀으로 올리기] 결정 {iid}.{seq} 는 사람이 화면에서 고른 답이 아니라 올리지 않았다"
                   for r in tracker.logs(conn, iid))
        assert [e[1] for e in events if e[0] == "resume"] == [iid]
    finally:
        conn.close()


@pytest.mark.parametrize("moved", [True, False])
def test_direction_and_approvals_follow_the_promotion(tmp_path, monkeypatch, srv, registry, moved):
    """방향과 승인(이슈 #20611)이 새 번호로 간다 — 방향은 새 행이 생기는 순간 이미 있다(뒤의 옮기기가 깨져도 막이가 선다)."""
    import decisions
    import launchmode
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid, _ = _piled(conn)
        conn.execute("UPDATE issue SET launch_mode='review' WHERE id=?", (iid,))
        text, hints = decisions.compose_approve("merge", bg=["목록이 두 벌로 뜨던 것을 고쳤다"], goal="목록을 한 벌로 만든다")
        assert hints == []
        done = launchmode.ask(conn, iid, text, kind="merge", repo="edge", branch="a")
        tracker.answer_decision(conn, done, answer="승인한다", answer_opt=1, by="user")
        conn.execute("INSERT INTO launch_ok(issue_id, kind, repo, branch, did, tip, at) VALUES(?, 'merge', 'edge', 'a', ?, '', ?)",
                     (iid, done, tracker._now()))
        conn.commit()
        waits = launchmode.ask(conn, iid, text, kind="merge", repo="edge", branch="b")
        if not moved:
            monkeypatch.setattr(teampromote, "_move_launch", lambda *a: None)
        new = teampromote.promote(conn, iid)
        assert tracker.get(conn, new)["launch_mode"] == "review"
        assert launchmode.refusal(conn, new, "edge", "b")
        if not moved:
            assert launchmode.refusal(conn, new, "edge", "a")
            return
        assert launchmode.refusal(conn, new, "edge", "a") == ""
        new_done, new_waits = (teampromote._mapped(conn, "decision", d) for d in (done, waits))
        assert [tuple(r) for r in conn.execute("SELECT issue_id, did FROM launch_ok")] == [(new, new_done)]
        assert sorted(tuple(r) for r in conn.execute("SELECT issue_id, did FROM launch_ask")) == sorted(
            [(new, new_done), (new, new_waits)])
        card = tracker.get_decision(conn, new_waits)
        assert card["state"] == "open" and len(tracker.decision_options(card)) == 2 and "저장소의 b 브랜치" in card["body"]
    finally:
        conn.close()


def test_hold_survives_promote(tmp_path, monkeypatch, srv, registry):
    """폰 알림에서 누른 답을 들고 있는 사이 이슈가 팀으로 올라간다 — 든 행이 새 번호로 가고 새 행에 저장한다(이슈 #20790)."""
    import batch
    import phoneanswer
    monkeypatch.setattr(batch, "resume_on_decision", lambda conn, iid, **kw: ("", ""))
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid, _ = _piled(conn)
        did = tracker.add_decision(conn, iid, title="어디에 둘까", body="", options=["가", "나"])
        due = time.time() + 100
        conn.execute("INSERT INTO app_answer(did, phone_id, opt, once, due, state, created) VALUES(?, 1, 2, 'once-0001', ?, 'hold', ?)",
                     (did, due, tracker._now()))
        conn.commit()
        new = teampromote.promote(conn, iid)
        to = teampromote._mapped(conn, "decision", did)
        assert to != did and tracker.get_decision(conn, to)["issue_id"] == new
        assert [r[0] for r in conn.execute("SELECT did FROM app_answer")] == [to]
        assert phoneanswer.waiting(conn, to) is True
        assert phoneanswer.flush(now=due + 1) == 1
        got = tracker.get_decision(conn, to)
        assert (got["state"], got["answer_opt"]) == ("answered", 2)
    finally:
        conn.close()


def test_answer_other_option_does_not_promote(tmp_path, monkeypatch, srv, registry):
    conn, iid, events = _ask_setup(tmp_path, monkeypatch, srv)
    try:
        with LiveConsole() as c:
            assert _ask(c, iid)[0] == 200
            did = _ask_did(conn, iid)
            assert c.post(f"/decisions/{did}/answer", {"opt": "2"}, token=TOKEN)[0] == 302
        assert teampromote._sealed_id(conn, iid) is None
        assert not any(r["text"].startswith("[팀으로 올리기]") for r in tracker.logs(conn, iid))
        assert [e[1] for e in events if e[0] == "resume"] == [iid]
    finally:
        conn.close()


def test_answer_break_marks_confirmed(tmp_path, monkeypatch, srv, registry):
    conn, iid, events = _ask_setup(tmp_path, monkeypatch, srv)

    def cut(*a, **kw):
        raise teampromote.TeamPromoteBroken("x", "net")
    try:
        with LiveConsole() as c:
            assert _ask(c, iid)[0] == 200
            did = _ask_did(conn, iid)
            monkeypatch.setattr(teampromote, "_send_create", cut)
            assert c.post(f"/decisions/{did}/answer", {"opt": "1"}, token=TOKEN)[0] == 302
        (pend,) = conn.execute("SELECT * FROM team_pending").fetchall()
        assert pend["confirmed"] == f"decision:{did}" and pend["state"] == "wait"
        assert [e[1] for e in events if e[0] == "post"] == [teampromote.WAIT_NOTE]
        assert teampromote._sealed_id(conn, iid) is None
        assert [e[1] for e in events if e[0] == "resume"] == [iid]
    finally:
        conn.close()


def test_answer_held_sends_held_note(tmp_path, monkeypatch, srv, registry):
    conn, iid, events = _ask_setup(tmp_path, monkeypatch, srv)

    def refuse(*a, **kw):
        raise teampromote.TeamPromoteBroken("서버가 거절했다", "http")
    try:
        with LiveConsole() as c:
            assert _ask(c, iid)[0] == 200
            did = _ask_did(conn, iid)
            monkeypatch.setattr(teampromote, "_send_create", refuse)
            assert c.post(f"/decisions/{did}/answer", {"opt": "1"}, token=TOKEN)[0] == 302
        assert conn.execute("SELECT state FROM team_pending").fetchone()[0] == "held"
        assert [e[1] for e in events if e[0] == "post"] == [
            teampromote.HELD_NOTE_FMT.format(why="서버가 거절했다")]
    finally:
        conn.close()


def test_bulk_human_answer_promotes(tmp_path, monkeypatch, srv, registry):
    """여러 건 답(`handle_answers`)도 같은 요청 출처를 읽는다 — 사람 화면 답이면 올리고 새 번호로 재개한다."""
    conn, iid, events = _ask_setup(tmp_path, monkeypatch, srv)
    try:
        with LiveConsole() as c:
            assert _ask(c, iid)[0] == 200
            did = _ask_did(conn, iid)
            code, loc, _p = c.post(f"/issues/{iid}/decisions/answers", {"d": str(did), f"d{did}_opt": "1"},
                                   token=TOKEN)
            assert code == 303
        new = teampromote._sealed_id(conn, iid)
        assert new is not None
        new_did = teampromote._mapped(conn, "decision", did)
        assert new_did is not None and tracker.get_decision(conn, new_did)["issue_id"] == new
        # 재개는 새 번호의 결정 번호로 — 산 세션이 새 번호에서 답을 읽는다
        assert [(e[1], e[2]) for e in events if e[0] == "resume"] == [(new, [new_did])]
        assert loc.split("?", 1)[0].endswith(f"/issues/{new}")                          # 새 이슈로 돌아간다
    finally:
        conn.close()


def test_bulk_answers_after_ask_reach_team_copy(tmp_path, monkeypatch, srv, registry):
    """올리기 결정 뒤에 함께 보낸 다른 답도 새 팀 이슈 사본에 답으로 실린다 — 모두 저장한 뒤 한 번 올린다."""
    conn, iid, events = _ask_setup(tmp_path, monkeypatch, srv)
    try:
        other = tracker.add_decision(conn, iid, title="다른 것", body="", options=["가", "나"])
        with LiveConsole() as c:
            assert _ask(c, iid)[0] == 200
            did = _ask_did(conn, iid)
            body = urllib.parse.urlencode({"token": TOKEN, "d": [str(did), str(other)], f"d{did}_opt": "1",
                                           f"d{other}_opt": "2"}, doseq=True).encode()
            code, _h, page = c.request("POST", f"/issues/{iid}/decisions/answers", body=body,
                                       headers={"Content-Type": "application/x-www-form-urlencoded",
                                                "Accept": "application/json"})
            assert code == 200
        new = teampromote._sealed_id(conn, iid)
        assert new is not None
        obj = json.loads(page)
        assert obj["ok"] == [did, other] and obj["open_left"] == len(tracker.unanswered_decisions(conn, new))
        assert _srv_count(srv, "SELECT COUNT(*) FROM issue_decision WHERE issue_id=? AND title=? AND state='answered'",
                          new, "다른 것") == 1
        new_other = teampromote._mapped(conn, "decision", other)
        assert [sorted(e[2]) for e in events if e[0] == "resume"] == [
            sorted([teampromote._mapped(conn, "decision", did), new_other])]
    finally:
        conn.close()


def test_answer_unexpected_failure_logs_and_holds(tmp_path, monkeypatch, srv, registry):
    """올리기가 끊김이 아닌 뜻밖의 예외로 멈추면 옛 번호 로그 한 줄과 산 세션에 막힘 글 한 통 — 확인 표시는 남기지 않는다."""
    conn, iid, events = _ask_setup(tmp_path, monkeypatch, srv)

    def boom(*a, **kw):
        raise RuntimeError("뜻밖")
    try:
        with LiveConsole() as c:
            assert _ask(c, iid)[0] == 200
            did = _ask_did(conn, iid)
            monkeypatch.setattr(teampromote, "_send_create", boom)
            assert c.post(f"/decisions/{did}/answer", {"opt": "1"}, token=TOKEN)[0] == 302
        line = "[팀으로 올리기] 올리기가 멈췄다 — 뜻밖. 이슈 화면 카드에서 다시 올린다"
        assert [r["text"] for r in tracker.logs(conn, iid)].count(line) == 1
        assert [e[1] for e in events if e[0] == "post"] == [teampromote.HELD_NOTE_FMT.format(why="뜻밖")]
        assert tracker.get_decision(conn, did)["state"] == "answered"
        assert teampromote._sealed_id(conn, iid) is None
        assert conn.execute("SELECT confirmed FROM team_pending").fetchone()[0] == ""
        assert [e[1] for e in events if e[0] == "resume"] == [iid]
    finally:
        conn.close()


def _load_cli(name):
    path = os.path.join(ROOT, "bin", name)
    mod_name = name.replace("-", "_") + "_cli_t"
    spec = importlib.util.spec_from_loader(mod_name, importlib.machinery.SourceFileLoader(mod_name, path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_cli_promote_ask_prints_and_refuses(tmp_path, monkeypatch, srv, registry, capsys):
    cli = _load_cli("issue-promote-ask")
    assert cli.main(["issue-promote-ask", "--help"]) == 0 and "issue-promote-ask" in capsys.readouterr().out
    conn = _console(tmp_path, monkeypatch, srv)
    _auto_setting(tmp_path, "false")
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.setenv("WATCHDOG_TOKEN", TOKEN)
    try:
        iid, _ = _piled(conn)
        with LiveConsole() as c:
            monkeypatch.setenv("WATCHDOG_OPS", c.base)
            monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "ab12cd34-5678")            # 세션 셸이 부른다
            assert cli.main(["issue-promote-ask", str(iid)]) == 0
            assert capsys.readouterr().out.startswith(f"asked #{iid}.")
            assert cli.main(["issue-promote-ask", str(iid)]) == 1
            err = capsys.readouterr().err
            assert err.startswith("올리기 결정을 올리지 않았다 400:") and "답을 기다린다" in err
        assert teampromote.is_ask(conn, _ask_did(conn, iid))
    finally:
        conn.close()


def test_accept_proposals_is_not_confirmation(tmp_path, monkeypatch, srv, registry):
    """「제안대로 n건 보내기」는 한 건씩 고른 답이 아니다 — 올리기 결정은 답으로 소비하지 않고 열린 채 둔다(이슈 #20302,
    예전에는 답으로 닫고 「사람이 고른 답이 아니라」 로그만 남겨 머지 등록이 막힌 채 다시 물었다)."""
    conn, iid, events = _ask_setup(tmp_path, monkeypatch, srv)
    try:
        with LiveConsole() as c:
            assert _ask(c, iid)[0] == 200
            did = _ask_did(conn, iid)
            code, _loc, _p = c.post(f"/issues/{iid}/decisions/accept-proposals", {"d": f"{did}:1"}, token=TOKEN)
            assert code == 303
        assert tracker.get_decision(conn, did)["state"] == "open"
        assert teampromote._sealed_id(conn, iid) is None
        assert not any(r["text"].startswith(("[모두 제안대로]", "[팀으로 올리기]")) for r in tracker.logs(conn, iid))
    finally:
        conn.close()


# ── 옛 번호 접두 커밋과 머지 등록 문턱(이슈 #20080 작업 6) ─────────────────

def _repo_with_stale(tmp_path, old):
    """main 에 기준 커밋, 브랜치 w 에 `[#old]` 접두 커밋 둘 → 저장소 경로."""
    import subprocess
    repo = tmp_path / "stalerepo"
    repo.mkdir()

    def g(*a):
        subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, check=True)
    g("init", "-q", "-b", "main")
    g("config", "user.email", "t@t")
    g("config", "user.name", "t")
    for name, branch, msg in (("a", "main", "기준"), ("b", "w", f"[#{old}] 하나"), ("c", "w", f"[#{old}] 둘")):
        if name == "b":
            g("checkout", "-q", "-b", branch)
        (repo / name).write_text(name)
        g("add", name)
        g("commit", "-q", "-m", msg)
    return repo


def test_promoted_from(tmp_path, monkeypatch, srv):
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid, _ = _piled(conn)
        assert teampromote.promoted_from(conn, 150) is None                        # 올려서 생긴 이슈가 아니다
        new_id = teampromote.promote(conn, iid)
        assert teampromote.promoted_from(conn, new_id) == iid
        assert teampromote.promoted_from(conn, iid) is None
    finally:
        conn.close()


def test_merge_request_refuses_old_prefix(tmp_path, monkeypatch, srv):
    """올린 이슈의 팀 레포 브랜치에 옛 접두 커밋이 남았으면 머지 등록은 400 — `commit-renumber` 로 고친 뒤에는 통과."""
    import commitfix
    import config
    import merge_predict
    import merge_queue
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid, _ = _piled(conn)
        new_id = teampromote.promote(conn, iid)
        repo = _repo_with_stale(tmp_path, iid)
        spec = {"path": str(repo), "base": "main", "label": "edge"}
        monkeypatch.setattr(config, "merge_repo", lambda key, **kw: dict(spec) if key == "edge" else None)
        monkeypatch.setattr(merge_predict, "for_request",
                            lambda conn_, repo_, spec_, branch, head="": (head, {"status": "clean"}))
        monkeypatch.setattr(tracker, "merge_req_create", lambda *a, **k: 4242)
        code, text = merge_queue.handle_request_api(new_id, "w", "초록", repo="edge")
        assert code == 400
        assert f"commit-renumber {iid} {new_id}" in text and "2건" in text
        assert commitfix.renumber(str(repo), "main", iid, new_id) == 2
        code, text = merge_queue.handle_request_api(new_id, "w", "초록", repo="edge")
        assert code != 400 and "commit-renumber" not in text                         # 옛 접두 거절은 사라졌다
    finally:
        conn.close()


def test_merge_request_old_prefix_check_skips_non_promoted(tmp_path, monkeypatch, srv):
    """올려서 생긴 이슈가 아니면(옛 번호를 모르면) 커밋을 읽지도 않는다."""
    import commitfix
    import merge_queue
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        team_fixture.team_issue(conn, 150, size="S", tags="repo:edge")
        monkeypatch.setattr(commitfix, "stale_commits", lambda *a: pytest.fail("읽으면 안 된다"))
        assert merge_queue._stale_prefix_refusal(conn, 150, "edge", "/x", {"base": "main"}, "w") == ""
    finally:
        conn.close()


def test_merge_refusal_text_points_to_promote_ask():
    """개인 번호 머지 거절 글 — 세션은 `issue-promote-ask`, 사람은 이슈 화면 카드."""
    conn = tracker.connect()
    try:
        team_fixture.joined(conn)
        conn.execute("INSERT INTO repo(key, label, github, base, enabled, team, created, updated)"
                     " VALUES('edge', 'edge', 'org/edge', 'develop', 1, 1, ?, ?)", (NOW, NOW))
        conn.commit()
        iid = tracker.create(conn, "개인", size="S")
        why = teamsync.merge_refusal(conn, iid, "edge")
        assert f"issue-promote-ask {iid}" in why and "「팀으로 올리기」 카드" in why
    finally:
        conn.close()


def test_promoted_from_ignores_same_number_seal_rows(tmp_path, monkeypatch, srv):
    """#1165 팀 콘솔 옮기기가 쓰는 같은 번호 봉함 행(`old_id == new_id`)은 올린 이슈가 아니다 — `commit-renumber N N` 로 영영 막힌다."""
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        conn.execute(migrate.MAP_SCHEMA)
        conn.execute("INSERT INTO migrate_map(kind, old_id, new_id, at) VALUES(?, 150, 150, ?)", (migrate.SEAL_KIND, NOW))
        conn.commit()
        assert teampromote.promoted_from(conn, 150) is None
    finally:
        conn.close()


def test_stale_prefix_check_skips_before_loading_team_modules(tmp_path, monkeypatch):
    """합류하지 않은 콘솔은 팀 모듈을 싣지도 git 을 읽지도 않는다."""
    import commitfix
    import merge_queue
    conn = tracker.connect()
    try:
        monkeypatch.setattr(teampromote, "promoted_from", lambda *a: pytest.fail("읽으면 안 된다"))
        monkeypatch.setattr(commitfix, "stale_commits", lambda *a: pytest.fail("읽으면 안 된다"))
        assert merge_queue._stale_prefix_refusal(conn, 150, "edge", "/x", {"base": "main"}, "w") == ""
    finally:
        conn.close()


# ── 이미 합류한 콘솔의 옛 `team_pending`(이슈 #20080 마무리 리뷰 CRITICAL) ─────────

# 이슈 #20080 앞의 정의(8e9c95c:teamschema.py) — `confirmed` 칸이 없다
OLD_PENDING_SQL = ("CREATE TABLE team_pending ("
                   " issue_id INTEGER PRIMARY KEY, at TEXT NOT NULL, op_id TEXT NOT NULL, body TEXT NOT NULL,"
                   " state TEXT NOT NULL DEFAULT 'wait', new_id INTEGER, error TEXT NOT NULL DEFAULT '')")


def _old_pending(conn):
    """`team_pending` 을 옛 정의로 다시 세운다 — `join` 을 이 판 앞에 마친 콘솔(합류는 다시 돌지 않는다)."""
    conn.execute("DROP TABLE team_pending")
    conn.execute(OLD_PENDING_SQL)
    conn.commit()


def test_joined_console_gets_confirmed_column_on_connect(tmp_path, monkeypatch, srv, registry):
    """합류를 다시 돌지 않아도 다음 접속이 `confirmed` 칸을 더한다 — 바퀴의 `auto_pending`·카드의 `mark_confirmed`·
    `promote_now` 가 `no such column` 으로 죽지 않는다."""
    conn = _console(tmp_path, monkeypatch, srv)
    iid, _ = _piled(conn)
    _old_pending(conn)
    conn.execute("INSERT INTO team_pending(issue_id, at, op_id, body) VALUES(?, ?, 'op', '{}')", (iid, NOW))
    conn.commit()
    conn.close()
    conn = tracker.connect()
    try:
        monkeypatch.setattr(teampromote, "_promote_pending", lambda conn_, iid_: None)
        assert teampromote.auto_pending(conn) == 0
        assert teampromote.promote_now(conn, iid) is None
        teampromote.mark_confirmed(conn, iid, "card")
        assert teampromote._ready(conn, iid, []) is True
        cols = [r[1] for r in conn.execute("PRAGMA table_info(team_pending)")]
        assert "confirmed" in cols
        assert conn.execute("SELECT confirmed FROM team_pending WHERE issue_id=?", (iid,)).fetchone()[0] == "card"
    finally:
        conn.close()


def test_unjoined_console_connect_skips_confirmed_column():
    """합류 안 한 콘솔은 `team_pending` 이 없다 — 접속이 그 표를 만들지도 죽지도 않는다."""
    conn = tracker.connect()
    try:
        teamschema.ensure_confirmed(conn)
        assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='team_pending'").fetchone()[0] == 0
    finally:
        conn.close()


# ── 새 번호의 재발사가 사람이 고른 권한 확인 생략을 잇는다(이슈 #20080 마무리 리뷰 IMPORTANT) ─────────

OFF_PERMS, ON_PERMS = {"launch.skip_perms": False}, {"launch.skip_perms": True}


def test_decision_relaunch_on_new_keeps_bypass(tmp_path, monkeypatch, srv, registry):
    """옛 번호에서 권한 확인 생략(skip_perms=1)으로 띄운 세션 — 올린 뒤 새 번호의 결정 답 재발사도 1 이다(spec 목표 4)."""
    import batch
    import issues
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid, _ = _piled(conn)
        tracker.add_session(conn, iid, "t", claude_sid="sid-1", bg_id="b1", model="opus", effort="high", skip_perms=1)
        monkeypatch.setattr(teampromote, "_registry_quiet", lambda: [])
        new = teampromote.promote(conn, iid)
        row, _src = batch._decision_resume_opts(conn, new)
        assert (row["origin"], row["bg_id"], row["skip_perms"]) == ("promote", "b1", 1)
        assert issues._inherited_skip_perms(row, OFF_PERMS, conn) == 1
    finally:
        conn.close()


def test_attach_copied_promote_row_is_not_launch_options(tmp_path, monkeypatch, srv, registry):
    """다른 이슈 A 에서 띄워 개인 이슈 B 에 붙인 세션 — B 를 올린 새 번호의 복사 행은 발사분이 아니다(A 의 발사 행이 있어도)."""
    import issues
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        a = tracker.create(conn, "띄운 곳", size="S")
        tracker.add_session(conn, a, "t", claude_sid="sid-1", bg_id="b1", model="opus", effort="high", skip_perms=1)
        b, _ = _piled(conn)
        tracker.attach_session(conn, b, "b1", {"sid": "sid-1", "started": "2026-12-05T11:00:00"})
        monkeypatch.setattr(teampromote, "_registry_quiet", lambda: [])
        new = teampromote.promote(conn, b)
        assert [tuple(r) for r in conn.execute("SELECT origin, bg_id FROM issue_session WHERE issue_id=?",
                                               (new,))] == [("promote", "b1")]
        assert tracker.last_launch_session(conn, new) == {}
        copied = tracker.sessions_for(conn, new)[0]
        assert issues._inherited_skip_perms(copied, ON_PERMS, conn) == 1           # 복사 행 값(0)이 아니라 설정
        assert issues._inherited_skip_perms(copied, OFF_PERMS, conn) == 0
    finally:
        conn.close()


def test_last_launch_promote_row_without_map_table():
    """대응표(`migrate_map`)가 없는 DB 의 promote 행 — 발사분으로 치지 않고 죽지도 않는다."""
    import issues
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "혼자 일", size="S")
        tracker.add_session(conn, iid, "t", bg_id="b1", skip_perms=1)
        conn.execute("UPDATE issue_session SET origin='promote' WHERE issue_id=?", (iid,))
        conn.commit()
        assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='migrate_map'").fetchone()[0] == 0
        assert tracker.last_launch_session(conn, iid) == {}
        row = tracker.sessions_for(conn, iid)[0]
        assert issues._inherited_skip_perms(row, OFF_PERMS, conn) == 0
    finally:
        conn.close()


def test_auto_pending_held_confirmed_line_tells_live_session(tmp_path, monkeypatch, srv, registry):
    """확인한 줄이 동기화 바퀴에서 `held` 로 굳으면 산 세션에도 막혔다고 한 번 알린다(spec 5.2) — 다음 바퀴는 다시 안 알린다."""
    conn, iid, events = _ask_setup(tmp_path, monkeypatch, srv)

    def cut(*a, **kw):
        raise teampromote.TeamPromoteBroken("x", "net")

    def refuse(*a, **kw):
        raise teampromote.TeamPromoteBroken("서버가 거절했다", "http")

    def posts():
        return [e[1] for e in events if e[0] == "post"]
    try:
        with LiveConsole() as c:
            assert _ask(c, iid)[0] == 200
            did = _ask_did(conn, iid)
            monkeypatch.setattr(teampromote, "_send_create", cut)
            assert c.post(f"/decisions/{did}/answer", {"opt": "1"}, token=TOKEN)[0] == 302
        assert posts() == [teampromote.WAIT_NOTE]
        monkeypatch.setattr(teampromote, "_send_create", refuse)
        teamsync.mark_up(conn)
        assert teampromote.auto_pending(conn) == 0
        assert conn.execute("SELECT state FROM team_pending").fetchone()[0] == "held"
        held = teampromote.HELD_NOTE_FMT.format(why="서버가 거절했다")
        assert posts() == [teampromote.WAIT_NOTE, held]
        teamsync.mark_up(conn)
        teampromote.auto_pending(conn)
        assert posts() == [teampromote.WAIT_NOTE, held]
    finally:
        conn.close()


# ── 세션이 묻지 않고 올린다(이슈 #20092) ─────────────────────────────

def _auto_setting(tmp_path, value):
    """콘솔 site.toml 의 `[team]` 절에 `promote_without_asking` 을 적는다(`console_site` 가 쓴 마지막 절이 `[team]` 이다)."""
    import sitecfg
    site = tmp_path / "console-site.toml"
    with open(site, "a", encoding="utf-8") as f:
        f.write(f"promote_without_asking = {value}\n")
    sitecfg.reset_for_tests()


def test_session_promotes_without_asking_by_default(tmp_path, monkeypatch, srv, registry):
    """설정을 안 적은 콘솔(기본 켬) — 세션의 `promote-ask` 가 결정 없이 곧바로 올리고 새 번호와 다음 명령을 낸다."""
    conn, iid, events = _ask_setup(tmp_path, monkeypatch, srv, asking=False)
    try:
        before = len(tracker.unanswered_decisions(conn, iid))
        with LiveConsole() as c:
            code, _h, page = _ask(c, iid)
        new = teampromote._sealed_id(conn, iid)
        assert code == 200 and new is not None and new != iid, page
        assert page.startswith(f"promoted #{iid} → #{new}"), page
        assert f"commit-renumber {iid} {new}" in page and f"merge-request {new} " in page and "{wd_" not in page
        assert len(tracker.unanswered_decisions(conn, iid)) == before                  # 결정은 서지 않았다
        assert teampromote._open_ask(conn, iid) == ""                                     # 올리기 결정도 없다
        texts = [r["text"] for r in tracker.logs(conn, new)]
        assert any(t.startswith("[팀으로 올리기] 묻지 않고 올린다") for t in texts), texts   # 새 번호에 기록이 간다
        posts = [e for e in events if e[0] == "post"]
        assert posts and f"#{new}" in posts[0][1]                                      # 산 세션에도 새 번호 안내
    finally:
        conn.close()


def test_setting_off_keeps_asking(tmp_path, monkeypatch, srv, registry):
    """site 설정 `[team] promote_without_asking = false` 면 지금처럼 기다리는 결정을 올린다."""
    conn, iid, _events = _ask_setup(tmp_path, monkeypatch, srv, asking=False)
    _auto_setting(tmp_path, "false")
    try:
        with LiveConsole() as c:
            code, _h, page = _ask(c, iid)
        assert code == 200 and page.startswith(f"asked #{iid}."), page
        assert teampromote._sealed_id(conn, iid) is None
    finally:
        conn.close()


def test_secret_hit_asks_instead(tmp_path, monkeypatch, srv, registry):
    """비밀값 패턴이 걸리면 묻지 않고 올리지 않는다 — 결정을 올리고 배경에 그 까닭을 싣는다. 홈 경로 같은 개인 값만
    걸리면 그대로 올린다(걸린 수는 로그에)."""
    conn, iid, _events = _ask_setup(tmp_path, monkeypatch, srv, asking=False)
    try:
        tracker.add_log(conn, iid, "토큰을 붙였다 ghp_" + "a" * 36)
        with LiveConsole() as c:
            code, _h, page = _ask(c, iid)
        assert code == 200 and page.startswith(f"asked #{iid}."), page
        assert teampromote._sealed_id(conn, iid) is None
        did = _ask_did(conn, iid)
        assert "비밀값" in tracker.get_decision(conn, did)["body"]
    finally:
        conn.close()


def test_personal_value_hit_still_promotes(tmp_path, monkeypatch, srv, registry):
    conn, iid, _events = _ask_setup(tmp_path, monkeypatch, srv, asking=False)
    try:
        tracker.add_log(conn, iid, f"경로는 {os.environ.get('HOME', '/' + 'home/someone')}/work 이다")
        with LiveConsole() as c:
            code, _h, page = _ask(c, iid)
        new = teampromote._sealed_id(conn, iid)
        assert code == 200 and new is not None, page
        line = [r["text"] for r in tracker.logs(conn, new) if r["text"].startswith("[팀으로 올리기] 묻지 않고")]
        assert line and "걸린 자리" in line[0] and "비밀값 0" in line[0], line
        assert "걸린 자리 0," not in line[0], line                                     # 홈 경로가 실제로 걸렸다
    finally:
        conn.close()


def test_cli_prints_promoted(tmp_path, monkeypatch, srv, registry, capsys):
    cli = _load_cli("issue-promote-ask")
    conn, iid, _events = _ask_setup(tmp_path, monkeypatch, srv, asking=False)
    monkeypatch.setenv("WATCHDOG_TOKEN", TOKEN)
    try:
        with LiveConsole() as c:
            monkeypatch.setenv("WATCHDOG_OPS", c.base)
            monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "ab12cd34-5678")
            assert cli.main(["issue-promote-ask", str(iid)]) == 0
        new = teampromote._sealed_id(conn, iid)
        assert capsys.readouterr().out.startswith(f"promoted #{iid} → #{new}")
    finally:
        conn.close()


def test_merge_refusal_says_no_asking():
    """개인 번호 머지 거절 글 — 세션이 `issue-promote-ask` 로 묻지 않고 올린다는 것과 다음 명령을 안내한다."""
    conn = tracker.connect()
    try:
        team_fixture.joined(conn)
        conn.execute("INSERT INTO repo(key, label, github, base, enabled, team, created, updated)"
                     " VALUES('edge', 'edge', 'org/edge', 'develop', 1, 1, ?, ?)", (NOW, NOW))
        conn.commit()
        iid = tracker.create(conn, "개인 일", size="S", tags="repo:edge")
        why = teamsync.merge_refusal(conn, iid, "edge")
        assert f"issue-promote-ask {iid}" in why and "묻지 않고" in why and "commit-renumber" in why
    finally:
        conn.close()


def test_secret_in_report_or_file_asks(tmp_path, monkeypatch, srv, registry):
    """미리 보기가 안 보는 리포트 본문·첨부 내용의 비밀값도 묻지 않고 올리기를 멈춘다(이슈 #20092 리뷰)."""
    conn, iid, _events = _ask_setup(tmp_path, monkeypatch, srv, asking=False)
    try:
        issue_report.save(conn, iid, "출력", ("<html><body>토큰 ghp_" + "b" * 36 + "</body></html>").encode())
        n, whole = teampromote.secret_count(conn, iid)
        assert n == 1 and whole
        with LiveConsole() as c:
            code, _h, page = _ask(c, iid)
        assert code == 200 and page.startswith(f"asked #{iid}."), page
        assert teampromote._sealed_id(conn, iid) is None
        other, _ = _piled(conn)
        issue_file.save(conn, other, "env.txt", ("AKIA" + "A" * 16).encode())
        assert teampromote.secret_count(conn, other)[0] == 1
    finally:
        conn.close()


def test_secret_value_without_pattern_counts(tmp_path, monkeypatch, srv):
    """패턴에 안 맞는 이 머신의 실제 비밀 값도 센다(`secret:value`)."""
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid, _ = _piled(conn)
        tracker.add_log(conn, iid, "토큰 값은 plainteamtoken42 이다")
        rules = teampromote._secret_rules(values=["plainteamtoken42"])
        assert teampromote.secret_count(conn, iid, rules=rules) == (1, True)
        assert teampromote.secret_count(conn, iid, rules=teampromote._secret_rules(values=[]))[0] == 0
    finally:
        conn.close()


def test_broken_auto_promote_waits_then_sync_continues(tmp_path, monkeypatch, srv, registry, capsys):
    """묻지 않고 올리다 서버에 닿지 않으면 503 과 「기다려라」, 줄은 `wait`·확인 `auto` — 산 세션이 묶여 있어도 다음
    동기화 바퀴가 이어 올린다. 막힌 줄(`held`)에서는 다시 쳐도 보내지 않는다."""
    conn, iid, _events = _ask_setup(tmp_path, monkeypatch, srv, asking=False)
    real = teampromote._send_create
    monkeypatch.setattr(teampromote, "_send_create",
                        lambda *a, **k: (_ for _ in ()).throw(teampromote.TeamPromoteBroken("끊김", "net")))
    try:
        cli = _load_cli("issue-promote-ask")
        monkeypatch.setenv("WATCHDOG_TOKEN", TOKEN)
        with LiveConsole() as c:
            code, _h, page = _ask(c, iid)
            assert code == 503 and page.startswith(f"waiting #{iid}"), page
            line = conn.execute("SELECT state, confirmed FROM team_pending WHERE issue_id=?", (iid,)).fetchone()
            assert tuple(line) == ("wait", "auto")
            monkeypatch.setenv("WATCHDOG_OPS", c.base)
            monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "ab12cd34-5678")
            assert cli.main(["issue-promote-ask", str(iid)]) == 1                # 올라갈 차례 — 다시 보내지 않는다
            assert "올라갈 차례다" in capsys.readouterr().err
        monkeypatch.setattr(teampromote, "_send_create", real)
        monkeypatch.setattr(teampromote, "_registry", lambda: [dict(r) for r in LIVE_ROWS])
        assert teampromote.auto_pending(conn) == 1                                   # 산 세션을 기다리지 않는다
        assert teampromote._sealed_id(conn, iid) is not None
        other, _ = _piled(conn)
        with conn:
            conn.execute("INSERT INTO team_pending(issue_id, at, op_id, body, state) VALUES(?, ?, 'x', '{}', 'held')",
                         (other, NOW))
        with LiveConsole() as c:
            code, _h, page = _ask(c, other)
        assert code == 400 and "막혀 있다" in page, page
    finally:
        conn.close()
