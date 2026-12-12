"""판정 없음으로 남긴 네 모양의 해소 판정(이슈 #2355, spec `specs/2026-12-04-ntfy-retract-four-design.md`).

원장 칸 `notification.refs`(발송 때 싣는 판정 근거)와 `retract.resolved` 의 네 갈래 — ① 플러그인 판정 등록 ② 권한 요청
터미널 넘김 ③ 묶음 결정 알림 ④ 머지 뒤 push·배포 실패 — 를 임시 DB 로 잰다. 원칙은 「모르면 거두지 않는다」다."""
import json
import sqlite3

import pytest

import config
import notify
import retract
import tracker
from helpers import new_issue

AT = "2026-12-04T10:00:00"
NOW = "2026-12-04T10:30:00"
BASE = "https://wd.test:8097"


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _cols(conn, table="notification"):
    return [r["name"] for r in conn.execute(f"PRAGMA table_info({table})")]


def _note(conn, kind, title="", *, url="", dedup="", issue_id=None, at=AT, refs=""):
    cur = conn.execute(
        "INSERT INTO notification(at,kind,title,url,dedup,issue_id,sent,refs) VALUES(?,?,?,?,?,?,1,?)",
        (at, kind, title, url, dedup, issue_id, refs if isinstance(refs, str) else json.dumps(refs)))
    conn.commit()
    return dict(conn.execute("SELECT * FROM notification WHERE id=?", (cur.lastrowid,)).fetchone())


def _res(conn, row, agents=None):
    return retract.resolved(conn, row, NOW, {} if agents is None else agents)


# ── Task 1: 원장 칸 refs · emit 의 refs 인자 ──────────────────────────────────────

OLD_NOTIFICATION = """
CREATE TABLE notification (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL,
  body TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '',
  prio INTEGER NOT NULL DEFAULT 3, issue_id INTEGER,
  dedup TEXT NOT NULL DEFAULT '', sent INTEGER NOT NULL DEFAULT 0,
  gate TEXT NOT NULL DEFAULT '', read_at TEXT);
"""


def test_new_and_old_db_have_refs_in_the_same_column_order(tmp_path):
    p = str(tmp_path / "old.db")
    raw = sqlite3.connect(p)
    raw.executescript(OLD_NOTIFICATION)
    raw.execute("INSERT INTO notification(at,kind,title,sent) VALUES('2026-12-01T09:00:00','decision','옛',1)")
    raw.commit()
    raw.close()
    old = tracker.connect(p)
    new = tracker.connect(str(tmp_path / "new.db"))
    try:
        assert "refs" in _cols(new)
        assert old.execute("SELECT refs FROM notification").fetchone()["refs"] == ""
        assert _cols(old) == _cols(new)
    finally:
        old.close()
        new.close()


def test_emit_stores_refs_as_json_and_empty_without(conn):
    notify.emit_detail("decision", "묶음", url=f"{BASE}/decisions", refs={"decisions": [3, 4]}, conn=conn, now=AT)
    notify.emit_detail("decision", "홑", url=f"{BASE}/decisions?d=3", conn=conn, now=AT)
    got = [r["refs"] for r in conn.execute("SELECT refs FROM notification ORDER BY id")]
    assert json.loads(got[0]) == {"decisions": [3, 4]} and got[1] == ""


def test_emit_stores_refs_on_gated_rows(conn):
    """게이트에 막힌 행(dedup)도 근거를 싣는다 — 원장 행은 같은 모양이다."""
    notify.emit_detail("merge_fail", "x", refs={"merge_request": 7}, dedup="d:x", conn=conn, now=AT)
    notify.emit_detail("merge_fail", "x", refs={"merge_request": 7}, dedup="d:x", conn=conn, now=AT)
    rows = conn.execute("SELECT gate, refs FROM notification ORDER BY id").fetchall()
    assert [r["gate"] for r in rows] == ["", "dedup"]
    assert all(json.loads(r["refs"]) == {"merge_request": 7} for r in rows)


# ── Task 2: ③ 묶음 결정 알림 — url /decisions + refs.decisions ─────────────────────

def _decision(conn, iid, state="open"):
    seq = conn.execute("SELECT COUNT(*) FROM issue_decision WHERE issue_id=?", (iid,)).fetchone()[0] + 1
    cur = conn.execute("INSERT INTO issue_decision(issue_id,seq,title,state,created) VALUES(?,?,?,?,?)",
                       (iid, seq, "고를 것", state, AT))
    conn.commit()
    return cur.lastrowid


def test_bundled_decision_resolved_when_all_covered_decisions_are_closed(conn):
    iid = new_issue(conn, "보류")
    a, b = _decision(conn, iid), _decision(conn, iid)
    row = _note(conn, "decision", "🧭 보류 재고 2건", url=f"{BASE}/decisions", refs={"decisions": [a, b, 99999]})
    assert _res(conn, row) is False
    conn.execute("UPDATE issue_decision SET state='answered' WHERE id=?", (a,))
    conn.commit()
    assert _res(conn, row) is False                       # 하나라도 열려 있으면 거두지 않는다
    conn.execute("UPDATE issue_decision SET state='expired' WHERE id=?", (b,))
    conn.commit()
    assert _res(conn, row) is True                        # 행이 없는 결정(99999)은 해소로 친다


@pytest.mark.parametrize("refs", ["", "{", "[1]", '{"decisions": []}', '{"decisions": "3"}',
                                  '{"decisions": [true]}', '{"merge_request": 3}'])
def test_bundled_decision_without_usable_refs_is_never_resolved(conn, refs):
    """근거 없음(옛 행)·깨진 JSON·모르는 꼴은 판정 없음."""
    row = _note(conn, "decision", "🧭 보류 재고 1건", url=f"{BASE}/decisions", refs=refs)
    assert _res(conn, row) is False


def test_bundled_refs_only_count_for_the_bundle_url(conn):
    """refs 가 있어도 url 이 `/decisions` 로 끝나지 않으면 이 판정을 안 탄다."""
    row = _note(conn, "decision", "🧭 x", url=f"{BASE}/issues/1", refs={"decisions": [99999]})
    assert _res(conn, row) is False


# ── Task 3: ② 권한 요청 마감 뒤 터미널 넘김(원장에 이슈 없음) — perm_ask.session_id → id8 · 이슈 ─────────────

SID = "2d1e42a0-1111-2222-3333-444455556666"


def _handover(conn, sid=SID, with_session=True):
    """터미널 넘김 알림 행과 그 세션의 이슈. `permask._notify_expired` 꼴 — 주소는 이슈 대화 면이고 issue_id 는 없다."""
    iid = new_issue(conn, "권한 요청 이슈")
    if with_session:
        conn.execute("INSERT INTO issue_session(issue_id,tmux,claude_sid,bg_id,created) VALUES(?,?,?,?,?)",
                     (iid, "t", sid, sid[:8], AT))
    n = conn.execute("SELECT COUNT(*) FROM perm_ask").fetchone()[0]
    cur = conn.execute("INSERT INTO perm_ask(key_hash,created_at,expires_at,state,session_id) VALUES(?,?,?,?,?)",
                       (f"h{n}", AT, AT, "expired", sid))
    conn.commit()
    row = _note(conn, "perm_ask", "권한 요청 마감 지남: s", url=f"https://c/issues/{iid}/talk",
                dedup=f"perm_ask_expired:{cur.lastrowid}")
    return row, iid


def _close(conn, iid):
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (iid,))
    conn.commit()


FRESH = "2026-12-04T10:28:00"     # 맵을 마지막으로 성공 조회한 때 — 알림(AT) 뒤이고 지금(NOW)에서 2 tick 안
STALE_OLD = "2026-12-04T09:59:00"  # 알림보다 앞 — 세션이 뜨기 전 맵일 수 있다
STALE_LATE = "2026-12-04T10:15:00"  # 알림 뒤지만 지금에서 2 tick 넘게 지났다 — 그 뒤 조회가 실패하고 있다


def _hres(conn, row, agents, at=FRESH):
    return retract.resolved(conn, row, NOW, agents, agents_at=at)


def test_handover_resolved_when_the_session_left_a_fresh_state_map(conn):
    row, _iid = _handover(conn)
    assert _hres(conn, row, {"2d1e42a0": "working"}) is False     # 승인을 기다리는 세션은 턴 안이라 working 으로 보인다
    assert _hres(conn, row, {"2d1e42a0": "idle"}) is False         # 맵에 있으면 상태가 무엇이든 거두지 않는다
    assert _hres(conn, row, {"ffff0000": "working"}) is True       # 세션이 끝났다


@pytest.mark.parametrize("at", [None, STALE_OLD, AT, STALE_LATE, "깨진 시각"])
def test_handover_absent_from_a_stale_map_is_unknown(conn, at):
    """`check_agents` 는 조회가 실패하면 맵을 안 고친다 — 낡은 맵에서 「없다」는 「끝났다」가 아니다. 이슈 done 만 거둔다."""
    row, iid = _handover(conn)
    assert _hres(conn, row, {"ffff0000": "working"}, at) is False
    _close(conn, iid)
    assert _hres(conn, row, {"ffff0000": "working"}, at) is True
    assert _hres(conn, row, {"2d1e42a0": "working"}, at) is True    # 낡은 맵이 쥔 세션도 모름이다 — 이슈 done 이 이긴다


def test_handover_resolved_by_done_issue_only_when_a_fresh_map_does_not_hold_the_session(conn):
    row, iid = _handover(conn)
    assert _hres(conn, row, {}) is False                           # 빈 맵은 「모름」
    _close(conn, iid)
    assert _hres(conn, row, {}) is True
    assert _hres(conn, row, {"2d1e42a0": "working"}) is False      # 새 맵이 아직 그 세션을 쥐면 이슈가 닫혀도 안 거둔다


def test_handover_without_a_session_id_or_ask_row_is_never_resolved(conn):
    row, _iid = _handover(conn, sid="")
    assert _hres(conn, row, {"ffff0000": "working"}) is False      # 빈 id 는 「맵에 없다」로 읽으면 안 된다
    gone = _note(conn, "perm_ask", "권한 요청 마감 지남: s", dedup="perm_ask_expired:99999")
    assert _hres(conn, gone, {"ffff0000": "working"}) is False


def test_handover_of_a_session_the_console_does_not_know_is_never_resolved(conn):
    """세션 행이 없으면 「맵에 없다」를 쓰지 않는다 — 이슈도 몰라 판정 없음이다."""
    row, _iid = _handover(conn, with_session=False)
    assert _hres(conn, row, {}) is False
    assert _hres(conn, row, {"ffff0000": "working"}) is False


def test_sweep_reads_map_freshness_from_the_state_file_mtime(conn, tmp_path, monkeypatch):
    """쓸기는 맵 파일의 mtime 을 마지막 성공 조회 시각으로 쓴다 — `check_agents` 가 성공 조회마다 다시 쓴다."""
    import datetime
    import os
    path = tmp_path / "agents-state.json"
    path.write_text(json.dumps({"ffff0000": "working"}))
    monkeypatch.setattr(config, "AGENTS_STATE_PATH", str(path))
    monkeypatch.setenv("WATCHDOG_NOTIFY_SINKS", "ntfy")
    monkeypatch.setattr(notify, "_CLEARERS", {"ntfy": lambda seq: True})
    row, _iid = _handover(conn)
    tracker.setting_set(conn, retract.FROM_KEY, str(row["id"] - 1))

    def at(iso):
        t = datetime.datetime.fromisoformat(iso).timestamp()
        os.utime(path, (t, t))

    at(STALE_OLD)
    assert retract.sweep(conn, now=NOW) == []
    at(FRESH)
    assert len(retract.sweep(conn, now=NOW)) == 1


# ── Task 4: ④ 머지 뒤 push·배포 실패 — refs.merge_request → 저장소 spec · 머지 sha ────────────

import subprocess  # noqa: E402

import deploymark  # noqa: E402
import merge_worker  # noqa: E402
from helpers import use_repo  # noqa: E402


def _sh(repo, *args):
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


def _commit(repo, text):
    (repo / "f.txt").write_text(text)
    _sh(repo, "add", ".")
    _sh(repo, "commit", "-q", "-m", text)
    return _sh(repo, "rev-parse", "HEAD")


@pytest.fixture
def pushed(tmp_path, monkeypatch):
    """claude 저장소 행(base main, 배포하는 저장소)을 임시 저장소로 — origin(bare)에 첫 커밋까지 올라가 있다."""
    deploymark.reset_for_tests()
    origin, work = tmp_path / "origin.git", tmp_path / "work"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    work.mkdir()
    _sh(work, "init", "-q", "-b", "main")
    _sh(work, "config", "user.email", "t@t")
    _sh(work, "config", "user.name", "t")
    _commit(work, "c1")
    _sh(work, "remote", "add", "origin", str(origin))
    _sh(work, "push", "-q", "origin", "main")
    use_repo(monkeypatch, "claude", work, "main")
    yield work
    deploymark.reset_for_tests()


def _merged(conn, iid, sha, repo="claude", state="merged"):
    cur = conn.execute("INSERT INTO merge_request(issue_id,repo,branch,base,state,detail,green,created,updated)"
                       " VALUES(?,?,?,?,?,?,?,?,?)",
                       (iid, repo, "i1-x", "main", state, f"{sha[:9]} 머지", "초록", AT, AT))
    conn.commit()
    return cur.lastrowid


def _after(conn, label, iid, rid, url=None):
    return _note(conn, "blocked", f"{label}: #{iid} i1-x", url=url or f"{BASE}/merge", issue_id=iid,
                 refs={"merge_request": rid} if rid is not None else "")


def test_push_failure_with_the_repo_in_the_url_resolves_the_same(conn, pushed):
    """저장소를 실은 새 주소(`/merge?repo=<낱말>`, 이슈 #20179 판 6)의 행도 맨 `/merge` 옛 행과 똑같이 거둔다."""
    iid = new_issue(conn, "머지 이슈")
    sha = _commit(pushed, "merge")
    row = _after(conn, "push 실패", iid, _merged(conn, iid, sha), url=f"{BASE}/merge?repo=claude")
    assert _res(conn, row) is False
    _sh(pushed, "push", "-q", "origin", "main")
    assert _res(conn, row) is True


def test_push_failure_resolved_once_the_merge_reaches_origin(conn, pushed):
    iid = new_issue(conn, "머지 이슈")
    sha = _commit(pushed, "merge")
    row = _after(conn, "push 실패", iid, _merged(conn, iid, sha))
    assert _res(conn, row) is False
    _sh(pushed, "push", "-q", "origin", "main")           # 다음 push(머지 뒤 자동·/merge 단추·/sync)가 올렸다
    assert _res(conn, row) is True


def test_push_failure_without_evidence_is_never_resolved(conn, pushed, monkeypatch):
    iid = new_issue(conn, "머지 이슈")
    sha = _sh(pushed, "rev-parse", "HEAD")                 # 이미 origin 에 있는 커밋 — 근거만 있으면 해소다
    assert _res(conn, _after(conn, "push 실패", iid, None)) is False                 # refs 없음(옛 행)
    assert _res(conn, _after(conn, "push 실패", iid, 99999)) is False                # 요청 행 없음
    unmerged = _merged(conn, iid, sha, state="failed")
    assert _res(conn, _after(conn, "push 실패", iid, unmerged)) is False             # 머지 sha 없음
    unknown = _merged(conn, iid, sha, repo="nope")
    assert _res(conn, _after(conn, "push 실패", iid, unknown)) is False              # 저장소 spec 없음
    other = new_issue(conn, "다른 이슈")
    assert _res(conn, _after(conn, "push 실패", other, _merged(conn, iid, sha))) is False   # 이슈가 안 맞는다
    ok = _merged(conn, iid, sha)
    assert _res(conn, _after(conn, "push 실패", iid, ok)) is True
    monkeypatch.setitem(__import__("config").MERGE_REPOS["claude"], "path", "/nonexistent/x")
    assert _res(conn, _after(conn, "push 실패", iid, ok)) is False                   # git 실패


def test_push_failure_git_timeout_is_no_verdict(conn, pushed, monkeypatch):
    iid = new_issue(conn, "머지 이슈")
    row = _after(conn, "push 실패", iid, _merged(conn, iid, _sh(pushed, "rev-parse", "HEAD")))

    def slow(*a, **kw):
        raise subprocess.TimeoutExpired(a[0] if a else "git", 10)
    monkeypatch.setattr(retract.subprocess, "run", slow)
    assert _res(conn, row) is False


def _mark(tmp_path, monkeypatch, sha):
    d = tmp_path / "deploy"
    d.mkdir(exist_ok=True)
    (d / "DEPLOYED_FROM").write_text(json.dumps({"sha": sha, "at": AT, "dirty": False}), encoding="utf-8")
    monkeypatch.setattr(config, "DEPLOY_DIR", str(d))
    deploymark.reset_for_tests()


@pytest.mark.parametrize("label", ["배포 실패", "배포 되돌림", "배포 수리 이슈 실패"])
def test_deploy_failure_resolved_once_a_later_deploy_carries_the_merge(conn, pushed, tmp_path, monkeypatch, label):
    iid = new_issue(conn, "머지 이슈")
    before = _sh(pushed, "rev-parse", "HEAD")
    sha = _commit(pushed, "merge")
    row = _after(conn, label, iid, _merged(conn, iid, sha))
    monkeypatch.setattr(config, "DEPLOY_DIR", str(tmp_path / "none"))
    assert _res(conn, row) is False                       # 배포 표가 없다
    _mark(tmp_path, monkeypatch, before)
    assert _res(conn, row) is False                       # 표가 머지 앞 커밋이다 — 아직 안 담았다
    _mark(tmp_path, monkeypatch, _commit(pushed, "later"))
    assert _res(conn, row) is True                        # 다음 배포가 끝까지 지났고 그 머지를 담았다


def test_deploy_failure_on_a_repo_that_does_not_deploy_is_no_verdict(conn, pushed, tmp_path, monkeypatch):
    iid = new_issue(conn, "머지 이슈")
    sha = _commit(pushed, "merge")
    _mark(tmp_path, monkeypatch, _commit(pushed, "later"))
    row = _after(conn, "배포 실패", iid, _merged(conn, iid, sha))
    assert _res(conn, row) is True
    monkeypatch.delitem(config.MERGE_REPOS["claude"], "deploy")
    assert _res(conn, row) is False


def test_merge_worker_notify_carries_the_request_id(conn, monkeypatch):
    seen = []
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: seen.append(kw.get("refs")) or True)
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    mr = tracker.merge_req(conn, rid)
    merge_worker._notify(mr, "push 실패", "x", kind="blocked")
    merge_worker._notify({"issue_id": iid, "branch": "feature"}, "머지 확인 불가", "x")   # id 없는 행은 근거 없음
    assert seen == [{"merge_request": rid}, None]


# ── Task 5: ① 플러그인이 등록한 해소 판정 — `notify.resolver_for` 를 먼저 탄다 ───────────────────

def _relogin(conn):
    return _note(conn, "watch_fail", "Claude 로그인 만료 — edge04", url=f"{BASE}/infra/claude",
                 dedup="claude-relogin:edge04:abcd")


def test_registered_resolver_decides_a_retract_kind_row(conn):
    seen = []
    notify.register_resolvers([("claude-relogin:", lambda row, now: seen.append((row["id"], now)) or True)])
    row = _relogin(conn)
    assert _res(conn, row) is True and seen == [(row["id"], NOW)]


def test_resolver_false_exception_or_non_bool_is_no_verdict(conn, monkeypatch):
    row = _relogin(conn)
    for fn in (lambda row, now: False, lambda row, now: 1 / 0, lambda row, now: "yes"):
        monkeypatch.setattr(notify, "_RESOLVERS", {"claude-relogin:": fn})
        assert _res(conn, row) is False


def test_resolver_only_covers_retract_kinds(conn):
    notify.register_resolvers([("claude-relogin:", lambda row, now: True)])
    row = _note(conn, "watch_ok", "✅ x", dedup="claude-relogin:edge04:abcd")
    assert _res(conn, row) is False


def test_without_a_resolver_the_relogin_shape_stays_no_verdict(conn):
    assert _res(conn, _relogin(conn)) is False
