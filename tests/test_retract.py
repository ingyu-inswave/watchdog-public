"""해소된 폰 알림 거두기(이슈 #2354, spec `specs/2026-12-04-ntfy-retract-design.md`).

원장 칸 `notification.cleared_at`, 해소 판정 `retract.resolved`, 쓸기 `retract.sweep` 을 임시 DB 로 잰다.
진짜 ntfy 로는 안 보낸다 — 거두기 함수는 기록기를 `notify._CLEARERS` 에 꽂는다(루트 conftest 가 테스트마다 비운다)."""
import datetime
import sqlite3

import tracker


def _cols(conn, table="notification"):
    return [r["name"] for r in conn.execute(f"PRAGMA table_info({table})")]


# ── Task 3: 원장 칸 ─────────────────────────────────────────────────────────────

OLD_NOTIFICATION = """
CREATE TABLE notification (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL,
  body TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '',
  prio INTEGER NOT NULL DEFAULT 3, issue_id INTEGER,
  dedup TEXT NOT NULL DEFAULT '', sent INTEGER NOT NULL DEFAULT 0,
  gate TEXT NOT NULL DEFAULT '', read_at TEXT);
"""


def test_new_db_has_cleared_at(tmp_path):
    c = tracker.connect(str(tmp_path / "new.db"))
    try:
        assert "cleared_at" in _cols(c)
    finally:
        c.close()


def test_old_db_gains_cleared_at_in_the_same_column_order(tmp_path):
    """옛 DB(칸 없음)는 `_MIGRATE_COLS` 가 끝에 붙인다 — 새 DB 도 같은 순서여야 한다(SCHEMA 의 다른 표와 같은 규칙)."""
    p = str(tmp_path / "old.db")
    raw = sqlite3.connect(p)
    raw.executescript(OLD_NOTIFICATION)
    raw.execute("INSERT INTO notification(at,kind,title,sent) VALUES('2026-12-01T09:00:00','decision','옛',1)")
    raw.commit()
    raw.close()
    old = tracker.connect(p)
    new = tracker.connect(str(tmp_path / "new.db"))
    try:
        assert old.execute("SELECT cleared_at FROM notification").fetchone()["cleared_at"] is None
        assert _cols(old) == _cols(new)
    finally:
        old.close()
        new.close()


# ── Task 4: 해소 판정(spec 5절 표) ──────────────────────────────────────────────

import pytest  # noqa: E402

import retract  # noqa: E402
from helpers import new_issue  # noqa: E402

AT = "2026-12-04T10:00:00"
NOW = "2026-12-04T10:30:00"
BASE = "https://wd.test:8097"


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _note(conn, kind, title="", *, url="", dedup="", issue_id=None, at=AT, sent=1, gate=""):
    cur = conn.execute(
        "INSERT INTO notification(at,kind,title,url,dedup,issue_id,sent,gate) VALUES(?,?,?,?,?,?,?,?)",
        (at, kind, title, url, dedup, issue_id, sent, gate))
    conn.commit()
    return dict(conn.execute("SELECT * FROM notification WHERE id=?", (cur.lastrowid,)).fetchone())


def _done(conn, iid):
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (iid,))
    conn.commit()


def _res(conn, row, agents=None):
    return retract.resolved(conn, row, NOW, {} if agents is None else agents)


# 결정 — url 의 ?d=<did>

def _decision(conn, iid, state="open"):
    cur = conn.execute("INSERT INTO issue_decision(issue_id,seq,title,state,created) VALUES(?,?,?,?,?)",
                       (iid, 1, "고를 것", state, AT))
    conn.commit()
    return cur.lastrowid


def test_decision_resolved_when_not_open(conn):
    iid = new_issue(conn, "결정 이슈")
    did = _decision(conn, iid)
    row = _note(conn, "decision", f"🧭 결정 필요: #{iid} 결정 이슈", url=f"{BASE}/decisions?d={did}", issue_id=iid)
    assert _res(conn, row) is False
    conn.execute("UPDATE issue_decision SET state='answered' WHERE id=?", (did,))
    conn.commit()
    assert _res(conn, row) is True


def test_decision_resolved_when_row_is_gone(conn):
    row = _note(conn, "decision", "🧭 결정 필요: #1 x", url=f"{BASE}/decisions?d=99999")
    assert _res(conn, row) is True


# 감시 실패 — 자체 점검 `🔴 <name>` ↔ 뒤 `✅ 복구: <name>`

def test_selfcheck_watch_fail_resolved_by_later_recovery_of_the_same_name(conn):
    row = _note(conn, "watch_fail", "🔴 disk", url=f"{BASE}/infra")
    _note(conn, "watch_ok", "✅ 복구: wg_tunnel", url=f"{BASE}/infra")
    assert _res(conn, row) is False
    _note(conn, "watch_ok", "✅ 복구: disk", url=f"{BASE}/infra")
    assert _res(conn, row) is True


def test_selfcheck_watch_fail_not_resolved_by_an_earlier_recovery(conn):
    _note(conn, "watch_ok", "✅ 복구: disk", url=f"{BASE}/infra")
    row = _note(conn, "watch_fail", "🔴 disk", url=f"{BASE}/infra")
    assert _res(conn, row) is False


# 감시 실패 — 보관 대장 `/retention#<키>` — 한 자리의 크기 알림과 정리 잡 알림이 같은 주소를 쓴다(retention.apply_alerts)

def test_retention_size_and_job_alarms_pair_with_their_own_recovery(conn):
    url = f"{BASE}/retention#jobs"
    size = _note(conn, "watch_fail", "🔴 보관: 잡 폴더 상한 넘음", url=url)
    job = _note(conn, "watch_fail", "🔴 보관: 잡 폴더 정리 잡 실패", url=url)
    _note(conn, "watch_ok", "✅ 보관: 로그 정리 잡 정상", url=f"{BASE}/retention#logs")   # 다른 자리
    assert _res(conn, size) is False and _res(conn, job) is False
    _note(conn, "watch_ok", "✅ 보관: 잡 폴더 정리 잡 정상", url=url)
    assert _res(conn, job) is True
    assert _res(conn, size) is False                       # 잡이 나았다고 크기가 나은 것은 아니다
    _note(conn, "watch_ok", "✅ 보관: 잡 폴더 크기 정상", url=url)
    assert _res(conn, size) is True


def test_retention_shared_job_notice_pairs_with_its_recovery(conn):
    """같은 정리 잡을 쓰는 자리들의 묶음 알림(이슈 #20601)도 주소와 제목 끝말로 짝을 찾는다."""
    url = f"{BASE}/retention#jobs"
    row = _note(conn, "watch_fail", "🔴 보관: 「작업 폴더 정리」 정리 잡 실패", url=url)
    assert _res(conn, row) is False
    _note(conn, "watch_ok", "✅ 보관: 「작업 폴더 정리」 정리 잡 정상", url=url)
    assert _res(conn, row) is True


def test_retention_unlisted_bundle_is_never_resolved(conn):
    """대장 밖 자리 알림은 여러 곳의 묶음이라 복구 알림 하나와 짝지을 수 없다 — 판정 없음."""
    url = f"{BASE}/retention#unlisted"
    row = _note(conn, "watch_fail", "🔴 보관: 대장에 없는 큰 자리 2곳", url=url)
    _note(conn, "watch_ok", "✅ 보관: 대장에 없는 큰 자리 2곳이 문턱 밑으로 내려갔다", url=url)
    assert _res(conn, row) is False


# 감시 실패 — 상시 슬롯 `🔴 <head> — …` ↔ 뒤 `✅ <head> 복구…`

def test_latest_slot_watch_fail_resolved_by_later_recovery_of_the_same_head(conn):
    row = _note(conn, "watch_fail", "🔴 상시 슬롯 3 — 응답 없음", url=f"{BASE}/infra")
    _note(conn, "watch_ok", "✅ 상시 슬롯 4 복구 — 5분", url=f"{BASE}/infra")
    assert _res(conn, row) is False
    _note(conn, "watch_ok", "✅ 상시 슬롯 3 복구 — 10분", url=f"{BASE}/infra")
    assert _res(conn, row) is True


# 감시 실패 — 규칙 「고칠 것」(selfcheck.rules_round) — 제목이 ` — ` 를 품지만 몫마다 주소가 하나라 주소로 짝짓는다(이슈 #20293)

def test_rules_watch_fail_resolved_by_later_recovery_on_the_same_address(conn):
    url = f"{BASE}/rules?repo=edge"
    row = _note(conn, "watch_fail", "🔴 규칙에 고칠 것이 생겼다 — EdgeSquare 메모리 목차가 읽기 한도를 넘었다", url=url)
    _note(conn, "watch_ok", "✅ 규칙 고칠 것이 풀렸다 — 관제소", url=f"{BASE}/rules?repo=watchdog")   # 다른 몫
    assert _res(conn, row) is False
    _note(conn, "watch_ok", "✅ 규칙 고칠 것이 풀렸다 — EdgeSquare", url=url)
    assert _res(conn, row) is True


# 권한 요청 — dedup perm_ask:<id>

def _perm(conn, state="pending", expires="2026-12-04T10:40:00", answers="", seen=None, card=0):
    cur = conn.execute(
        "INSERT INTO perm_ask(key_hash,created_at,expires_at,state,answers,seen_at,can_answer) VALUES(?,?,?,?,?,?,?)",
        (f"h{conn.execute('SELECT COUNT(*) FROM perm_ask').fetchone()[0]}", AT, expires, state, answers, seen, card))
    conn.commit()
    return cur.lastrowid


@pytest.mark.parametrize("family", ["perm_ask", "perm_ask_again"])
def test_perm_ask_resolved_when_answered_or_expired(conn, family):
    rid = _perm(conn, seen=NOW)
    row = _note(conn, "perm_ask", "권한 요청: s", url=f"{BASE}/perm/k", dedup=f"{family}:{rid}")
    assert _res(conn, row) is False
    conn.execute("UPDATE perm_ask SET state='allow' WHERE id=?", (rid,))
    conn.commit()
    assert _res(conn, row) is True
    late = _perm(conn, expires=NOW, seen=NOW)        # 아직 pending 이지만 마감이 지났다
    assert _res(conn, _note(conn, "perm_ask", "권한 요청: s", dedup=f"{family}:{late}")) is True


@pytest.mark.parametrize("family", ["perm_ask", "perm_ask_again"])
@pytest.mark.parametrize("ago,want", [(60, False), (61, False), (300, False), (301, True)])
def test_perm_ask_heartbeat_gets_five_minutes_before_retraction(conn, family, ago, want):
    """콘솔이 배포로 1분 넘게 쉬면 맥박이 끊긴다 — 그 사이 알림을 내리면 산 요청이 폰에서 사라진다(이슈 #20020)."""
    seen = (datetime.datetime.fromisoformat(NOW) - datetime.timedelta(seconds=ago)).isoformat(timespec="seconds")
    rid = _perm(conn, seen=seen)
    assert _res(conn, _note(conn, "perm_ask", "권한 요청: s", dedup=f"{family}:{rid}")) is want


def test_card_notification_ignores_the_heartbeat(conn):
    rid = _perm(conn, card=1)                        # 만든 지 5분 넘었고 맥박이 없다
    assert _res(conn, _note(conn, "perm_ask", "질문 카드: s", dedup=f"perm_ask:{rid}")) is False


def test_perm_ask_resolved_when_row_is_gone(conn):
    assert _res(conn, _note(conn, "perm_ask", "권한 요청: s", dedup="perm_ask:99999")) is True


# 권한 요청 — 질문 카드 마감 perm_ask_expired:<id>(원장에 이슈가 실린다)

def test_card_expired_resolved_by_answer_or_done_issue(conn):
    iid = new_issue(conn, "카드 이슈")
    rid = _perm(conn, state="expired")
    row = _note(conn, "perm_ask", "질문 카드 30분", url=f"{BASE}/issues/{iid}#talk",
                dedup=f"perm_ask_expired:{rid}", issue_id=iid)
    assert _res(conn, row) is False
    conn.execute("UPDATE perm_ask SET answers='{\"a\":1}' WHERE id=?", (rid,))
    conn.commit()
    assert _res(conn, row) is True
    rid2 = _perm(conn, state="expired")
    row2 = _note(conn, "perm_ask", "질문 카드 30분", url=f"{BASE}/issues/{iid}#talk",
                 dedup=f"perm_ask_expired:{rid2}", issue_id=iid)
    assert _res(conn, row2) is False
    _done(conn, iid)
    assert _res(conn, row2) is True


def test_terminal_handover_is_never_resolved(conn):
    """`perm_ask_expired` 의 터미널 넘김(원장에 이슈 없음, 주소는 있을 수 있다)은 답(`answers`)으로는 거두지 않는다 — 세션으로만 잇는다(이슈 #2355,
    `test_retract_four.py`). 세션 id 가 없으면 판정 없음."""
    rid = _perm(conn, state="allow", answers="{}")
    row = _note(conn, "perm_ask", "권한 요청 마감 지남: s", url=f"{BASE}/sessions", dedup=f"perm_ask_expired:{rid}")
    assert _res(conn, row) is False


# 막힘 — dedup blocked:<bg8>(세션 막힘)

def test_session_blocked_resolved_when_the_session_is_no_longer_blocked(conn):
    iid = new_issue(conn, "막힌 이슈")
    row = _note(conn, "blocked", f"⏸ 세션 막힘: #{iid} 막힌 이슈", url=f"{BASE}/issues/{iid}",
                dedup="blocked:0a1b2c3d", issue_id=iid)
    assert _res(conn, row, {"0a1b2c3d": "blocked", "ffff0000": "working"}) is False
    assert _res(conn, row, {"0a1b2c3d": "working"}) is True
    assert _res(conn, row, {"ffff0000": "blocked"}) is True        # 세션이 사라졌다
    _done(conn, iid)
    assert _res(conn, row, {"0a1b2c3d": "blocked"}) is False      # 맵이 아직 막혔다고 하면 이슈가 닫혀도 안 거둔다


def test_session_blocked_with_empty_state_map_is_unknown(conn):
    """데몬 재시작 때 상태 맵이 한 주기 통째로 빈다 — 빈 맵은 「모름」이라 거두지 않는다. 이슈가 닫혔으면 거둔다."""
    iid = new_issue(conn, "막힌 이슈")
    row = _note(conn, "blocked", f"⏸ 세션 막힘: #{iid} x", dedup="blocked:0a1b2c3d", issue_id=iid)
    assert _res(conn, row, {}) is False
    _done(conn, iid)
    assert _res(conn, row, {}) is True


# 머지 실패·보류 — 제목 `<라벨>: #<iid> <branch>`, url /merge

def _mr(conn, iid, branch, state, created):
    conn.execute("INSERT INTO merge_request(issue_id,branch,state,created,updated) VALUES(?,?,?,?,?)",
                 (iid, branch, state, created, created))
    conn.commit()


@pytest.mark.parametrize("kind,label", [("merge_fail", "머지 게이트 red"), ("blocked", "머지 경합")])
def test_merge_notice_resolved_by_merge_state(conn, kind, label):
    iid = new_issue(conn, "머지 이슈")
    _mr(conn, iid, "i1-x", "failed", "2026-12-04T09:00:00")
    row = _note(conn, kind, f"{label}: #{iid} i1-x", url=f"{BASE}/merge", issue_id=iid)
    _mr(conn, iid, "other-branch", "waiting", "2026-12-04T10:10:00")      # 다른 브랜치는 안 친다
    assert _res(conn, row) is False
    conn.execute("UPDATE merge_request SET state='merged' WHERE branch='i1-x'")
    conn.commit()
    assert _res(conn, row) is True
    conn.execute("UPDATE merge_request SET state='canceled' WHERE branch='i1-x'")
    conn.commit()
    assert _res(conn, row) is True


def test_merge_notice_resolved_when_registered_again(conn):
    iid = new_issue(conn, "머지 이슈")
    _mr(conn, iid, "i1-x", "failed", "2026-12-04T09:00:00")
    row = _note(conn, "merge_fail", f"머지 충돌: #{iid} i1-x", url=f"{BASE}/merge", issue_id=iid)
    assert _res(conn, row) is False
    _mr(conn, iid, "i1-x", "waiting", "2026-12-04T10:05:00")
    assert _res(conn, row) is True


def test_merge_notice_not_resolved_by_done_issue(conn):
    """머지 큐 등록이 곧 인계라 이슈는 등록 때 닫힌다 — 실패 알림은 닫힌 이슈에 온다. 이슈 상태로는 거두지 않는다."""
    iid = new_issue(conn, "머지 이슈")
    _mr(conn, iid, "i1-x", "failed", "2026-12-04T09:00:00")
    row = _note(conn, "merge_fail", f"머지 보류: #{iid} i1-x", url=f"{BASE}/merge", issue_id=iid)
    _done(conn, iid)
    assert _res(conn, row) is False


@pytest.mark.parametrize("in_base,want", [(True, True), (False, False), (None, False)])
def test_abandoned_branch_failure_follows_the_merge_screen_verdict(conn, monkeypatch, in_base, want):
    """이슈 #20462 — 버린 브랜치의 실패(큐 2675 꼴: 같은 브랜치 재등록 없음, 일은 다른 브랜치로 착지)는 머지 큐 화면의
    해소 판정(`merge_queue.superseded_fn` — 브랜치 끝이 base 에 들었나)을 따른다. 못 재면(None) 안 거둔다."""
    import merge_queue
    seen = []
    monkeypatch.setattr(merge_queue, "branch_in_base", lambda r: (seen.append(r["id"]), in_base)[1])
    iid = new_issue(conn, "PC 풀")
    _mr(conn, iid, "worktree-worktree-i20228-pan4", "failed", "2026-12-04T09:00:00")
    _mr(conn, iid, "worktree-i20228-p4-3", "merged", "2026-12-04T09:40:00")     # 다른 이름 브랜치로 착지
    _done(conn, iid)
    row = _note(conn, "merge_fail", f"머지 게이트 red: #{iid} worktree-worktree-i20228-pan4",
                url=f"{BASE}/merge", issue_id=iid)
    assert _res(conn, row) is want
    assert len(seen) == 1                       # 실패한 그 요청 하나만 잰다


def test_branch_in_base_is_not_asked_unless_the_request_failed(conn, monkeypatch):
    """보류·대기 중 요청은 화면도 해소로 안 접는다 — 브랜치 끝이 base 에 있어도 안 거두고 git 도 안 친다."""
    import merge_queue
    monkeypatch.setattr(merge_queue, "branch_in_base", lambda r: pytest.fail("git 을 쳤다"))
    iid = new_issue(conn, "머지 이슈")
    _mr(conn, iid, "i1-x", "held", "2026-12-04T09:00:00")
    row = _note(conn, "merge_fail", f"머지 보류: #{iid} i1-x", url=f"{BASE}/merge", issue_id=iid)
    assert _res(conn, row) is False


# 머지 갈래 알림 주소 — 맨 `/merge`(옛 행)와 `/merge?repo=<낱말>`(이슈 #20179 판 6 새 행)을 같이 읽는다

@pytest.mark.parametrize("url", [f"{BASE}/merge", f"{BASE}/merge?repo=edge", f"{BASE}/merge?pushed=1&repo=none",
                                 f"{BASE}/merge?repo=edge#x"])
def test_merge_notice_url_with_or_without_the_repo_query_is_retracted(conn, url):
    iid = new_issue(conn, "머지 이슈")
    _mr(conn, iid, "i1-x", "merged", "2026-12-04T09:00:00")
    row = _note(conn, "merge_fail", f"머지 실패: #{iid} i1-x", url=url, issue_id=iid)
    assert _res(conn, row) is True


@pytest.mark.parametrize("url", [f"{BASE}/merges", f"{BASE}/merge/7", f"{BASE}/merges?repo=edge", f"{BASE}/issues?next=/merge", ""])
def test_unrelated_urls_are_not_merge_notices(conn, url):
    iid = new_issue(conn, "머지 이슈")
    _mr(conn, iid, "i1-x", "merged", "2026-12-04T09:00:00")
    row = _note(conn, "merge_fail", f"머지 실패: #{iid} i1-x", url=url, issue_id=iid)
    assert _res(conn, row) is False


def test_merge_notice_sent_by_the_worker_is_retracted_end_to_end(conn, monkeypatch):
    """실제 발송 주소(`merge_worker._notify` → 원장 → `retract.resolved`) 왕복 — 시험이 손으로 맨 주소를 꽂지 않는다."""
    import merge_worker
    monkeypatch.setattr(notify, "_dispatch", lambda n: True)
    iid = new_issue(conn, "머지 이슈")
    _mr(conn, iid, "i1-x", "failed", "2026-12-04T09:00:00")
    merge_worker._notify({"id": 1, "issue_id": iid, "branch": "i1-x", "repo": "edge"}, "머지 실패", "빨강")
    row = dict(conn.execute("SELECT * FROM notification WHERE issue_id=? ORDER BY id DESC", (iid,)).fetchone())
    assert row["url"].endswith("/merge?repo=edge")
    row["at"] = "2026-12-04T09:30:00"
    assert _res(conn, row) is False
    conn.execute("UPDATE merge_request SET state='merged' WHERE branch='i1-x'")
    conn.commit()
    assert _res(conn, row) is True


# 판정 없음 — 늘 거짓(모르면 거두지 않는다)

def test_shapes_without_a_verdict_are_never_resolved(conn):
    iid = new_issue(conn, "이슈")
    _mr(conn, iid, "i1-x", "merged", "2026-12-04T09:00:00")
    _mr(conn, iid, "i1-x", "waiting", "2026-12-04T10:05:00")    # 「다시 등록」 조건도 참이다
    agents = {"ffff0000": "working"}
    rows = [
        # 여러 결정을 묶은 결정 알림(url /decisions)
        _note(conn, "decision", "🧭 보류 재고 3건", url=f"{BASE}/decisions"),
        # push 실패(이슈 없음)
        _note(conn, "blocked", "⚠ edge push 실패", url=f"{BASE}/merge"),
        # 머지된 뒤의 실패 — 머지 요청은 merged 라 머지 판정으로는 「해소」로 읽힌다(spec 편차, 보고 참조)
        _note(conn, "blocked", f"push 실패: #{iid} i1-x", url=f"{BASE}/merge", issue_id=iid),
        _note(conn, "blocked", f"배포 실패: #{iid} i1-x", url=f"{BASE}/merge", issue_id=iid),
        # 머지 확인 불가(merge_uncertain)
        _note(conn, "blocked", f"머지 확인 불가: #{iid} i1-x", url=f"{BASE}/merge", issue_id=iid,
              dedup="merge_uncertain:7"),
        # 실행기 꺼짐
        _note(conn, "watch_fail", "실행기 꺼짐: lg (x1)", url=f"{BASE}/infra"),
        # 팀 큐 blocked
        _note(conn, "blocked", "팀 큐 정지: 제출 #3 (edge)", url=f"{BASE}/merge"),
        # 거두기 종류 밖
        _note(conn, "launch_blocked", f"발사 막힘: #{iid}", url=f"{BASE}/issues/{iid}", issue_id=iid),
        _note(conn, "session_end", f"■ 세션 종료: #{iid}", dedup="session_end:ffff0000", issue_id=iid),
    ]
    _done(conn, iid)                                            # 이슈가 닫혔어도 판정 없는 모양은 그대로다
    for row in rows:
        assert _res(conn, row, agents) is False, row["title"]


# ── Task 5: 쓸기 ───────────────────────────────────────────────────────────────

import json  # noqa: E402

import notify  # noqa: E402


@pytest.fixture
def clears(monkeypatch):
    """켠 발송처 `ntfy` 에 기록기 거두기 함수를 꽂는다. `ok` 를 바꿔 실패를 흉내 낸다."""
    rec = {"calls": [], "ok": True}
    monkeypatch.setenv("WATCHDOG_NOTIFY_SINKS", "ntfy")
    monkeypatch.setattr(notify, "_CLEARERS", {"ntfy": lambda seq: rec["calls"].append(seq) or rec["ok"]})
    return rec


def _start(conn, value):
    tracker.setting_set(conn, retract.FROM_KEY, str(value))


def _cleared(conn, nid):
    return conn.execute("SELECT cleared_at FROM notification WHERE id=?", (nid,)).fetchone()["cleared_at"]


def _answered_decision(conn, **kw):
    """답이 난 결정을 가리키는 알림 행 하나(해소됨)."""
    iid = new_issue(conn, "결정 이슈")
    did = _decision(conn, iid, state="answered")
    return _note(conn, "decision", f"🧭 결정 필요: #{iid} x", url=f"{BASE}/decisions?d={did}", issue_id=iid, **kw)


def test_sweep_does_nothing_without_a_clearer_for_an_enabled_sink(conn, monkeypatch):
    monkeypatch.setenv("WATCHDOG_NOTIFY_SINKS", "discord")
    monkeypatch.setattr(notify, "_CLEARERS", {"ntfy": lambda seq: True})   # 켜지 않은 발송처의 거두기는 안 친다
    _answered_decision(conn)
    assert retract.sweep(conn, now=NOW, agents_state={}) == []
    assert tracker.setting_get(conn, retract.FROM_KEY, "") == ""


def test_first_sweep_records_the_start_point_and_returns(conn, clears):
    row = _answered_decision(conn)
    lines = retract.sweep(conn, now=NOW, agents_state={})
    assert tracker.setting_get(conn, retract.FROM_KEY, "") == str(row["id"])
    assert clears["calls"] == [] and _cleared(conn, row["id"]) is None and len(lines) == 1
    retract.sweep(conn, now=NOW, agents_state={})          # 표지 없는 옛 행은 시작점 뒤가 아니라 그대로다
    assert clears["calls"] == []


def test_sweep_clears_only_resolved_marked_rows_in_window(conn, clears):
    _start(conn, 0)
    old = _answered_decision(conn)
    _start(conn, old["id"])                                 # 시작점 이전 행(표지 없음)
    good = _answered_decision(conn)
    unsent = _answered_decision(conn, sent=0)
    gated = _answered_decision(conn, sent=0, gate="mute")       # 사람이 끈 종류 — 시스템이 막은 행(SYSTEM_GATES)과 다르다
    stale = _answered_decision(conn, at="2026-11-26T10:00:00")      # 7일 넘었다
    other = _note(conn, "session_end", "■ 세션 종료: #1 x")         # 거두기 종류 밖
    iid = new_issue(conn, "열린 결정")
    pending = _note(conn, "decision", f"🧭 결정 필요: #{iid} y",
                    url=f"{BASE}/decisions?d={_decision(conn, iid)}", issue_id=iid)   # 아직 안 풀렸다
    lines = retract.sweep(conn, now=NOW, agents_state={})
    assert clears["calls"] == [f"n{good['id']}"]
    assert _cleared(conn, good["id"]) == NOW and len(lines) == 1
    for r in (old, unsent, gated, stale, other, pending):
        assert _cleared(conn, r["id"]) is None
    retract.sweep(conn, now=NOW, agents_state={})          # 거둔 행은 다시 안 친다
    assert clears["calls"] == [f"n{good['id']}"]


def test_failed_clear_is_retried_next_sweep(conn, clears):
    _start(conn, 0)
    row = _answered_decision(conn)
    clears["ok"] = False
    retract.sweep(conn, now=NOW, agents_state={})
    assert _cleared(conn, row["id"]) is None
    clears["ok"] = True
    retract.sweep(conn, now=NOW, agents_state={})
    assert clears["calls"] == [f"n{row['id']}"] * 2 and _cleared(conn, row["id"]) == NOW


def test_one_row_error_skips_only_that_row(conn, clears, monkeypatch):
    _start(conn, 0)
    bad, good = _answered_decision(conn), _answered_decision(conn)
    real = retract.resolved

    def flaky(c, row, now, agents, *rest):
        if row["id"] == bad["id"]:
            raise RuntimeError("행 하나 고장")
        return real(c, row, now, agents, *rest)
    monkeypatch.setattr(retract, "resolved", flaky)
    lines = retract.sweep(conn, now=NOW, agents_state={})
    assert clears["calls"] == [f"n{good['id']}"] and _cleared(conn, bad["id"]) is None
    assert any("행 하나 고장" in ln for ln in lines)


def test_all_enabled_clearers_must_succeed_and_errors_are_contained(conn, monkeypatch):
    """켠 거두기 함수가 둘이면 둘 다 거둬야 거둔 것이다(이슈 #2406) — 하나(ntfy)가 실패하면 다음 tick 이 다시 쏜다. 앞 행에서
    실패해 이번 쓸기에서 빠진 발송처가 있으면 뒤 행도 거둔 것으로 적지 않는다."""
    _start(conn, 0)
    rows = [_answered_decision(conn) for _ in range(2)]
    seqs = [f"n{r['id']}" for r in rows]
    calls = []

    def boom(seq):
        raise OSError("닿지 않음")
    monkeypatch.setenv("WATCHDOG_NOTIFY_SINKS", "a,b,discord")
    monkeypatch.setattr(notify, "_CLEARERS", {"a": boom, "b": lambda seq: calls.append(seq) or True})
    retract.sweep(conn, now=NOW, agents_state={})
    assert calls == seqs and all(_cleared(conn, r["id"]) is None for r in rows)
    monkeypatch.setattr(notify, "_CLEARERS", {"a": lambda seq: True, "b": lambda seq: calls.append(seq) or True})
    retract.sweep(conn, now=NOW, agents_state={})
    assert calls == seqs * 2 and all(_cleared(conn, r["id"]) == NOW for r in rows)


def test_sweep_reads_agents_state_file_when_not_given(conn, clears, monkeypatch, tmp_path):
    import config
    path = tmp_path / "agents-state.json"
    path.write_text(json.dumps({"0a1b2c3d": "working"}), encoding="utf-8")
    monkeypatch.setattr(config, "AGENTS_STATE_PATH", str(path))
    _start(conn, 0)
    iid = new_issue(conn, "막힌 이슈")
    row = _note(conn, "blocked", f"⏸ 세션 막힘: #{iid} x", dedup="blocked:0a1b2c3d", issue_id=iid)
    retract.sweep(conn, now=NOW)
    assert _cleared(conn, row["id"]) == NOW


def test_failing_clearer_is_not_called_again_in_the_same_sweep(conn, clears):
    """거두기가 한 번 실패(False·예외)하면 이번 쓸기에서는 그 발송처를 더 안 친다 — 서버가 죽었을 때 행마다 시한을
    기다리지 않는다. 남은 행은 다음 tick 이 다시 본다."""
    _start(conn, 0)
    rows = [_answered_decision(conn) for _ in range(3)]
    clears["ok"] = False
    retract.sweep(conn, now=NOW, agents_state={})
    assert clears["calls"] == [f"n{rows[0]['id']}"]
    assert all(_cleared(conn, r["id"]) is None for r in rows)
    clears["ok"] = True
    retract.sweep(conn, now=NOW, agents_state={})
    assert all(_cleared(conn, r["id"]) == NOW for r in rows)


def test_raising_clearer_is_dropped_for_the_rest_of_the_sweep(conn, monkeypatch):
    _start(conn, 0)
    rows = [_answered_decision(conn) for _ in range(2)]
    calls = []

    def boom(seq):
        calls.append(seq)
        raise OSError("닿지 않음")
    monkeypatch.setenv("WATCHDOG_NOTIFY_SINKS", "ntfy")
    monkeypatch.setattr(notify, "_CLEARERS", {"ntfy": boom})
    retract.sweep(conn, now=NOW, agents_state={})
    assert calls == [f"n{rows[0]['id']}"]


def test_sweep_caps_clear_attempts(conn, clears, monkeypatch):
    monkeypatch.setattr(retract, "MAX_PER_SWEEP", 2)
    _start(conn, 0)
    rows = [_answered_decision(conn) for _ in range(3)]
    retract.sweep(conn, now=NOW, agents_state={})
    assert clears["calls"] == [f"n{rows[0]['id']}", f"n{rows[1]['id']}"]
    assert _cleared(conn, rows[2]["id"]) is None
    retract.sweep(conn, now=NOW, agents_state={})
    assert _cleared(conn, rows[2]["id"]) == NOW


# ── 거둔 행은 dedup 에 안 센다(notify._seen) ────────────────────────────────────

def test_cleared_row_does_not_dedup_the_next_emit(conn, monkeypatch):
    """`blocked:<bg>` 같은 30일 dedup — 거둔 뒤 같은 세션이 다시 막히면 폰에 다시 가야 한다."""
    from helpers import capture_notes
    sent = capture_notes(monkeypatch)
    ok, gate = notify.emit_detail("blocked", "⏸ 세션 막힘: x", prio=4, dedup="blocked:0a1b2c3d",
                                  now="2026-12-04T10:00:00", conn=conn)
    assert ok and gate == ""
    conn.execute("UPDATE notification SET cleared_at=? WHERE dedup='blocked:0a1b2c3d'", (NOW,))
    conn.commit()
    ok, gate = notify.emit_detail("blocked", "⏸ 세션 막힘: x", prio=4, dedup="blocked:0a1b2c3d",
                                  now="2026-12-04T11:00:00", conn=conn)
    assert (ok, gate) == (True, "") and len(sent) == 2


def test_uncleared_row_still_dedups(conn, monkeypatch):
    from helpers import capture_notes
    sent = capture_notes(monkeypatch)
    notify.emit_detail("blocked", "⏸ 세션 막힘: x", prio=4, dedup="blocked:0a1b2c3d",
                       now="2026-12-04T10:00:00", conn=conn)
    ok, gate = notify.emit_detail("blocked", "⏸ 세션 막힘: x", prio=4, dedup="blocked:0a1b2c3d",
                                  now="2026-12-04T11:00:00", conn=conn)
    assert (ok, gate) == (False, "dedup") and len(sent) == 1


def test_cleared_row_is_ignored_by_every_seen_branch(conn):
    """`_seen` 의 두 갈래(sent_only·기본) 모두 거둔 행을 안 센다."""
    _note(conn, "blocked", "x", dedup="d:1", at="2026-12-04T10:00:00")
    conn.execute("UPDATE notification SET cleared_at=? WHERE dedup='d:1'", (NOW,))
    conn.commit()
    at = "2026-12-04T11:00:00"
    assert notify._seen(conn, "d:1", at) is False
    assert notify._seen(conn, "d:1", at, sent_only=True) is False


# ── 확인 요청(report_ask) 해소 판정과 시스템이 막은 할 일 행(이슈 #20072, 판단 15·21) ──────────

def _at(minutes):
    """`AT` 에서 분만큼 민 원장 꼴 시각."""
    return (datetime.datetime.fromisoformat(AT) + datetime.timedelta(minutes=minutes)).isoformat(timespec="seconds")


def _chat(conn, iid, created, state="sent"):
    conn.execute("INSERT INTO issue_session_chat(issue_id,sid,mid,mode,text,created,state) VALUES(?,?,?,?,?,?,?)",
                 (iid, "ffff0000-sid", "m1", "session", "봤어요", created, state))
    conn.commit()


def _ask(conn, iid, **kw):
    return _note(conn, "report_ask", f"#{iid} 고쳤습니다 — 봐 주세요", url=f"{BASE}/issues/{iid}", issue_id=iid, **kw)


def test_report_ask_is_a_retract_kind():
    assert "report_ask" in retract.RETRACT_KINDS
    assert set(retract.RETRACT_KINDS) == set(notify.TODO_KINDS)


def test_report_ask_resolved_by_chat(conn):
    iid = new_issue(conn, "확인 요청")
    row = _ask(conn, iid)
    _chat(conn, iid, _at(-1))                                   # 알림 앞 글은 답이 아니다
    _chat(conn, iid, _at(1), state="failed")                    # 전달 안 된 글도 아니다
    assert _res(conn, row) is False
    _chat(conn, iid, _at(1))
    assert _res(conn, row) is True


def test_report_ask_resolved_by_view(conn):
    iid = new_issue(conn, "확인 요청")
    row = _ask(conn, iid)
    conn.execute("INSERT INTO issue_seen(issue_id,user_id,seen_at) VALUES(?,?,?)", (iid, 1, _at(-2)))
    conn.commit()
    assert _res(conn, row) is False                             # 알림 앞에 연 것은 안 친다
    conn.execute("UPDATE issue_seen SET seen_at=? WHERE issue_id=?", (_at(2), iid))
    conn.commit()
    assert _res(conn, row) is True


def test_report_ask_resolved_by_reopening_an_issue_seen_before(conn):
    """전에 연 이슈에 온 확인 요청 — 다시 열면 해소다. 열람 기록은 새 리포트가 없으면 안 쓰지만(#20060) 안 닫힌 확인 요청이 있으면 쓴다."""
    iid = new_issue(conn, "확인 요청")
    tracker.seen_mark(conn, iid, 1, at=_at(-2))
    row = _ask(conn, iid)
    assert _res(conn, row) is False
    tracker.seen_mark(conn, iid, 1, at=_at(2))
    assert _res(conn, row) is True
    assert tracker.seen_get(conn, iid, 1) == _at(2)
    tracker.seen_mark(conn, iid, 1, at=_at(3))                  # 그 요청 뒤에 이미 열었다 — 또 쓰지 않는다
    assert tracker.seen_get(conn, iid, 1) == _at(2)


def test_report_ask_resolved_by_done_issue(conn):
    iid = new_issue(conn, "확인 요청")
    row = _ask(conn, iid)
    assert _res(conn, row) is False
    _done(conn, iid)
    assert _res(conn, row) is True


def test_report_ask_without_issue_never_resolves(conn):
    iid = new_issue(conn, "다른 이슈")
    _chat(conn, iid, _at(1))
    conn.execute("INSERT INTO issue_seen(issue_id,user_id,seen_at) VALUES(?,?,?)", (iid, 1, _at(2)))
    conn.commit()
    row = _note(conn, "report_ask", "봐 주세요", url=f"{BASE}/issues")
    assert _res(conn, row) is False


def test_sweep_marks_quiet_gated_todo_without_clearers(conn, clears):
    _start(conn, 0)
    quiet = _answered_decision(conn, sent=0, gate="quiet")
    muted = _answered_decision(conn, sent=0, gate="mute")
    good = _answered_decision(conn)
    lines = retract.sweep(conn, now=NOW, agents_state={})
    assert clears["calls"] == [f"n{good['id']}"]                # 나간 알림이 없는 행에는 거두기를 안 쏜다
    assert _cleared(conn, quiet["id"]) == NOW and _cleared(conn, good["id"]) == NOW
    assert _cleared(conn, muted["id"]) is None                  # 사람이 막은 행은 후보가 아니다
    assert len(lines) == 2


@pytest.mark.parametrize("gate", retract.SYSTEM_GATES)
def test_system_gated_rows_ignore_clearer_failure_and_cap(conn, clears, monkeypatch, gate):
    """시스템이 막은 행은 거두기를 안 쏘므로 거두기 실패·`MAX_PER_SWEEP` 에 묶이지 않는다."""
    assert retract.SYSTEM_GATES == ("quiet", "burst", "backoff", "dedup")
    monkeypatch.setattr(retract, "MAX_PER_SWEEP", 1)
    clears["ok"] = False
    _start(conn, 0)
    sent = [_answered_decision(conn) for _ in range(2)]
    held = _answered_decision(conn, sent=0, gate=gate)
    retract.sweep(conn, now=NOW, agents_state={})
    assert clears["calls"] == [f"n{sent[0]['id']}"]
    assert [_cleared(conn, r["id"]) for r in sent] == [None, None]
    assert _cleared(conn, held["id"]) == NOW


def test_sweep_skips_unresolved_system_gated_rows(conn, clears):
    _start(conn, 0)
    iid = new_issue(conn, "확인 요청")
    row = _ask(conn, iid, sent=0, gate="quiet")
    retract.sweep(conn, now=NOW, agents_state={})
    assert _cleared(conn, row["id"]) is None
    _chat(conn, iid, _at(1))
    retract.sweep(conn, now=NOW, agents_state={})
    assert _cleared(conn, row["id"]) == NOW and clears["calls"] == []


# ── 챙길 차례(이슈 #20147 규칙 하) — refs 에 실은 이슈가 모두 챙겨졌을 때만 ─────────────────────────────

def _recheck_note(conn, refs):
    cur = conn.execute("INSERT INTO notification(at,kind,title,url,sent,refs) VALUES(?,?,?,?,?,?)",
                       (AT, "recheck", "챙길 이슈 2건", f"{BASE}/issues#wf-g-me", 1, json.dumps(refs)))
    conn.commit()
    return dict(conn.execute("SELECT * FROM notification WHERE id=?", (cur.lastrowid,)).fetchone())


def _hold(conn, iid, until, note=""):
    conn.execute("UPDATE issue SET archived_until=?, wait_since='2026-11-20', wait_note=? WHERE id=?", (until, note, iid))
    conn.commit()


def test_recheck_resolves_when_every_issue_is_taken_care_of(conn):
    assert "recheck" in retract.RETRACT_KINDS
    a, b = new_issue(conn, "가"), new_issue(conn, "나")
    _hold(conn, a, "2026-12-04")
    _hold(conn, b, "2026-12-04")
    row = _recheck_note(conn, {"recheck": {str(a): "2026-12-04", str(b): "2026-12-04"}})
    _done(conn, a)
    assert _res(conn, row) is False                         # 하나 닫힘, 하나 그대로
    _hold(conn, b, "2026-12-11")
    assert _res(conn, row) is True                          # 날짜를 다시 잡았다
    _hold(conn, b, "2026-12-04", note="글만 고침")
    assert _res(conn, row) is False                         # 글만 고친 것은 챙긴 것이 아니다
    conn.execute("UPDATE issue SET archived_until=NULL, wait_since='', wait_note='' WHERE id=?", (b,))
    conn.commit()
    assert _res(conn, row) is True                          # 날짜를 지웠다
    conn.execute("DELETE FROM issue WHERE id=?", (a,))
    conn.commit()
    assert _res(conn, row) is True                          # 행이 없어도 챙긴 것


def test_recheck_without_refs_is_never_resolved(conn):
    for refs in ({}, {"recheck": {}}, {"recheck": ["1"]}, {"recheck": {"x": "2026-12-04"}}):
        assert _res(conn, _recheck_note(conn, refs)) is False


def test_report_ask_is_not_cleared_by_a_scheduled_send():
    """예약 발송(이슈 #20289, `via='sched'`)은 관제소가 예약대로 보낸 글이라 사람이 리포트를 봤다는 증거가 아니다."""
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "리포트", size="S")
        row = {"issue_id": iid, "at": "2026-12-10T09:00:00"}
        cid = tracker.add_session_chat(conn, iid, "s", "c0000b001", "socket", "09시 예약", [], via="sched")
        conn.execute("UPDATE issue_session_chat SET created='2026-12-10T09:30:00' WHERE id=?", (cid,))
        conn.commit()
        assert retract._report_ask(conn, row) is False
        tracker.add_session_chat(conn, iid, "s", "c0000b002", "socket", "사람 글", [])
        assert retract._report_ask(conn, row) is True
    finally:
        conn.close()
