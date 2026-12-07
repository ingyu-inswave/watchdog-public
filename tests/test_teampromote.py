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

import pytest

import console
import issue_file
import issue_report
import migrate
import team_fixture
import teamapi
import teampromote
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


def test_refuses_live_session(tmp_path, monkeypatch, srv):
    conn = _console(tmp_path, monkeypatch, srv)
    try:
        iid, _ = _piled(conn)
        tracker.add_session(conn, iid, "t", claude_sid="sid-1", bg_id="b1")
        rows = [{"sid": "sid-1", "bg": "b1", "pid": 1, "status": "busy", "status_at": 0, "sock": ""}]
        why = teampromote.refusal(conn, iid, confirmed=True, src=WEB, registry_rows=rows)
        assert why.startswith("세션이 끝난 뒤 올린다") and "b1" in why
        assert teampromote.refusal(conn, iid, confirmed=True, src=WEB, registry_rows=[]) == ""     # 끝난 세션
        why = teampromote.refusal(conn, iid, confirmed=True, src=WEB, registry_rows=None)          # 등록부를 못 읽었다
        assert why.startswith("세션이 끝난 뒤 올린다") and "못 읽" in why
    finally:
        conn.close()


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
