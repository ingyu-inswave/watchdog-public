"""세션 ↔ 이슈 연결(이슈 #378) — 한 판의 그물을 한 파일에 모은다.

`origin` 이 지키는 것은 두 가지다: 손으로 띄운 세션이 ① 무인 정리로 죽지
않고 ② 판정 큐를 채우지 않는다. 둘 다 깨져도 증상이 "안 돈다"가 아니라
"조용히 사라진다/쌓인다"라 통과만으로는 못 믿는다 — Step 5 의 변이 주입까지
해야 이 파일이 그물이 된다."""
import datetime as dt
import importlib.machinery
import importlib.util
import json
import os
import pathlib
import sqlite3
import subprocess
import threading
import urllib.error
import urllib.request

import pytest

import batch
import claude_run
import console
import issues
import tracker
import verdict
from helpers import LiveConsole, fake_sessions, skip_without_claude_home


def _conn():
    return tracker.connect()


def _mk(conn, title="이슈"):
    return tracker.create(conn, title, size="M")


def _attach_row(conn, iid, bg_id, created, origin="attach", attached_at="2026-09-07T11:00:00"):
    """붙인 세션 행을 직접 넣는다 — Task 2 의 attach_session 이 아직 없다."""
    conn.execute(
        "INSERT INTO issue_session(issue_id,tmux,claude_sid,created,bg_id,"
        "origin,attached_at) VALUES(?,?,?,?,?,?,?)",
        (iid, f"손 세션 {bg_id}", "", created, bg_id, origin, attached_at))
    conn.commit()


def test_existing_rows_default_to_launch():
    """옛 행은 발사분이다 — 마이그레이션이 기본값을 준다."""
    conn = _conn()
    iid = _mk(conn)
    tracker.add_session(conn, iid, "i1x1", "", "aaaa1111")
    row = conn.execute("SELECT origin, attached_at FROM issue_session"
                       " WHERE bg_id='aaaa1111'").fetchone()
    conn.close()
    assert row["origin"] == "launch"
    assert row["attached_at"] == ""


def test_attached_session_is_not_swept():
    """붙인 세션은 15분 자동 정리 화이트리스트에 안 든다 — 사람이 직접 띄운 세션은 마치고 하루
    조용할 때만 멈춘다(이슈 #20055, `docs/sessions.md`)."""
    conn = _conn()
    iid = _mk(conn)
    tracker.add_session(conn, iid, "i1x1", "", "aaaa1111")
    _attach_row(conn, iid, "bbbb2222", tracker._now())
    owned = tracker.owned_bg_ids(conn)
    conn.close()
    assert "aaaa1111" in owned, "발사분은 여전히 정리 대상이다"
    assert "bbbb2222" not in owned, "붙인 세션이 15분 정리 대상이 되었다"


def test_attached_session_not_in_verdict_queue():
    """판정 큐는 발사분만 센다 — 붙인 세션은 사람이 이미 결과를 봤다."""
    conn = _conn()
    iid = _mk(conn)
    tracker.add_session(conn, iid, "i1x1", "", "aaaa1111")
    _attach_row(conn, iid, "bbbb2222", tracker._now())
    rows = tracker.pending_verdicts(conn)
    n = tracker.pending_verdicts_count(conn)
    conn.close()
    assert [r["bg_id"] for r in rows] == ["aaaa1111"]
    assert n == 1


def test_rounds_ordered_by_start_time_not_insert_order():
    """나중에 붙였어도 먼저 시작한 세션이 앞 회차다 — 회차 번호는 실제 시작
    순서를 따른다(`ORDER BY id DESC` 면 붙인 세션이 늘 최신 회차가 된다)."""
    conn = _conn()
    iid = _mk(conn)
    conn.execute(
        "INSERT INTO issue_session(issue_id,tmux,claude_sid,created,bg_id,origin)"
        " VALUES(?,?,?,?,?,?)",
        (iid, "늦게 발사", "", "2026-09-07T10:00:00", "bbbb2222", "launch"))
    conn.commit()
    _attach_row(conn, iid, "aaaa1111", "2026-09-07T08:00:00")
    rows = tracker.sessions_for(conn, iid)
    conn.close()
    assert [r["bg_id"] for r in rows] == ["bbbb2222", "aaaa1111"], \
        "sessions_for 는 새것부터다 — 시작 시각 기준"


def test_session_meta_reads_live_agents():
    """살아 있는 세션은 목록에서 읽는다 — startedAt 은 epoch ms 다."""
    agents = {"aaaa1111": {"sid": "aaaa1111-2222-3333-4444-555566667777",
                           "name": "spa performance audit",
                           "startedAt": "1788737764988"}}
    m = claude_run.session_meta("aaaa1111", agents)
    assert m["sid"].startswith("aaaa1111-")
    assert m["name"] == "spa performance audit"
    assert len(m["started"]) == 19 and m["started"][10] == "T"


def test_session_meta_leaves_started_empty_when_the_list_has_no_start_time():
    """목록 행에 `startedAt` 이 없으면 **빈 값**이다 — 1970 이 아니다.

    `int(a.get("startedAt") or 0)` 은 「모름」을 epoch 0 으로 접었고, 그
    결과 문자열('1970-01-01T09:00:00')은 **참**이라 `attach_session` 의
    `meta.get("started") or _now()` 폴백이 안 걸렸다(최종 리뷰 Important 3).
    `parse_agents` 가 없는 키를 `""` 로 정규화하므로 이건 드문 갈래가 아니라
    커밋 훅이 도는 세션을 붙일 때마다 지나는 자리다."""
    rows = claude_run.parse_agents(json.dumps(
        [{"id": "aaaa1111", "sessionId": "s-1", "name": "n"}]))   # startedAt 없음
    assert rows[0]["startedAt"] == "", "전제: 없는 키는 빈 문자열로 정규화된다"
    m = claude_run.session_meta("aaaa1111", {r["id"]: r for r in rows})
    assert m["started"] == "", f"1970 으로 접혔다: {m['started']}"
    assert m["sid"] == "s-1" and m["name"] == "n", "나머지 칸은 그대로 온다"


def test_attaching_a_running_session_without_a_start_time_lands_at_now(
        monkeypatch):
    """시작 시각을 모르는 **도는** 세션을 붙이면 `created` 가 '지금'이다.

    1970 이 박히면 세 가지가 한꺼번에 어긋난다 — `sessions_for` 의
    `ORDER BY created DESC` 에서 **가장 새 세션이 회차 1** 로 뒤집히고,
    회차 카드가 1970 을 그리고, `commits_in_session` 의 경계가 1970 부터라
    다음 회차 전의 커밋을 통째로 삼킨다(spec §2.1 이 금지한 드리프트).
    폴백은 `attach_session` 에 이미 있었고 막힌 건 그 앞이었다."""
    raw = json.dumps([{"id": "aaaa1111", "sessionId": "aaaa1111-2222-3333",
                       "name": "이름만 있는 세션", "kind": "background",
                       "cwd": "~", "state": "working", "status": "s"}])
    monkeypatch.setattr(issues.dispatch, "agents",
                        lambda: claude_run.parse_agents(raw))
    monkeypatch.setattr(issues.claude_run, "rename_session",
                        lambda bg, no, jobs_dir=None: True)
    conn = _conn()
    iid = _mk(conn, "도는데 시작 시각이 없다")
    conn.execute(
        "INSERT INTO issue_session(issue_id,tmux,claude_sid,created,bg_id,origin)"
        " VALUES(?,?,?,?,?,?)",
        (iid, "먼저 발사", "", "2026-09-07T08:00:00", "bbbb2222", "launch"))
    conn.commit()
    before = tracker._now()
    conn.close()
    code, text = issues.handle_attach_api(iid, "aaaa1111", "attach", "")
    assert code == 200, text
    conn = _conn()
    rows = tracker.sessions_for(conn, iid)
    conn.close()
    got = [r for r in rows if r["bg_id"] == "aaaa1111"][0]
    assert not got["created"].startswith("1970"), \
        f"created 가 epoch 으로 박혔다: {got['created']}"
    assert got["created"] >= before, "모르면 '지금'으로 떨어진다"
    assert rows[0]["bg_id"] == "aaaa1111", \
        "1970 이 박히면 방금 붙인 세션이 맨 뒤(회차 1)로 뒤집힌다"


def test_session_meta_falls_back_to_jobs_state(tmp_path, monkeypatch):
    """끝난 세션은 CLI 가 남긴 state.json 에서 읽는다. **createdAt 은 UTC 라
    로컬로 바꾼다** — 안 바꾸면 회차 경계가 9시간 어긋난다."""
    # createdAt 은 **지금 기준**으로 만든다 — 고정 문자열("2026-09-07T…Z")은
    # `JOBS_FRESH_DAYS`(7일) 창이 달력을 따라 닫히며 만료돼, 코드 변경 0건으로
    # None 을 돌려줬다(2026-09-14, 머지 큐 370 정지). 창의 소유는 별개 테스트다.
    created = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=1)
               ).replace(microsecond=760000)
    created_z = created.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    d = tmp_path / "bbbb2222"
    d.mkdir()
    (d / "state.json").write_text(json.dumps({
        "sessionId": "bbbb2222-1111-2222-3333-444455556666",
        "name": "db tool integration brainstorm",
        "createdAt": created_z}), encoding="utf-8")
    monkeypatch.setattr(claude_run, "JOBS_DIR", str(tmp_path))
    m = claude_run.session_meta("bbbb2222")
    assert m["sid"] == "bbbb2222-1111-2222-3333-444455556666", \
        "죽은 세션의 claude_sid 가 빈 값이면 회차 카드의 「대화」 링크가 " \
        "조용히 사라진다 — 자가 치유 분기는 살아 있는 세션에만 먹는다"
    assert m["name"] == "db tool integration brainstorm"
    utc_naive = created.replace(tzinfo=None).isoformat(timespec="seconds")
    local = claude_run._local_iso(created)
    if local != utc_naive:          # UTC 머신에선 둘이 같아 구분이 없다
        assert m["started"] != utc_naive, "UTC 를 그대로 넣었다"
    assert m["started"] == local


def test_session_meta_returns_none_for_unknown():
    """확인 못 한 id8 은 None — 부르는 쪽이 붙이기를 거절한다(id 재사용)."""
    assert claude_run.session_meta("cccc3333", {}) is None
    assert claude_run.session_meta("not-hex!", {}) is None


def test_attach_and_detach_roundtrip():
    conn = _conn()
    iid = _mk(conn)
    meta = {"sid": "aaaa1111-2222-3333-4444-555566667777",
            "name": "spa performance audit", "started": "2026-09-07T08:00:00"}
    sid_row = tracker.attach_session(conn, iid, "aaaa1111", meta)
    assert sid_row > 0
    rows = tracker.sessions_for(conn, iid)
    assert rows[0]["origin"] == "attach"
    assert rows[0]["created"] == "2026-09-07T08:00:00", "created 는 세션 시작 시각"
    assert rows[0]["attached_at"], "붙인 시각이 비었다"
    assert rows[0]["claude_sid"].startswith("aaaa1111-")
    assert tracker.detach_session(conn, "aaaa1111", iid) == 1
    assert tracker.sessions_for(conn, iid) == []
    conn.close()


def test_attach_is_idempotent_for_same_pair():
    """같은 (세션, 이슈)를 두 번 붙여도 행은 하나다 — 커밋 훅이 커밋마다 돈다."""
    conn = _conn()
    iid = _mk(conn)
    meta = {"sid": "", "name": "x", "started": "2026-09-07T08:00:00"}
    a = tracker.attach_session(conn, iid, "aaaa1111", meta)
    b = tracker.attach_session(conn, iid, "aaaa1111", meta, origin="commit")
    rows = tracker.sessions_for(conn, iid)
    conn.close()
    assert a == b and len(rows) == 1
    assert rows[0]["origin"] == "attach", "먼저 붙은 출처를 덮지 않는다"


def test_primary_issue_is_the_earliest_attachment():
    """주 이슈 = attached_at 이 가장 이른 행. 발사분(빈 값)이 있으면 그것이다."""
    conn = _conn()
    a, b = _mk(conn, "먼저"), _mk(conn, "나중")
    meta = {"sid": "", "name": "x", "started": "2026-09-07T08:00:00"}
    tracker.attach_session(conn, b, "aaaa1111", meta)
    tracker.attach_session(conn, a, "aaaa1111", meta)
    got = tracker.issues_of_session(conn, "aaaa1111")
    conn.close()
    assert [r["issue_id"] for r in got] == [b, a], "먼저 붙인 것이 주 이슈"


def test_launch_row_wins_as_primary():
    conn = _conn()
    a, b = _mk(conn, "발사"), _mk(conn, "붙임")
    tracker.attach_session(conn, b, "aaaa1111",
                           {"sid": "", "name": "x", "started": "2026-09-07T08:00:00"})
    tracker.add_session(conn, a, "i1x1", "", "aaaa1111")
    got = tracker.issues_of_session(conn, "aaaa1111")
    conn.close()
    assert got[0]["issue_id"] == a, "발사분이 주 이슈다(attached_at 이 빈 값)"


def test_last_launch_session_survives_a_later_attach():
    """붙인 세션이 전체 최신 행이 되어도(발사보다 늦게 시작) `auto_next` 게이트는
    발사분의 값을 계속 봐야 한다 — 이슈 #378 회귀(브리프가 안 짚은 4개
    소비 지점: `issues.py:2737`·`issues.py:3959`·`batch.py:932`·`batch.py:1020`).
    `sessions_for(...)[0]` 을 그대로 auto_next 게이트에 쓰면, 붙인 행은
    `attach_session` 이 `auto_next` 를 안 채워 스키마 기본값 0 이라 다음 판
    자동발사가 조용히 꺼진다. `last_launch_session` 은 origin='launch' 만 보므로
    이 사고를 피한다."""
    conn = _conn()
    iid = _mk(conn)
    conn.execute(
        "INSERT INTO issue_session(issue_id,tmux,claude_sid,created,bg_id,"
        "origin,auto_next) VALUES(?,?,?,?,?,?,?)",
        (iid, "먼저 발사", "", "2026-09-07T08:00:00", "aaaa1111", "launch", 1))
    conn.commit()
    _attach_row(conn, iid, "bbbb2222", "2026-09-07T09:00:00")  # 발사보다 늦게 시작
    newest = tracker.sessions_for(conn, iid)[0]
    assert newest["bg_id"] == "bbbb2222", "전제: 붙인 세션이 전체 최신 행이다"
    assert not newest["auto_next"], "전제: 붙인 행은 auto_next 기본값 0"
    last_launch = tracker.last_launch_session(conn, iid)
    assert last_launch["bg_id"] == "aaaa1111"
    assert last_launch["auto_next"] == 1, \
        "발사분의 auto_next 가 여전히 보인다 — 이슈 #378 회귀 닫힘"
    conn.close()


def test_last_launch_session_empty_when_all_attached():
    """발사분이 하나도 없으면(전부 붙인 세션) 빈 dict — None 이 아니다(호출부
    네 곳 전부 `.get("auto_next")` 를 바로 쓴다)."""
    conn = _conn()
    iid = _mk(conn)
    _attach_row(conn, iid, "aaaa1111", "2026-09-07T08:00:00")
    assert tracker.last_launch_session(conn, iid) == {}
    conn.close()


def test_session_meta_survives_non_string_created_at(tmp_path, monkeypatch):
    """state.json 의 createdAt 이 문자열이 아니면(JSON 정수 등)
    `fromisoformat` 이 TypeError 를 던지는데, `ValueError` 만 잡던 except 가
    그걸 놓쳐 `session_meta` 가 그대로 크래시했다(코드리뷰 Important 1,
    재현: createdAt=12345 → 미포착 TypeError). **크래시하지 않는다**는 것이
    이 그물이 지키는 성질이고, 그건 그대로다.

    다만 반환값은 수리 라운드 1(Important 8, 7일 창)에서 dict → None 으로
    바뀌었다: 시작 시각을 못 읽으면 **신선도를 판정할 수 없고**, 판정 못 한
    것은 거절이 이 판의 방향이다(spec §2.4 fail-closed). 라이브 실데이터엔
    이 갈래가 없다 — `~/.claude/jobs/*/state.json` 539개 전부 문자열 ISO
    createdAt 이다(실측 2026-09-07)."""
    d = tmp_path / "cccc4444"
    d.mkdir()
    (d / "state.json").write_text(json.dumps({
        "sessionId": "cccc4444-1111-2222-3333-444455556666",
        "name": "n", "createdAt": 12345}), encoding="utf-8")
    monkeypatch.setattr(claude_run, "JOBS_DIR", str(tmp_path))
    assert claude_run.session_meta("cccc4444") is None, \
        "크래시도 아니고, 시작 시각을 모르는 세션을 붙이지도 않는다"


def test_attach_session_started_empty_falls_back_to_now():
    """`session_meta` 가 started="" 를 내도(파싱 실패 등) `attach_session`
    이 그 빈 문자열을 그대로 `created` 에 넣지 않는다 — `sessions_for` 는
    `ORDER BY created DESC` 라 빈 문자열이 그대로 들어가면 그 회차가 항상
    맨 뒤(가장 오래된 것)로 밀린다. `attach_session` 의 기존
    `meta.get("started") or _now()` 가 이미 막는다 — Important 1 을 고치며
    이 안전장치를 우회하지 않는지 확인한다(코드리뷰 수리 라운드 1 의
    "고친 뒤 상태" 요구)."""
    conn = _conn()
    iid = _mk(conn)
    before = tracker._now()
    got = tracker.attach_session(conn, iid, "aaaa1111",
                                 {"sid": "", "name": "x", "started": ""})
    after = tracker._now()
    row = tracker.sessions_for(conn, iid)[0]
    conn.close()
    assert got > 0
    assert row["created"] != "", "빈 문자열이 그대로 들어가면 회차가 맨 뒤로 밀린다"
    assert before <= row["created"] <= after, "알 수 없으면 지금 시각으로 떨어진다"


def test_attach_session_rejects_idea():
    """조각(kind='idea')엔 못 붙는다 — `None`, 행도 이벤트도 안 남는다
    (코드리뷰 Important 2). `issues_of_session` 이 조각을 가리는
    `issue_task` 뷰를 INNER JOIN 해, 조각이 주 이슈로 먼저 붙으면 그 행
    자체가 조인 결과에서 사라지는 사고(재현: 조각이 07:00 에 먼저 붙고
    진짜 이슈가 09:00 에 붙으면 `issues_of_session` 이 진짜 이슈만 낸다)를
    막는다."""
    conn = _conn()
    idea_iid = tracker.create(conn, "머릿속 조각", kind="idea")
    got = tracker.attach_session(conn, idea_iid, "aaaa1111",
                                 {"sid": "", "name": "x",
                                  "started": "2026-09-07T08:00:00"})
    rows = tracker.sessions_for(conn, idea_iid)
    conn.close()
    assert got is None
    assert rows == [], "거절이면 행도 안 남아야 한다"


def test_attach_session_rejects_missing_issue():
    """없는 이슈에도 `None` — kind 를 확인할 수 없으면 안전 쪽으로 접는다."""
    conn = _conn()
    got = tracker.attach_session(conn, 999999, "aaaa1111",
                                 {"sid": "", "name": "x",
                                  "started": "2026-09-07T08:00:00"})
    conn.close()
    assert got is None


def test_promotion_reveals_previously_attached_idea_row():
    """이미 저장된(조각에 붙은) 행은 승격 전엔 `issues_of_session` 에서
    빠지지만, 승격(kind idea→normal) 뒤엔 다시 나타난다 — `issue_task` 가
    살아 있는 뷰라 별도 마이그레이션 없이 즉시 반영된다(코드리뷰 Important
    2 의 두 번째 질문: "이미 붙어 있는 세션에 대해 조각이 나중에 승격되면
    저장된 행은 어떻게 되나").

    이 행은 새 가드가 생기기 **전**에 붙은 것을 흉내낸다 — 가드 이후엔
    `attach_session` 으로 조각에 못 붙으므로(위 test_attach_session_
    rejects_idea) raw INSERT 로 직접 넣는다(`_attach_row`), 옛 데이터·다른
    경로로 들어온 행을 대표."""
    conn = _conn()
    idea_iid = tracker.create(conn, "머릿속 조각", kind="idea")
    _attach_row(conn, idea_iid, "aaaa1111", "2026-09-07T08:00:00")
    before = tracker.issues_of_session(conn, "aaaa1111")
    assert before == [], "승격 전엔 조각이라 안 보인다(기존 동작, 이번 수리 대상 아님)"
    assert tracker.promote(conn, idea_iid), "승격 자체는 성공해야 한다"
    after = tracker.issues_of_session(conn, "aaaa1111")
    conn.close()
    assert [r["issue_id"] for r in after] == [idea_iid], \
        "승격 즉시 issue_task 뷰가 다시 이 행을 잡는다 — 데이터 이관 없이"


def _mk_state(tmp_path, bg_id, name, source="auto"):
    d = tmp_path / bg_id
    d.mkdir()
    (d / "state.json").write_text(json.dumps(
        {"name": name, "nameSource": source, "sessionId": f"{bg_id}-x",
         "createdAt": "2026-09-07T00:05:27.760Z", "tokens": 1234},
        ensure_ascii=False), encoding="utf-8")
    return d / "state.json"


def test_rename_prefixes_issue_number(tmp_path):
    p = _mk_state(tmp_path, "aaaa1111", "spa performance audit")
    assert claude_run.rename_session("aaaa1111", 378, str(tmp_path)) is True
    s = json.loads(p.read_text(encoding="utf-8"))
    assert s["name"] == "#378 spa performance audit"
    assert s["nameSource"] == "user", "auto 면 harness 가 제목을 다시 짓는다"
    assert s["tokens"] == 1234, "다른 칸을 잃었다 — 읽고-고치고-쓰기여야 한다"


def test_rename_replaces_existing_tag(tmp_path):
    """이미 붙은 `#N ` 은 걷어낸다 — `#1 #2 이름` 이 되면 안 된다."""
    p = _mk_state(tmp_path, "aaaa1111", "#12 spa performance audit")
    claude_run.rename_session("aaaa1111", 378, str(tmp_path))
    assert json.loads(p.read_text(encoding="utf-8"))["name"] == \
        "#378 spa performance audit"


def test_rename_is_quiet_when_state_missing(tmp_path):
    """job 디렉토리가 없어도(사용자가 지웠거나 relay 가 정리했거나) 예외를
    던지지 않는다 — 이름이 안 붙는 것과 연결이 없는 것은 다르다."""
    assert claude_run.rename_session("cccc3333", 378, str(tmp_path)) is False


def test_rename_rejects_invalid_bg_id(tmp_path):
    """`BG_ID_RE` 형식이 아니면 경로 조립 전에 거절한다 — 잘못된 문자열이
    파일시스템 경로로 흘러가지 않는지 확인한다. 호출 **전후 목록**을 비교한다 —
    conftest 의 `_isolate_session_chat` 이 빈 레지스트리 폴더(`sessions`)를 미리
    만들어 두므로(이슈 #841) 「비어 있다」가 아니라 「이 호출이 아무것도 안 늘렸다」를 잰다."""
    before = sorted(p.name for p in tmp_path.iterdir())
    assert claude_run.rename_session("not-hex!", 378, str(tmp_path)) is False
    assert sorted(p.name for p in tmp_path.iterdir()) == before, \
        "형식 검증에서 걸러지면 아무 경로도 만들면 안 된다"


def test_rename_is_quiet_when_state_malformed(tmp_path):
    """state.json 이 있어도 JSON 파싱이 깨지면(`json.load` 의 ValueError)
    크래시 대신 False — 손상된 파일은 건드리지 않고 그대로 둔다."""
    d = tmp_path / "aaaa1111"
    d.mkdir()
    p = d / "state.json"
    p.write_text("{not valid json", encoding="utf-8")
    assert claude_run.rename_session("aaaa1111", 378, str(tmp_path)) is False
    assert p.read_text(encoding="utf-8") == "{not valid json", \
        "읽기 실패 시 원본을 건드리면 안 된다"


def test_rename_falls_back_to_bg_id_when_name_empty(tmp_path):
    """name 이 빈 문자열이면 태그 뒤에 bg_id 를 붙인다 — 식별 가능한 문자열
    쪽이 빈 이름보다 낫다."""
    p = _mk_state(tmp_path, "aaaa1111", "")
    assert claude_run.rename_session("aaaa1111", 378, str(tmp_path)) is True
    assert json.loads(p.read_text(encoding="utf-8"))["name"] == \
        "#378 aaaa1111"


def test_rename_falls_back_to_bg_id_when_name_missing(tmp_path):
    """name 칸 자체가 없는(비정상) state.json 도 크래시하지 않는다."""
    d = tmp_path / "aaaa1111"
    d.mkdir()
    (d / "state.json").write_text(json.dumps(
        {"nameSource": "auto", "sessionId": "aaaa1111-x", "tokens": 1}),
        encoding="utf-8")
    assert claude_run.rename_session("aaaa1111", 378, str(tmp_path)) is True
    s = json.loads((d / "state.json").read_text(encoding="utf-8"))
    assert s["name"] == "#378 aaaa1111"
    assert s["tokens"] == 1, "다른 칸을 잃으면 안 된다"


def test_rename_leaves_original_intact_on_write_failure(tmp_path, monkeypatch):
    """`os.replace` 가 실패해도(디스크 풀 등) 원본 `state.json` 은 손상되지
    않는다 — 임시 파일에만 새 내용을 쓰고 원자적으로 교체하는 구조라야
    가능하다. 반쯤 쓰인 state.json 은 살아 있는 세션을 깬다."""
    p = _mk_state(tmp_path, "aaaa1111", "spa performance audit")
    original = p.read_text(encoding="utf-8")

    def _boom(src, dst):
        raise OSError("simulated disk full")

    monkeypatch.setattr(claude_run.os, "replace", _boom)
    assert claude_run.rename_session("aaaa1111", 378, str(tmp_path)) is False
    assert p.read_text(encoding="utf-8") == original, \
        "쓰기 실패 시 원본이 바뀌면 안 된다"
    assert not (tmp_path / "aaaa1111" / "state.json.tmp").exists(), \
        "실패 후 임시 파일이 남으면 안 된다"


def test_rename_is_quiet_when_issue_no_is_not_a_number(tmp_path):
    """이슈 번호가 정수로 안 바뀌면(`int()` 의 ValueError·TypeError) 크래시
    대신 False — 변환도 읽기와 같은 가드 안이어야 한다(코드리뷰 Important 1)."""
    p = _mk_state(tmp_path, "aaaa1111", "spa performance audit")
    original = p.read_text(encoding="utf-8")
    assert claude_run.rename_session("aaaa1111", "삼칠팔", str(tmp_path)) is False
    assert claude_run.rename_session("aaaa1111", None, str(tmp_path)) is False
    assert claude_run.rename_session("aaaa1111", ["378"], str(tmp_path)) is False
    assert p.read_text(encoding="utf-8") == original, \
        "변환에서 걸리면 파일을 건드리면 안 된다"


def test_rename_is_quiet_when_name_is_not_a_string(tmp_path):
    """`name` 칸이 문자열이 아니면(JSON 숫자·참거짓·배열) `_ISSUE_TAG.sub` 가
    TypeError 를 던진다 — 삼키고 False 다(코드리뷰 Important 1)."""
    d = tmp_path / "aaaa1111"
    d.mkdir()
    p = d / "state.json"
    for bad in (12345, True, ["spa performance audit"]):
        p.write_text(json.dumps({"name": bad, "nameSource": "auto"}),
                     encoding="utf-8")
        original = p.read_text(encoding="utf-8")
        assert claude_run.rename_session("aaaa1111", 378, str(tmp_path)) is False, \
            f"name={bad!r} 에서 예외가 새면 안 된다"
        assert p.read_text(encoding="utf-8") == original, \
            f"name={bad!r} — 변환에서 걸리면 파일을 건드리면 안 된다"


def test_rename_is_quiet_when_state_is_not_an_object(tmp_path):
    """JSON 으로는 멀쩡한데 최상위가 dict 가 아니면(배열·숫자·null·문자열)
    `state.get` 이 AttributeError 를 던진다 — 삼키고 False 다(코드리뷰
    Important 1). `json.load` 는 이 경우를 안 걸러 준다."""
    d = tmp_path / "aaaa1111"
    d.mkdir()
    p = d / "state.json"
    for raw in ('["spa performance audit"]', "42", "null", '"이름"'):
        p.write_text(raw, encoding="utf-8")
        assert claude_run.rename_session("aaaa1111", 378, str(tmp_path)) is False, \
            f"{raw} 에서 예외가 새면 안 된다"
        assert p.read_text(encoding="utf-8") == raw, \
            f"{raw} — 형식이 어긋난 파일을 건드리면 안 된다"


# ── Task 4: HTTP 라우트 + bin/issue-attach ────────────────────────────────

def test_attach_route_is_recognized():
    """허용목록(parse_issue_path)이 첫 관문이다 — 여기 'attach' 가 없으면
    is_attach_call 은 무조건 False 라 라우트 자체가 닿지 않는다(이슈 #107)."""
    assert console.is_attach_call("/issues/378/attach") is True
    assert console.is_attach_call("/issues/378/close") is False
    assert console.is_attach_call("/issues/attach") is False


def test_attach_api_rejects_unknown_session(monkeypatch):
    """확인 못 한 id8 은 404 — id 재사용으로 남의 세션이 실리면 안 된다."""
    conn = _conn()
    iid = _mk(conn, "세션 연결")
    conn.close()
    monkeypatch.setattr(issues.dispatch, "agents", lambda: {})
    monkeypatch.setattr(issues.claude_run, "session_meta",
                        lambda bg, agents=None: None)
    code, text = issues.handle_attach_api(iid, "cccc3333", "attach", "")
    assert code == 404 and "세션" in text


def test_attach_api_rejects_missing_issue(monkeypatch):
    """없는 이슈는 세션 조회 전에 404 — 문구가 세션 미확인과 갈려야 한다."""
    monkeypatch.setattr(issues.dispatch, "agents", lambda: {})
    code, text = issues.handle_attach_api(999999, "aaaa1111", "attach", "")
    assert code == 404 and "이슈" in text


def test_attach_api_rejects_idea(monkeypatch):
    """조각엔 못 붙인다 — attach_session 이 None 을 내는 자리를 그대로 200
    '붙였다'로 보고하면 안 된다(tracker.attach_session 머리말이 이 호출자를
    지목해 사전 확인을 맡긴다)."""
    conn = _conn()
    iid = tracker.create(conn, "조각", kind="idea")
    conn.close()
    monkeypatch.setattr(issues.dispatch, "agents", lambda: {})
    monkeypatch.setattr(issues.claude_run, "session_meta",
                        lambda bg, agents=None: {
                            "sid": "aaaa1111-x", "name": "x",
                            "started": "2026-09-07T08:00:00"})
    called = []
    monkeypatch.setattr(issues.claude_run, "rename_session",
                        lambda bg, no, jobs_dir=None: called.append(no) or True)
    code, text = issues.handle_attach_api(iid, "aaaa1111", "attach", "")
    assert code == 404 and "조각" in text
    assert called == [], "거절한 붙이기가 세션 이름을 고치면 안 된다"
    conn = _conn()
    rows = tracker.sessions_for(conn, iid)
    conn.close()
    assert rows == []


def test_attach_api_attaches_and_renames(monkeypatch):
    conn = _conn()
    iid = _mk(conn, "세션 연결")
    conn.close()
    monkeypatch.setattr(issues.dispatch, "agents", lambda: {})
    monkeypatch.setattr(issues.claude_run, "session_meta",
                        lambda bg, agents=None: {
                            "sid": "aaaa1111-x", "name": "spa performance audit",
                            "started": "2026-09-07T08:00:00"})
    seen = []
    monkeypatch.setattr(issues.claude_run, "rename_session",
                        lambda bg, no, jobs_dir=None: seen.append((bg, no)) or True)
    code, text = issues.handle_attach_api(iid, "aaaa1111", "attach", "")
    assert code == 200 and f"#{iid}" in text
    assert seen == [("aaaa1111", iid)], "주 이슈 번호로 이름을 고쳐야 한다"
    conn = _conn()
    rows = tracker.sessions_for(conn, iid)
    conn.close()
    assert rows[0]["origin"] == "attach"


def test_attach_api_reports_rename_failure_by_machine(monkeypatch):
    """이름 고치기 실패는 **기계가 읽는 칸**으로 나와야 한다 — 화면 입구
    (Task 8)는 평문을 버리고 302 만 내므로, 문구 꼬리에만 담으면 사람이
    '이름이 안 붙었다'는 사실을 알 길이 없다. 연결 자체는 성공이다."""
    conn = _conn()
    iid = _mk(conn, "세션 연결")
    conn.close()
    monkeypatch.setattr(issues.dispatch, "agents", lambda: {})
    monkeypatch.setattr(issues.claude_run, "session_meta",
                        lambda bg, agents=None: {
                            "sid": "", "name": "x",
                            "started": "2026-09-07T08:00:00"})
    monkeypatch.setattr(issues.claude_run, "rename_session",
                        lambda bg, no, jobs_dir=None: False)
    res = issues._attach_core(iid, "aaaa1111", "attach", "")
    assert res["code"] == 200, "이름이 안 붙어도 연결은 됐다"
    assert res["renamed"] is False
    assert res["primary"] == iid
    code, text = issues.handle_attach_api(iid, "aaaa1111", "attach", "")
    assert code == 200 and "이름" in text, "평문 입구는 꼬리로도 알려 준다"
    conn = _conn()
    assert len(tracker.sessions_for(conn, iid)) == 1
    conn.close()


def test_attach_api_renamed_is_none_when_no_rename_attempted(monkeypatch):
    """거절한 요청은 이름 고치기를 시도조차 안 한다 — Task 8 이 `renamed=0`
    을 실을지 정할 때 '실패'(False)와 '시도 없음'(None)이 갈려야 한다.

    수리 라운드 1(Important 6)에서 **떼기는 이 목록에서 빠졌다** — 떼기도
    이름을 고치므로 True/False 를 낸다. 남는 None 은 거절 갈래뿐이다."""
    conn = _conn()
    iid = _mk(conn)
    conn.close()
    monkeypatch.setattr(issues.claude_run, "session_meta",
                        lambda bg, agents=None: None)
    for res in (issues._attach_core(iid, "aaaa1111", "attach", ""),   # 404 세션
                issues._attach_core(999999, "aaaa1111", "attach", ""),  # 이슈
                issues._attach_core(iid, "aaaa1111", "launch", ""),   # 400 출처
                issues._attach_core(iid, "aaaa1111", "", "1")):       # 404 떼기
        assert res["code"] != 200
        assert res["renamed"] is None, f"거절인데 rename 을 시도했다: {res}"


def test_attach_api_detaches(monkeypatch):
    conn = _conn()
    iid = _mk(conn)
    tracker.attach_session(conn, iid, "aaaa1111",
                           {"sid": "", "name": "x", "started": "2026-09-07T08:00:00"})
    conn.close()
    code, text = issues.handle_attach_api(iid, "aaaa1111", "", "1")
    assert code == 200 and "뗐다" in text
    conn = _conn()
    assert tracker.sessions_for(conn, iid) == []
    conn.close()


def test_session_issues_api_lists_primary_first():
    conn = _conn()
    a, b = _mk(conn, "먼저"), _mk(conn, "나중")
    meta = {"sid": "", "name": "x", "started": "2026-09-07T08:00:00"}
    tracker.attach_session(conn, a, "aaaa1111", meta)
    tracker.attach_session(conn, b, "aaaa1111", meta)
    conn.close()
    code, text = issues.handle_session_issues_api("aaaa1111")
    got = json.loads(text)
    assert code == 200
    assert [r["id"] for r in got["issues"]] == [a, b]
    assert got["primary"] == a


def test_attach_routes_use_the_right_senders():
    """`self._send` 는 text/html 이고 인자가 (code, body) **둘뿐**이다.

    CLI 평문 계약 경로에 HTML 을 주면 셸 출력에 태그가 찍히고(413 분기 주석이
    SOT), 없는 셋째 인자(`ctype=`)를 주면 첫 요청에서 TypeError 로 500 이
    된다. 라우팅이 Handler 메서드 안이라 함수 단위로 못 부르므로 구조를
    소스에서 본다 — test_issue189.test_api_routes_and_cli_are_wired 와 같은
    관례다."""
    import re
    import inspect
    src = (pathlib.Path(__file__).resolve().parents[1]
           / "console.py").read_text(encoding="utf-8")
    # POST attach 는 라우트 표(이슈 #737)의 행이다 — 403 은 표가 행의 resp
    # 로 내고, 나머지 응답은 핸들러 메서드가 낸다. 둘 다 평문이어야 한다.
    route = console.POST_ROUTES.resolve("POST", "/issues/378/attach")
    assert route.auth == "header"
    assert route.resp == "plain", "403 도 평문이어야 한다"
    # 403·413 은 `_send_error` 한 자리가 행의 resp 로 고른다(이슈 #737 발견 7).
    runner = inspect.getsource(console.Handler._run_post_route)
    assert 'self._send_error(403, "토큰 불일치", route.resp)' in runner
    helper = inspect.getsource(console.Handler._send_error)
    assert 'elif resp == "plain":\n            self._send_plain(code, msg)' \
        in helper
    post = inspect.getsource(getattr(console.Handler, route.handler))
    assert "self._send_plain(code, text)" in post
    assert "self._send(" not in post, "평문 계약 경로에 HTML 을 주면 안 된다"
    j = src.index('u.path.startswith("/api/session/")')
    # 끝은 `/api/session/` 갈래 바로 다음 갈래다 — 「/settings 앞까지」로 자르면 사이에 든 HTML 경로(`/lan-login`, 이슈 #20219
    # 판 2)까지 재어 이 경로의 JSON 계약이 아닌 것을 탓한다
    get = src[j:src.index("\n            elif ", j)]
    assert "self._send_json(403" in get and "self._send_json(code, text)" in get
    assert "self._send(" not in get, "/api/* 계약 경로는 JSON 이다"
    assert re.search(r"self\._send\([^)]*ctype", src) is None, \
        "_send 에는 ctype 인자가 없다(console.py:_send 는 (code, body))"


def _load_cli():
    p = pathlib.Path(__file__).resolve().parents[1] / "bin" / "issue-attach"
    spec = importlib.util.spec_from_loader("issue_attach_cli",
                                           importlib.machinery.SourceFileLoader(
                                               "issue_attach_cli", str(p)))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_subject_parser_covers_commit_prefix_forms():
    cli = _load_cli()
    assert cli.issues_in_subject("[#97] 제목") == [97]
    assert cli.issues_in_subject("[#90,#92] 제목") == [90, 92]
    assert cli.issues_in_subject("[#90, 92] 제목") == [90, 92]
    assert cli.issues_in_subject("[#97][Matrix] 제목") == [97]
    assert cli.issues_in_subject("[N/A] 제목") == []
    assert cli.issues_in_subject("[ESQ-702] 제목") == []
    assert cli.issues_in_subject("접두 없는 제목") == []
    assert cli.issues_in_subject("") == []


# ── 수리 라운드 1 — 출처 어휘(I1) · 실행권한(I5) · 떼기 이름(I6) ·
#    동시성(I7) · 7일 창(I8). 실기동 왕복(I2·I3·I4)은 맨 아래 `live` 갈래. ────

def test_attach_accepts_only_the_attach_vocabulary(monkeypatch):
    """`origin` 은 닫힌 어휘다(spec §2.1 `launch|attach|commit|inherit`).

    쿼리 문자열이 그대로 DB 로 가던 자리라 `origin=launch` 하나면 이 판이
    세운 경계가 **정확히 반대로** 뒤집혔다: 손으로 띄운 세션이 자동 회수
    화이트리스트(`owned_bg_ids`)·판정 큐에 들어가고 `last_launch_session`
    으로 잡혀 그 이슈의 자동발사가 조용히 꺼진다. 게다가 되돌릴 길이 없다 —
    `detach_session` 이 발사분을 안 뗀다.

    입구가 받는 값은 실제로 오는 것뿐이다: `--origin commit`
    (`.githooks/post-commit`·EdgeSquare `tools/githooks/post-commit`) ·
    `--origin inherit`(Task 6 승계) · 기본값 attach(Task 8 화면 입구는
    origin 을 아예 안 보낸다)."""
    conn = _conn()
    iid = _mk(conn, "출처 검사")
    conn.close()
    monkeypatch.setattr(issues.claude_run, "session_meta",
                        lambda bg, agents=None: {
                            "sid": "", "name": "x",
                            "started": "2026-09-07T08:00:00"})
    renames = []
    monkeypatch.setattr(
        issues.claude_run, "rename_session",
        lambda bg, no, jobs_dir=None: renames.append(no) or True)
    for bad in ("launch", "LAUNCH", "commit ", "발사", "attach'"):
        res = issues._attach_core(iid, "aaaa1111", bad, "")
        assert res["code"] == 400, f"{bad!r} 를 그대로 받아 버렸다"
        assert bad not in res["msg"] or "모르는 출처" in res["msg"]
        assert res["renamed"] is None, "거절인데 이름을 고쳤다"
    conn = _conn()
    assert tracker.sessions_for(conn, iid) == [], "거절인데 행이 남았다"
    conn.close()
    assert renames == [], "거절인데 세션 이름을 고쳤다"

    assert tracker.ATTACH_ORIGINS == ("attach", "commit", "inherit"), \
        "입구 어휘가 바뀌면 훅·승계 계약이 함께 바뀐다"
    for i, ok in enumerate(tracker.ATTACH_ORIGINS):
        conn = _conn()
        one = _mk(conn, f"허용 {ok}")
        conn.close()
        bg = f"bbbb{i}{i}{i}{i}"
        res = issues._attach_core(one, bg, ok, "")
        assert res["code"] == 200, f"{ok} 는 받아야 한다: {res['msg']}"
        conn = _conn()
        assert tracker.sessions_for(conn, one)[0]["origin"] == ok
        assert bg not in tracker.owned_bg_ids(conn), \
            "붙인 세션이 무인 정리 대상이 됐다"
        assert tracker.last_launch_session(conn, one) == {}, \
            "붙인 세션이 발사분으로 잡히면 자동발사가 조용히 꺼진다"
        conn.close()


def test_issue_attach_cli_keeps_its_executable_bit():
    """Task 5 훅이 `[ -x "$attach" ]` 로 감싸 부른다 — 실행권한이 빠지면
    커밋 훅이 **아무 말도 없이 아무 일도 안 한다**(오류도 로그도 없다).
    집안 관례: `test_issue189.py:175` 의 `bin/issue` 실행권한 단언."""
    cli = pathlib.Path(__file__).resolve().parents[1] / "bin" / "issue-attach"
    assert os.access(cli, os.X_OK), "bin/issue-attach 실행권한"


def _linked_names(bg_id, tmp_path):
    return json.loads((tmp_path / "jobs" / bg_id / "state.json")
                      .read_text(encoding="utf-8"))["name"]


def _jobs_state(tmp_path, bg_id, name="spa performance audit", age_h=3):
    """임시 jobs 디렉토리에 살아 있는 세션 하나. `createdAt` 은 CLI 와 같은
    UTC ISO 표기다(`…Z`)."""
    d = tmp_path / "jobs" / bg_id
    d.mkdir(parents=True, exist_ok=True)
    created = (dt.datetime.now(dt.timezone.utc)
               - dt.timedelta(hours=age_h)).isoformat().replace("+00:00", "Z")
    (d / "state.json").write_text(json.dumps(
        {"sessionId": f"{bg_id}-2222-3333-4444-555566667777", "name": name,
         "nameSource": "auto", "createdAt": created}, ensure_ascii=False),
        encoding="utf-8")
    return d / "state.json"


def test_detach_moves_the_name_to_the_new_primary(tmp_path):
    """뗀 뒤 이름은 **남은 주 이슈**를 따라간다.

    재현(수리 전): #1·#2 에 붙여 이름이 `#1 …` → #1 을 떼면 200 이고 주 이슈는
    2 가 되는데 **이름은 `#1 …` 그대로**였다. 그러면 회차 카드와 세션 목록이
    서로 다른 이슈를 말한다 — spec §2.3 ③ 이 목록의 `#N` 을 합격선에 넣었으니
    보기 문제가 아니라 계약 위반이다."""
    _jobs_state(tmp_path, "aaaa1111")
    conn = _conn()
    a, b = _mk(conn, "먼저"), _mk(conn, "나중")
    conn.close()
    assert issues._attach_core(a, "aaaa1111", "attach", "")["code"] == 200
    assert issues._attach_core(b, "aaaa1111", "attach", "")["code"] == 200
    assert _linked_names("aaaa1111", tmp_path) == f"#{a} spa performance audit"

    res = issues._attach_core(a, "aaaa1111", "", "1")
    assert res["code"] == 200 and "뗐다" in res["msg"]
    assert res["primary"] == b, "떼고 나면 남은 것이 주 이슈다"
    assert res["renamed"] is True
    assert (_linked_names("aaaa1111", tmp_path)
            == f"#{b} spa performance audit"), "이름이 이미 뗀 이슈를 가리킨다"


def test_detach_strips_the_tag_when_nothing_is_left(tmp_path):
    """마지막 하나를 떼면 접두도 내려간다 — 안 내리면 세션 목록에 이슈가
    영원히 남는다."""
    p = _jobs_state(tmp_path, "aaaa1111")
    conn = _conn()
    iid = _mk(conn, "혼자")
    conn.close()
    assert issues._attach_core(iid, "aaaa1111", "attach", "")["code"] == 200
    res = issues._attach_core(iid, "aaaa1111", "", "1")
    assert res["code"] == 200 and res["primary"] is None
    assert res["renamed"] is True
    s = json.loads(p.read_text(encoding="utf-8"))
    assert s["name"] == "spa performance audit", "접두가 안 내려갔다"
    assert s["nameSource"] == "user"


def test_strip_issue_tag_does_not_touch_a_file_without_a_tag(tmp_path):
    """뗄 접두가 없으면 True 이고 **파일을 안 건드린다** — 남의 파일이라
    이유 없는 쓰기를 안 하는 것이 원칙이다(`nameSource` 도 그대로)."""
    p = _mk_state(tmp_path, "aaaa1111", "spa performance audit")
    before = p.read_text(encoding="utf-8")
    assert claude_run.strip_issue_tag("aaaa1111", str(tmp_path)) is True
    assert p.read_text(encoding="utf-8") == before


def test_strip_issue_tag_is_quiet_when_state_is_unreadable(tmp_path):
    """읽을 수 없으면 False — `rename_session` 과 같은 계약(실패는 삼킨다)."""
    assert claude_run.strip_issue_tag("dddd4444", str(tmp_path)) is False
    d = tmp_path / "eeee5555"
    d.mkdir()
    (d / "state.json").write_text("{깨진 json", encoding="utf-8")
    assert claude_run.strip_issue_tag("eeee5555", str(tmp_path)) is False
    (d / "state.json").write_text('["최상위가 dict 가 아니다"]', encoding="utf-8")
    assert claude_run.strip_issue_tag("eeee5555", str(tmp_path)) is False
    (d / "state.json").write_text('{"name": 12345}', encoding="utf-8")
    assert claude_run.strip_issue_tag("eeee5555", str(tmp_path)) is False
    assert claude_run.strip_issue_tag("not-hex!", str(tmp_path)) is False


def test_strip_issue_tag_leaves_original_intact_on_write_failure(
        tmp_path, monkeypatch):
    """`rename_session` 과 같은 원자적 교체 — 실패해도 원본은 안 깨진다."""
    p = _mk_state(tmp_path, "aaaa1111", "#378 spa performance audit")
    original = p.read_text(encoding="utf-8")

    def _boom(src, dst):
        raise OSError("simulated disk full")

    monkeypatch.setattr(claude_run.os, "replace", _boom)
    assert claude_run.strip_issue_tag("aaaa1111", str(tmp_path)) is False
    assert p.read_text(encoding="utf-8") == original
    assert not (tmp_path / "aaaa1111" / "state.json.tmp").exists()


def test_attach_stays_one_row_under_concurrent_attach():
    """같은 (이슈, 세션) 쌍은 스레드가 겹쳐도 한 행이다.

    `attach_session` 은 SELECT→INSERT 라 그 사이가 원자적이지 않은데 콘솔은
    `ThreadingHTTPServer`(console.py:3512)이고 커밋 훅은 붙이기를
    백그라운드로 던진다 — 커밋 둘이 겹치면 실제로 경합한다. 실측(수리 전,
    6스레드×12회): 4회가 같은 쌍을 2~4행 만들었다. 행이 늘면 그 세션의
    **회차가 커밋 수만큼 생긴다**(`attach_session` 머리말이 지목한 시나리오).
    막는 것은 이 함수의 검사가 아니라 표의 제약(`idx_sess_attached_bg`)이다."""
    meta = {"sid": "", "name": "x", "started": "2026-09-07T08:00:00"}
    workers = 6
    for trial in range(6):
        conn = _conn()
        iid = _mk(conn, f"경합 {trial}")
        conn.close()
        gate = threading.Barrier(workers)
        errors = []

        def _attach():
            c = tracker.connect()
            try:
                gate.wait(timeout=20)
                tracker.attach_session(c, iid, "aaaa1111", meta)
            except Exception as e:                          # noqa: BLE001
                errors.append(repr(e))
            finally:
                c.close()

        threads = [threading.Thread(target=_attach) for _ in range(workers)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        conn = _conn()
        rows = tracker.sessions_for(conn, iid)
        events = conn.execute(
            "SELECT count(*) AS n FROM session_event"
            " WHERE issue_id=? AND kind='attach'", (iid,)).fetchone()["n"]
        conn.close()
        assert errors == [], f"{trial}회차 동시 붙이기가 예외를 냈다: {errors}"
        assert len(rows) == 1, f"{trial}회차: 같은 쌍이 {len(rows)}행 생겼다"
        assert events == 1, f"{trial}회차: attach 이벤트가 {events}건 생겼다"


def test_session_meta_rejects_a_stale_jobs_dir(tmp_path, monkeypatch):
    """7일 넘은 `~/.claude/jobs/<id8>` 은 안 받는다(spec §2.2 3항).

    `jobs/` 는 영구히 남아, 오타 난 `--bg` 가 옛 디렉토리와 맞으면 200
    「붙였다」가 나가고 그 옛 시작 시각이 그대로 `created` 로 들어가 회차
    경계(`commits_in_session`)를 통째로 어긋내는 것이 현실적인 위험이다.
    실측 2026-09-07: 라이브 jobs 540개 중 **349개가 7일 밖**이다."""
    monkeypatch.setattr(claude_run, "JOBS_DIR", str(tmp_path / "jobs"))
    _jobs_state(tmp_path, "aaaa1111", age_h=24 * 8)
    assert claude_run.session_meta("aaaa1111") is None
    _jobs_state(tmp_path, "bbbb2222", age_h=24 * 6)
    assert claude_run.session_meta("bbbb2222") is not None, "창 안은 받는다"
    # 창은 `owned_bg_ids(conn, days=7)` 와 같은 손잡이로 넓힐 수 있다.
    assert claude_run.session_meta("aaaa1111", days=30) is not None


def test_session_meta_window_is_off_for_running_sessions():
    """**도는 세션엔 창이 없다.** 반년째 떠 있는 세션도 붙일 수 있어야 한다 —
    신선도가 필요한 것은 죽은 세션의 흔적(jobs/)뿐이다."""
    old_ms = int((dt.datetime.now(dt.timezone.utc)
                  - dt.timedelta(days=200)).timestamp() * 1000)
    agents = {"aaaa1111": {"sid": "aaaa1111-2222-3333-4444-555566667777",
                           "name": "spa performance audit",
                           "startedAt": str(old_ms)}}
    m = claude_run.session_meta("aaaa1111", agents)
    assert m is not None, "도는 세션을 창으로 거절하면 안 된다"
    assert m["started"].startswith(
        (dt.datetime.now() - dt.timedelta(days=200)).strftime("%Y-%m-%d"))


def test_attach_api_rejects_a_stale_session(monkeypatch):
    """창 밖 세션은 붙이기 입구에서 404 다 — 문구가 「못 찾았다」와 같은
    갈래여야 사람이 다음에 뭘 할지 안다(도는 세션이면 `--bg` 를 다시 봐라)."""
    conn = _conn()
    iid = _mk(conn, "낡은 세션")
    conn.close()
    monkeypatch.setattr(issues.claude_run, "rename_session",
                        lambda bg, no, jobs_dir=None: pytest.fail(
                            "거절인데 이름을 고쳤다"))
    code, text = issues.handle_attach_api(iid, "aaaa1111", "attach", "")
    assert code == 404 and "7일" in text
    conn = _conn()
    assert tracker.sessions_for(conn, iid) == []
    conn.close()


# ── 실기동 왕복(I2·I3·I4) — 라우트를 **지나가며** 잰다 ─────────────────────────
#
# `tests/helpers.py:30` LiveConsole 머리말이 SOT: "렌더 함수를 직접 부르는
# 테스트는 do_GET 의 분기(경로 허용목록·쿼리 전달)를 한 줄도 안 지난다 —
# 라우트가 인자를 빠뜨려도 초록이다." 실측으로 확인한 사각이었다: GET 의 경로
# 자르기를 `u.path[len("/api/session/"):]`(끝의 `/issues` 를 안 뗀다)로 바꿔도
# 스위트가 3760건 전건 초록이었고, 증상은 예외가 아니라 "모든 세션이 붙은 이슈
# 0건" — `bin/issue-attach` 가 늘 「붙은 이슈가 없다」를 내고 `--detach` 는
# 조용히 아무것도 안 떼며 Task 9 의 SessionStart 주입이 영영 침묵한다.

@pytest.fixture
def live(tmp_path, monkeypatch):
    """진짜 소켓에 뜬 콘솔. 토큰과 감사 로그는 임시로 돌린다."""
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "OPS_LOG", str(tmp_path / "ops.log"))
    with LiveConsole() as lc:
        yield lc


def _hit(base, method, path, token="tok"):
    """(status, headers, body) — 헤더 토큰 계약(`bin/issue-attach` 와 같은
    모양). `token=None` 이면 헤더를 아예 안 싣는다."""
    req = urllib.request.Request(base + path, data=b"", method=method)
    if token is not None:
        req.add_header("X-Watchdog-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.headers, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read().decode("utf-8", "replace")


def test_live_attach_roundtrip_carries_auth_query_and_content_types(
        live, tmp_path):
    """실기동 왕복 하나로 라우트가 나르는 것을 전부 잰다.

    ① 인증 — 틀린 토큰·토큰 없음은 진짜 403, 맞는 토큰은 진짜 200
    ② 쿼리 추출 — `bg`·`origin`·`detach` 가 `parse_qs` 를 지나 핸들러까지 간다
       (`origin=commit` 이 DB 에 그 값으로 남는지로 잰다. 이 배선에 Task 5·6·7
       이 전부 매달려 있는데 기존 8건은 전부 "attach"/"" 만 넘겨, 배선을 지워도
       초록이었다)
    ③ 경로 자르기 — GET 이 `/api/session/<id8>/issues` 에서 id8 만 떼는지
    ④ 응답 헤더 — 소켓에 실제로 실린 Content-Type(평문/JSON)과 nosniff

    세션 메타·이름 고치기도 대역이 아니라 진짜 함수를 지난다(임시 jobs 디렉토리
    — `dispatch.agents` 는 conftest 가 막아 두어 자동으로 jobs 갈래로 떨어진다).
    """
    _jobs_state(tmp_path, "aaaa1111")
    conn = _conn()
    a, b = _mk(conn, "먼저"), _mk(conn, "나중")
    conn.close()

    # ① 인증 — 틀린 토큰 / 토큰 없음
    for tok in ("wrong-token", None):
        code, hdr, text = _hit(live.base, "POST",
                               f"/issues/{a}/attach?bg=aaaa1111", token=tok)
        assert code == 403, f"토큰 {tok!r} 인데 {code}"
        assert hdr.get("Content-Type") == "text/plain; charset=utf-8", \
            "CLI 평문 계약 경로는 403 도 평문이다"
    code, _hdr, text = _hit(live.base, "GET", "/api/session/aaaa1111/issues",
                            token=None)
    assert code == 403
    assert _hdr.get("Content-Type").startswith("application/json")
    conn = _conn()
    assert tracker.sessions_for(conn, a) == [], "403 인데 행이 생겼다"
    conn.close()

    # ②④ POST — origin 이 쿼리를 지나 DB 까지 간다 + 평문 헤더
    code, hdr, text = _hit(live.base, "POST",
                           f"/issues/{a}/attach?bg=aaaa1111&origin=commit")
    assert code == 200, text
    assert hdr.get("Content-Type") == "text/plain; charset=utf-8"
    assert hdr.get("X-Content-Type-Options") == "nosniff"
    assert "붙였다" in text and "<" not in text, "셸이 읽는 출력에 태그가 찍힌다"
    conn = _conn()
    assert tracker.sessions_for(conn, a)[0]["origin"] == "commit", \
        "origin 이 라우트에서 증발했다 — 커밋 훅의 출처가 사라진다"
    conn.close()
    assert _linked_names("aaaa1111", tmp_path) == f"#{a} spa performance audit"

    # origin 을 안 보내면 기본값 attach (Task 8 화면 입구가 그렇게 부른다)
    code, _hdr, text = _hit(live.base, "POST",
                            f"/issues/{b}/attach?bg=aaaa1111")
    assert code == 200, text
    conn = _conn()
    assert tracker.sessions_for(conn, b)[0]["origin"] == "attach"
    conn.close()

    # 닫힌 어휘 — 쿼리로 들어온 launch 는 400 이고 아무것도 안 남는다
    conn = _conn()
    c = _mk(conn, "발사 위장")
    conn.close()
    code, _hdr, text = _hit(live.base, "POST",
                            f"/issues/{c}/attach?bg=aaaa1111&origin=launch")
    assert code == 400 and "모르는 출처" in text
    conn = _conn()
    assert tracker.sessions_for(conn, c) == []
    conn.close()

    # ③④ GET — 경로에서 id8 만 떼고, /api/* 계약대로 JSON + nosniff
    code, hdr, text = _hit(live.base, "GET", "/api/session/aaaa1111/issues")
    assert code == 200, text
    assert hdr.get("Content-Type") == "application/json; charset=utf-8"
    assert hdr.get("X-Content-Type-Options") == "nosniff"
    got = json.loads(text)
    assert got["bg_id"] == "aaaa1111", "경로에서 id8 을 잘못 뗐다"
    assert [r["id"] for r in got["issues"]] == [a, b] and got["primary"] == a
    assert [r["origin"] for r in got["issues"]] == ["commit", "attach"]

    # ② detach 도 쿼리를 지난다 + 이름이 남은 주 이슈를 따라간다
    code, _hdr, text = _hit(live.base, "POST",
                            f"/issues/{a}/attach?bg=aaaa1111&detach=1")
    assert code == 200 and "뗐다" in text, text
    code, _hdr, text = _hit(live.base, "GET", "/api/session/aaaa1111/issues")
    got = json.loads(text)
    assert [r["id"] for r in got["issues"]] == [b] and got["primary"] == b
    assert _linked_names("aaaa1111", tmp_path) == f"#{b} spa performance audit"


def test_parse_agents_carries_started_at():
    """`parse_agents` 가 `startedAt` 을 버리면 붙이기의 `created` 가 '지금'
    으로 떨어진다 — 회차 경계(`commits_in_session`)가 그 세션이 한 일을 통째로
    밖으로 민다(spec §2.1 이 금지한 바로 그 실패). CLI 는 백그라운드 행에도
    이 칸을 준다(실측 2026-09-07: 타워 5행 전부 보유, epoch ms 정수)."""
    raw = json.dumps([{"id": "aaaa1111", "sessionId": "aaaa1111-x",
                       "name": "n", "kind": "background", "cwd": "~",
                       "state": "working", "status": "s",
                       "startedAt": 1788746753517}])
    row = claude_run.parse_agents(raw)[0]
    assert row["startedAt"] == "1788746753517"


def test_attach_reads_the_real_agents_list_shape(monkeypatch):
    """`dispatch.agents()` 가 내는 **그 모양 그대로** 붙는다.

    두 결함이 이 한 줄(`issues.py` 의 `session_meta` 호출)에 겹쳐 있었다:
    ① `agents()` 는 목록인데 `session_meta` 는 dict 로 찾는다 → 살아 있는
       세션이 하나라도 있으면 `AttributeError` 로 **붙이기가 500** 이다
       (실측 2026-09-07: 타워에 도는 세션 5건 — 라이브에서는 늘 이 갈래)
    ② `parse_agents` 가 `startedAt` 을 버려 `created` 가 '지금' 이 된다
    테스트가 초록이었던 이유는 conftest 가 `dispatch.agents` 를 예외로 막아
    언제나 jobs 갈래로 떨어졌기 때문이다 — 그래서 여기선 **진짜 목록 모양**을
    돌려주는 대역을 쓴다."""
    started_ms = int((dt.datetime.now(dt.timezone.utc)
                      - dt.timedelta(days=200)).timestamp() * 1000)
    raw = json.dumps([{"id": "aaaa1111", "sessionId": "aaaa1111-2222-3333",
                       "name": "spa performance audit", "kind": "background",
                       "cwd": "~", "state": "working", "status": "s",
                       "startedAt": started_ms}])
    monkeypatch.setattr(issues.dispatch, "agents",
                        lambda: claude_run.parse_agents(raw))
    conn = _conn()
    iid = _mk(conn, "도는 세션")
    conn.close()
    renamed = []
    monkeypatch.setattr(
        issues.claude_run, "rename_session",
        lambda bg, no, jobs_dir=None: renamed.append(no) or True)
    code, text = issues.handle_attach_api(iid, "aaaa1111", "attach", "")
    assert code == 200, f"도는 세션을 붙이다 죽었다: {text}"
    conn = _conn()
    row = tracker.sessions_for(conn, iid)[0]
    conn.close()
    assert renamed == [iid]
    assert row["claude_sid"] == "aaaa1111-2222-3333", "목록의 sid 를 못 읽었다"
    assert row["tmux"] == "spa performance audit"
    want = (dt.datetime.now() - dt.timedelta(days=200)).strftime("%Y-%m-%d")
    assert row["created"].startswith(want), \
        f"created 가 세션 시작 시각이 아니다: {row['created']}"


def test_connect_survives_a_db_that_already_has_duplicate_attach_rows():
    """인덱스 **이전에** 생긴 중복 행이 있는 DB 도 열려야 한다.

    이 유일 인덱스만은 위반 행을 전제한다 — 존재 이유가 "이전 판 코드가
    중복을 만들었다"이기 때문이다(독립 리뷰 Important 7: 6스레드 12시행 중
    4시행이 2~4행). 가드가 없으면 `_migrate` 의 CREATE 가 IntegrityError 로
    죽고, 그 예외는 `connect()` 안이라 **콘솔·CLI·데몬이 전부 영구히 못 뜬다**
    (재리뷰 Important 1). 제품 도구로는 복구가 안 되는 자리라 그물을 둔다.

    접는 방향은 `attach_session` 의 멱등 계약 그대로 — **먼저 붙은 것이
    이긴다**(가장 작은 id 가 남는다)."""
    conn = _conn()
    iid = _mk(conn, "중복 있는 옛 DB")
    conn.execute("DROP INDEX idx_sess_attached_bg")     # 인덱스 이전 상태 재현
    _attach_row(conn, iid, "aaaa1111", "2026-09-07T09:00:00")
    _attach_row(conn, iid, "aaaa1111", "2026-09-07T10:00:00")
    _attach_row(conn, iid, "aaaa1111", "2026-09-07T11:00:00")
    ids = [r[0] for r in conn.execute(
        "SELECT id FROM issue_session WHERE bg_id='aaaa1111' ORDER BY id")]
    assert len(ids) == 3, "재현 자체가 성립해야 한다"
    conn.close()

    conn = _conn()                                       # 여기서 죽으면 안 된다
    left = [r[0] for r in conn.execute(
        "SELECT id FROM issue_session WHERE bg_id='aaaa1111'")]
    assert left == [ids[0]], "먼저 붙은 행 하나만 남는다"
    assert any(r[1] == "idx_sess_attached_bg" for r in
               conn.execute("PRAGMA index_list(issue_session)")), \
        "중복을 접은 뒤 인덱스가 실제로 서야 한다 — 안 서면 다음 경합이 또 샌다"
    conn.close()

    # **같은 연결 안에서 보는 것으로는 부족했다**(최종 리뷰 Important 1).
    # DELETE 가 연 암묵 트랜잭션 안에서 CREATE 가 돌고 아무도 커밋하지 않아
    # `close()` 가 통째로 되돌렸다 — 위 단언은 전부 통과하는데 파일에는
    # 중복 3행이 그대로 남고 인덱스는 없었다(실측). 그래서 **닫고 다시 연다**.
    # 재확인은 `tracker.connect()` 가 아니라 **날 sqlite3 연결**이어야 한다 —
    # connect() 는 `_migrate` 를 다시 돌려 그 자리에서 중복을 또 접으므로
    # 지속되지 않은 것을 지속된 것처럼 보이게 만든다(그물이 자기를 속인다).
    raw = sqlite3.connect(tracker.DB_PATH)
    try:
        after = [r[0] for r in raw.execute(
            "SELECT id FROM issue_session WHERE bg_id='aaaa1111'")]
        idx = [r[1] for r in raw.execute("PRAGMA index_list(issue_session)")]
    finally:
        raw.close()
    assert after == [ids[0]], f"접은 결과가 파일에 안 남았다(롤백) — {after}"
    assert "idx_sess_attached_bg" in idx, \
        "인덱스가 파일에 안 남았다 — 다음 접속이 같은 중복을 또 만난다"


# ── Task 6 — 이어달리기 승계(`handoff-relay`). 사슬 루트 하나가 사슬 전체를
#    끌고 온다: 앞 세션이 물던 이슈를 새 세션이 그대로 받는다. ──────────────

class _FakeSubprocess:
    """훅의 `subprocess` **자리에 끼우는** 가짜.

    진짜 `subprocess.run` 을 monkeypatch 하면 그 패치는 스위트 전역이다
    (`hook.subprocess is subprocess`) — 테스트가 도는 동안 pytest 안팎의
    아무 코드나 이 가짜를 받는다. 모듈 참조만 갈아 끼워 훅 안에 가둔다.
    except 절이 예외 클래스를 이 이름으로 찾으므로 진짜 클래스를 그대로 달아
    준다(`DEVNULL` 도 같은 이유 — Task 9 훅이 `subprocess.DEVNULL` 을 인자로 쓴다)."""
    SubprocessError = subprocess.SubprocessError
    TimeoutExpired = subprocess.TimeoutExpired
    DEVNULL = subprocess.DEVNULL

    class _Done:
        def __init__(self, rc, out, err):
            self.returncode, self.stdout, self.stderr = rc, out, err

    def __init__(self, rc=0, out="", err="", raises=None):
        self.calls, self.kwargs = [], []
        self._rc, self._out, self._err, self._raises = rc, out, err, raises

    def run(self, argv, **kw):
        self.calls.append(argv)
        self.kwargs.append(kw)
        if self._raises is not None:
            raise self._raises
        rc = self._rc(argv) if callable(self._rc) else self._rc
        return self._Done(rc, self._out, self._err)


class _Attach:
    """`issues._attach_core` 자리에 끼우는 가짜 — 승계가 부른 (이슈, 새 id, 출처) 를 적고 정해 둔 답을 낸다.

    승계는 이슈 #1159 Task 12 로 relay(플러그인, DB 를 안 연다)에서 콘솔(`issues.relay_inherit`)로 옮겼다. 붙이기 자체는
    옛 relay 가 부르던 `bin/issue-attach` 가 닿는 그 함수(`_attach_core`)다 — 기록점은 한 곳이다(docs/sessions.md)."""

    def __init__(self, code=200, msg="붙였다", raises=None):
        self.calls, self._code, self._msg, self._raises = [], code, msg, raises

    def __call__(self, iid, bg_id, origin, detach):
        self.calls.append((iid, bg_id, origin, detach))
        if self._raises is not None:
            raise self._raises
        return {"code": self._code, "msg": self._msg, "primary": iid, "renamed": None}


def _inherit(monkeypatch, old, new, **fake):
    att = _Attach(**fake)
    monkeypatch.setattr(issues, "_attach_core", att)
    conn = _conn()
    try:
        return issues.relay_inherit(conn, old, new), att
    finally:
        conn.close()


def test_inherit_attaches_each_issue_through_the_attach_core(monkeypatch):
    """승계는 `bin/issue-attach` 가 닿는 붙이기(`_attach_core`, 출처 `inherit`)를 이슈마다 부른다.

    붙는 순서는 `issues_of_session` 의 주 이슈 우선 순서 그대로다 — 새 세션의
    이름이 될 이슈(주 이슈)가 먼저 가야 이름이 뒤바뀌지 않는다."""
    conn = _conn()
    a, b = _mk(conn, "첫 이슈"), _mk(conn, "둘째 이슈")
    meta = {"sid": "", "name": "x", "started": "2026-09-07T08:00:00"}
    tracker.attach_session(conn, a, "aaaa1111", meta)
    tracker.attach_session(conn, b, "aaaa1111", meta)
    conn.close()

    (n, why), att = _inherit(monkeypatch, "aaaa1111", "bbbb2222")

    assert n == 2, why
    assert [c[0] for c in att.calls] == [a, b], "주 이슈가 먼저 가야 한다"
    assert all(c[1:] == ("bbbb2222", "inherit", "") for c in att.calls), att.calls
    assert "2/2" in why


def test_inherit_skips_commit_bindings(monkeypatch):
    """승계는 관제소가 산 세션으로 세는 묶음만 잇는다 — 허가·잠금과 같은 거름이다
    (이슈 #841). 커밋 메시지로 우연히 붙은 이슈(`commit`)까지 이으면 새 세대가 `inherit` 로 붙어 그
    이슈의 산 세션으로 세어진다 — 커밋 한 번 스친 이슈의 발사가 막힌다."""
    conn = _conn()
    a, b = _mk(conn, "발사로 묶인 이슈"), _mk(conn, "커밋으로만 붙은 이슈")
    tracker.add_session(conn, a, "lbl", "", "aaaa1111")
    tracker.attach_session(conn, b, "aaaa1111",
                           {"sid": "", "name": "x", "started": "2026-09-07T08:00:00"},
                           origin="commit")
    conn.close()

    (n, why), att = _inherit(monkeypatch, "aaaa1111", "bbbb2222")

    assert n == 1, why
    assert [c[0] for c in att.calls] == [a], "커밋 묶음까지 이었다"
    assert "1/1건 승계" in why and "1건은 안 이음" in why, why


def test_inherit_skips_finished_issues(monkeypatch):
    """끝난 이슈도 잇지 않는다 — 허가·잠금이 안 보는 이슈에 새 세대를 붙일 까닭이 없다."""
    conn = _conn()
    done = _mk(conn, "끝난 이슈")
    tracker.attach_session(conn, done, "aaaa1111",
                           {"sid": "", "name": "x", "started": "2026-09-07T08:00:00"})
    tracker.update(conn, done, state="done")
    conn.close()

    (n, why), att = _inherit(monkeypatch, "aaaa1111", "bbbb2222")

    assert n == 0 and att.calls == [], why
    assert "열린 이슈 없음" in why, why


def test_inherit_is_quiet_when_parent_has_no_issue(monkeypatch):
    """앞 세션이 아무 이슈도 안 물었으면 붙이기를 아예 안 부른다."""
    (n, why), att = _inherit(monkeypatch, "dddd4444", "eeee5555")
    assert n == 0 and "이슈 없음" in why
    assert att.calls == [], "붙일 게 없는데 붙이기를 불렀다"


def test_inherit_refuses_an_empty_old_id(monkeypatch):
    """**빈 옛 id 로는 조회조차 하지 않는다.**

    `own_bg_id()` 는 세션 밖에서 빈 문자열을 낸다(대화형·훅). 그 값을 그대로
    넘기면 `issues_of_session(conn, "")` 이 **bg_id 가 빈 문자열인 옛 행들**을
    통째로 집는다 — 라이브 `issue_session` 에 tmux 시절 행이 8개(#10·#16·#22·
    #24·#25·#26·#27·#117, 2026-08-14~08-21) 있다. 그러면 새 세션이 무관한 옛
    이슈 여덟 개에 붙고 그 여덟 개가 전부 세션 이름까지 고친다.

    가드는 **호출부가 아니라 이 함수 안**에 둔다: 원장 쪽 소유 판정은 빈 값이 들어가도
    그냥 「소유 아님」이지만, 여기서는 빈 값이 곧 잘못된 대상을 고르는 **동작**이라 입구가
    늘면 같이 새는 자리다."""
    conn = _conn()
    old = _mk(conn, "tmux 시절 이슈")
    _attach_row(conn, old, "", "2026-08-14T09:00:00", origin="attach",
                attached_at="2026-08-14T09:00:00")
    assert len(tracker.issues_of_session(conn, "")) == 1, \
        "재현 자체가 성립해야 한다 — 빈 bg_id 행은 실제로 조회에 걸린다"
    conn.close()

    (n, why), att = _inherit(monkeypatch, "", "bbbb2222")

    assert n == 0, why
    assert att.calls == [], "빈 옛 id 로 남의 이슈에 붙였다"
    assert "옛 id 없음" in why
    conn = _conn()
    assert tracker.issues_of_session(conn, "bbbb2222") == []
    assert len(tracker.issues_of_session(conn, "")) == 1, "옛 행을 건드렸다"
    conn.close()


def test_inherit_refuses_an_empty_new_id(monkeypatch):
    """빈 **새** id 도 같은 자리에서 막는다 — 막지 않으면 자기 자신에 붙는다.

    `bin/issue-attach` 는 `--bg ""` 를 값 없는 플래그로 보고 거절하지만(아래
    단언), 그건 우리 계약이 아니라 저쪽 파서의 성질이다. 그 한 줄이 느슨해지는
    순간 `bg = bg or own_bg_id()` 가 발동해 **relay 를 부른 옛 세션 자신**이
    붙는다 — 승계가 아니라 자기복제다."""
    conn = _conn()
    iid = _mk(conn, "이슈")
    tracker.attach_session(conn, iid, "aaaa1111",
                           {"sid": "", "name": "x", "started": "2026-09-07T08:00:00"})
    conn.close()

    (n, why), att = _inherit(monkeypatch, "aaaa1111", "")

    assert n == 0 and att.calls == [], "빈 새 id 로 붙였다"
    assert "새 id 없음" in why
    assert _load_cli().parse_args(["7", "--bg", ""]) is None, \
        "issue-attach 가 빈 --bg 를 받기 시작하면 이 가드가 유일한 방어선이다"


def test_inherit_is_not_gated_by_console_ownership(monkeypatch):
    """**원장의 `owned_bg_ids` 게이트를 함께 쓰면 안 된다.**

    승계가 필요한 세션은 정확히 그 게이트 **밖**이다 — 사람이 손으로 띄워
    이슈에 붙인 세션(`origin='attach'`)은 관제소 소유가 아니다. 둘을 한 게이트
    아래로 합치면 사슬 2세대부터 이슈가 조용히 사라진다(실측 동기: 이어달리기
    세션 10건의 사슬 루트가 전부 안 붙어 있었다)."""
    conn = _conn()
    iid = _mk(conn, "손으로 띄운 세션의 이슈")
    tracker.attach_session(conn, iid, "aaaa1111",
                           {"sid": "", "name": "x", "started": "2026-09-07T08:00:00"})
    assert "aaaa1111" not in tracker.owned_bg_ids(conn), \
        "전제가 성립해야 한다 — 붙인 세션은 관제소 소유가 아니다"
    conn.close()

    (n, why), att = _inherit(monkeypatch, "aaaa1111", "bbbb2222")

    assert n == 1, f"소유 게이트가 승계까지 막았다: {why}"
    assert len(att.calls) == 1


def test_inherit_swallows_every_failure_and_says_why(monkeypatch):
    """**이어달리기를 막지 않는다.** 붙이기가 실패해도 relay 는 산다.

    사유는 사람이 읽고 손을 쓸 수 있어야 한다 — 실패한 이슈 번호와 콘솔이 한
    말이 그대로 실린다(로그에 `승계=0/1건` 만 남으면 어느 이슈가 왜 빠졌는지
    알 길이 없다)."""
    conn = _conn()
    iid = _mk(conn, "이슈")
    tracker.attach_session(conn, iid, "aaaa1111",
                           {"sid": "", "name": "x", "started": "2026-09-07T08:00:00"})
    conn.close()

    (n, why), att = _inherit(monkeypatch, "aaaa1111", "bbbb2222", code=404,
                             msg="세션 bbbb2222 를 못 찾았다")
    assert n == 0 and len(att.calls) == 1
    assert f"#{iid}" in why and "세션 bbbb2222 를 못 찾았다" in why, why

    (n, why), att = _inherit(monkeypatch, "aaaa1111", "bbbb2222", raises=RuntimeError("이름 파일 잠김"))
    assert n == 0 and "이름 파일 잠김" in why, why

    def locked(conn, bg):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "issues_of_session", locked)
    (n, why), att = _inherit(monkeypatch, "aaaa1111", "bbbb2222")
    assert n == 0 and att.calls == [] and "database is locked" in why, why


def test_relay_route_inherits_even_when_the_ledger_refuses(monkeypatch):
    """호출부 그물 — 승계는 원장 등재와 **따로** 돈다(이제 콘솔 `POST /api/issues/<N>/relay`).

    원장이 "관제소 소유 아님"으로 물러난 바로 그 경우가 승계가 필요한 경우다. 두 호출이 한 조건 아래로 접히면
    이 테스트가 잡는다."""
    conn = _conn()
    iid = _mk(conn, "손으로 띄운 세션의 이슈")
    tracker.attach_session(conn, iid, "aaaa1111",
                           {"sid": "", "name": "x", "started": "2026-09-07T08:00:00"})
    conn.close()
    att = _Attach()
    monkeypatch.setattr(issues, "_attach_core", att)

    code, obj = issues.handle_relay_issue_api(iid, {"old_id8": ["aaaa1111"], "new_id8": ["bbbb2222"]})

    assert code == 200, obj
    assert obj["lines"][0] == "원장    관제소 소유 아님"
    assert att.calls == [(iid, "bbbb2222", "inherit", "")], "원장이 거절하자 승계도 안 돌았다"
    assert obj["lines"][1] == "승계    1/1건 승계"


# ── Task 7 — 회차 카드의 대화 링크·출처(`verdict.render_session_cards`) ──────
#
# 이 절은 **렌더 결과 문자열**을 잰다. 헬퍼 반환값만 재면 `render_session_cards`
# 가 헬퍼를 안 부르게 되는 회귀를 못 잡는다 — 이 화면은 배포(Task 9) 전까지
# 아무도 눈으로 안 보므로 그 자리를 그물이 대신 지킨다.


def test_round_card_links_to_transcript(monkeypatch):
    """회차 카드에서 그 세션의 대화로 갈 수 있어야 한다(#378 합격선의 절반).

    사람이 결과 리포트를 읽다가 "그 세션에서 무슨 대화를 했지"를 묻는 자리가
    이 카드다. 종전엔 링크가 페이지 맨 아래 세션 카드(`issues._session_row`)
    에만 있어 여기서는 갈 곳이 없었다."""
    fake_sessions(monkeypatch)   # 세션 제공자 대역 — 관제소 레인엔 개인 mangru 가 없다
    conn = _conn()
    iid = _mk(conn, "세션 연결")
    tracker.attach_session(conn, iid, "aaaa1111",
                           {"sid": "aaaa1111-2222-3333-4444-555566667777",
                            "name": "spa performance audit",
                            "started": "2026-09-07T08:00:00"})
    conn.close()
    html = verdict.render_session_cards("tok", iid)
    # 이슈 #2245: 그 이슈 대화 면의 그 회차 자리 — 세션 제공자의 기록 화면이 아니다
    assert f'href="/issues/{iid}/talk#s-aaaa1111"' in html and "/ai/s/" not in html
    assert "대화" in html


def test_round_card_shows_origin_and_omits_dead_link():
    """sid 가 없어도 세션 제공자 링크(`/ai/s/…`)는 안 낸다 — 대화 링크는 bg 를 열쇠로 대화 면에 간다(이슈 #2245,
    `issues._session_row` 와 한 판단).

    출처 배지는 `"커밋" in html` 로 재면 안 된다 — 커밋이 없는 회차의 안내문
    ("이 회차에 기록된 커밋이 없다")에 그 두 글자가 이미 있어 배지를 통째로
    지워도 통과한다. 배지는 제 태그를 혼자 차지하므로 `>커밋<` 로 가른다."""
    conn = _conn()
    iid = _mk(conn)
    tracker.attach_session(conn, iid, "bbbb2222",
                           {"sid": "", "name": "x",
                            "started": "2026-09-07T08:00:00"},
                           origin="commit")
    conn.close()
    html = verdict.render_session_cards("tok", iid)
    assert "/ai/s/claude-code/" not in html
    assert ">커밋<" in html, "출처 배지가 없다"


def test_round_card_launch_origin_has_no_badge(monkeypatch):
    """발사분은 배지를 안 단다 — 기본값이 배경이 되면 신호가 죽는다.

    배지만 빠질 뿐 대화 링크는 발사분에도 그대로 있어야 한다(배지 억제가
    링크까지 같이 삼키면 대부분의 회차에서 이 판이 무의미해진다)."""
    fake_sessions(monkeypatch)   # 세션 제공자 대역 — 관제소 레인엔 개인 mangru 가 없다
    conn = _conn()
    iid = _mk(conn)
    tracker.add_session(conn, iid, "i1x1", "cccc3333-x", "cccc3333")
    conn.close()
    html = verdict.render_session_cards("tok", iid)
    assert ">붙임<" not in html and ">커밋<" not in html and ">승계<" not in html
    assert f'href="/issues/{iid}/talk#s-cccc3333"' in html


def test_round_card_percent_encodes_the_session_id(monkeypatch):
    """sid 를 날것으로 href 에 박으면 안 된다.

    sid 는 엔진 출력·`state.json` 에서 오는 값이라 uuid 라고 믿을 수 없다
    (`ui.esc` 독스트링과 같은 이유). 공백은 속성을 끊고 `#` 는 뒷부분을
    프래그먼트로 만들어, 둘 다 **링크가 조용히 다른 곳을 가리킨다**. bg 가 없는 행은 sid 앞 8자가 대화 면 자리
    열쇠다(이슈 #2245)."""
    fake_sessions(monkeypatch)   # 세션 제공자 대역 — 관제소 레인엔 개인 mangru 가 없다
    html = "".join(verdict.session_bits({"issue_id": 3, "claude_sid": "a b#c", "bg_id": ""}))
    assert 'href="/issues/3/talk#s-a%20b%23c"' in html
    assert "a b#c" not in html


def test_every_origin_has_a_round_card_label():
    """`verdict._ORIGIN_LABEL` 은 `tracker.ORIGINS` 와 **짝**이다.

    어휘가 는 날 이 표가 안 늘면 새 출처는 `.get(origin, "")` 에 걸려
    **발사분과 똑같이**(배지 없이) 그려진다 — 예외도 로그도 안 난다. 그
    조용함이 이 판이 막으려는 실패 그 자체라, 어휘 쪽만 고치고 화면을 잊는
    길을 여기서 닫는다. `launch` 의 빈 라벨은 의도된 값이므로 **키가 있는지**
    만 본다(라벨이 비었는지는 안 본다)."""
    missing = [o for o in tracker.ORIGINS if o not in verdict._ORIGIN_LABEL]
    assert not missing, f"출처 어휘에 있는데 회차 카드가 이름을 모른다: {missing}"
    stale = [o for o in verdict._ORIGIN_LABEL if o not in tracker.ORIGINS]
    assert not stale, f"어휘에서 사라진 출처가 표에 남았다: {stale}"


# ── 화면 입구(Task 8) — 폼·라우트·토스트 ────────────────────────────────────
#
# 이 입구는 Task 9 의 눈 확인 전까지 브라우저로 아무도 안 본다 — 여기 그물이
# 화면과 배선 사이의 유일한 방어선이다. 그래서 단언은 **태그 경계**로 잰다:
# 낱말만 보면 같은 카드의 다른 문구가 우연히 통과시킨다(Task 7 의 "커밋" 사고).


def _agent(bg_id, name, started="1788746753517", state="working"):
    """`console.live_agents()` 가 내는 한 행({bg id: 행} dict 의 값)."""
    return {"id": bg_id, "sid": f"{bg_id}-x", "name": name, "kind": "background",
            "cwd": "~", "state": state, "status": "", "startedAt": started, "pid": "1"}


def test_attach_form_lists_only_unlinked_live_sessions():
    """이미 이 이슈에 붙은 세션은 후보에서 뺀다 — 고를 수 있으면 사람이
    "안 붙었나"로 읽는다. 순서는 최근 시작한 것이 위다(방금 띄운 세션을
    붙이는 게 가장 잦은 쓰임)."""
    conn = _conn()
    iid = _mk(conn, "세션 연결")
    tracker.attach_session(conn, iid, "aaaa1111",
                           {"sid": "", "name": "이미 붙음",
                            "started": "2026-09-07T08:00:00"})
    sessions = tracker.sessions_for(conn, iid)
    conn.close()
    agents = {"aaaa1111": _agent("aaaa1111", "이미 붙음", "1788746753510"),
              "bbbb2222": _agent("bbbb2222", "안 붙은 세션", "1788746753511"),
              "cccc3333": _agent("cccc3333", "더 최근 세션", "1788746753599")}
    html = issues._attach_form("tok", iid, sessions, agents)
    assert 'value="bbbb2222"' in html and "안 붙은 세션" in html
    assert 'value="aaaa1111"' not in html, "이미 붙은 세션이 후보로 남았다"
    assert html.index('value="cccc3333"') < html.index('value="bbbb2222"'), \
        "최근 시작한 세션이 위가 아니다"


def test_attach_form_is_omitted_when_there_is_nothing_to_attach():
    """조회 실패(None)·도는 세션 없음({})·전부 이미 붙음 — 셋 다 폼을 안 낸다.

    빈 드롭다운은 '도는 세션이 없다'와 '붙일 수 있는 게 없다'를 뭉개고, 조회
    실패면 그 위 `agents_error` 알림과 모순되는 그림이 된다."""
    assert issues._attach_form("tok", 1, [], None) == ""
    assert issues._attach_form("tok", 1, [], {}) == ""
    sessions = [{"bg_id": "aaaa1111"}]
    agents = {"aaaa1111": _agent("aaaa1111", "이미 붙음")}
    assert issues._attach_form("tok", 1, sessions, agents) == ""
    # 막힌 채 끝난 세션은 목록에 남아도 도는 세션이 아니다(이슈 #20150)
    agents["bbbb2222"] = {**_agent("bbbb2222", "끝난 세션", state="blocked"), "pid": ""}
    assert issues._attach_form("tok", 1, sessions, agents) == ""


def test_attach_form_hardcodes_the_origin_even_if_the_form_sends_one(tmp_path):
    """출처는 화면이 못 고른다 — 폼에 칸이 없고 핸들러가 "attach" 로 박는다.

    `origin=launch` 하나면 손으로 띄운 세션이 무인 정리·판정 큐·
    `last_launch_session` 에 섞이고 `detach_session` 은 발사분을 안 떼 제품의
    도구로는 되돌릴 수도 없다(`_attach_core` 머리말의 400 검사가 막는 값).
    그래서 **폼 제출에 origin 이 실려 와도** 무시하는지까지 잰다."""
    _jobs_state(tmp_path, "bbbb2222")
    conn = _conn()
    iid = _mk(conn, "세션 연결")
    conn.close()
    html = issues._attach_form("tok", iid, [], {"bbbb2222": _agent(
        "bbbb2222", "도는 세션")})
    assert 'name="origin"' not in html, "폼이 출처를 고르게 하면 안 된다"
    code, _body, loc = issues.handle_attach_form(
        iid, {"token": ["tok"], "bg_id": ["bbbb2222"], "origin": ["launch"]})
    assert code == 200 and loc == f"/issues/{iid}"
    conn = _conn()
    rows = tracker.sessions_for(conn, iid)
    conn.close()
    assert [r["origin"] for r in rows] == ["attach"], \
        "폼이 보낸 출처가 그대로 저장됐다"


def test_attach_form_route_is_in_the_allowlist():
    """허용목록(`parse_issue_path`)이 첫 관문이다 — 여기 없으면 폼 elif 가
    아예 못 받는다. CLI 평문 경로(`is_attach_call`)와도 갈려야 한다."""
    assert console.parse_issue_path("/issues/378/attach-form") == (
        378, "attach-form")
    assert console.is_attach_call("/issues/378/attach-form") is False
    assert console.is_attach_call("/issues/378/attach") is True


def test_attach_form_shows_up_on_the_real_issue_screen():
    """진짜 렌더 경로를 지나야 한다 — Task 9 눈 확인 전까지 이게 유일한
    방어선이다. 단언은 태그 경계로 잰다(낱말만 보면 같은 카드의 다른 문구가
    우연히 통과시킨다)."""
    conn = _conn()
    iid = _mk(conn, "세션 연결")
    conn.close()
    code, html = issues.render_issue_detail(
        "tok", iid, agents={"bbbb2222": _agent("bbbb2222", "도는 세션")})
    assert code == 200
    assert f'action="/issues/{iid}/attach-form"' in html
    assert "붙이기</button>" in html
    assert 'value="bbbb2222"' in html
    # 조회 실패면 폼이 통째로 빠진다 — 화면은 그대로 뜬다.
    _code, html2 = issues.render_issue_detail("tok", iid, agents=None)
    assert "/attach-form" not in html2


def test_attach_form_says_it_when_only_the_name_failed(tmp_path, monkeypatch):
    """이름만 못 고쳤으면 `?renamed=0` 을 실어 보낸다.

    평문 입구는 그 사실을 `msg` 꼬리로 말하지만 화면 입구는 문구를 버린다 —
    그대로 두면 사람은 「붙었다」만 보고 목록의 `#N` 이 왜 그대로인지 모른다.
    **`is False` 여야 한다**: `None`(고칠 일 없었음)까지 걸면 있지도 않은
    실패를 띄운다."""
    _jobs_state(tmp_path, "bbbb2222")
    conn = _conn()
    iid = _mk(conn, "세션 연결")
    conn.close()
    monkeypatch.setattr(issues.claude_run, "rename_session",
                        lambda bg, no, jobs_dir=None: False)
    code, body, loc = issues.handle_attach_form(iid, {"bg_id": ["bbbb2222"]})
    assert (code, body) == (200, "")
    assert loc == f"/issues/{iid}?renamed=0"
    # 이름까지 고쳐졌으면 표식을 안 싣는다
    monkeypatch.setattr(issues.claude_run, "rename_session",
                        lambda bg, no, jobs_dir=None: True)
    conn = _conn()
    jid = _mk(conn, "또 다른 이슈")
    conn.close()
    _code, _body, loc2 = issues.handle_attach_form(jid, {"bg_id": ["bbbb2222"]})
    assert loc2 == f"/issues/{jid}" and "renamed" not in loc2
    # renamed=None(고칠 일이 없었음)은 실패가 아니다 — `not` 으로 재면 걸린다
    monkeypatch.setattr(issues, "_attach_core",
                        lambda *a, **kw: dict(code=200, msg="", primary=jid,
                                              renamed=None))
    _code, _body, loc3 = issues.handle_attach_form(jid, {"bg_id": ["bbbb2222"]})
    assert "renamed" not in loc3, "renamed=None 을 실패로 읽었다"


def test_attach_form_refuses_loudly(monkeypatch):
    """거절은 302 가 아니라 화면이다 — 접으면 아무것도 안 붙은 상태가
    성공처럼 보인다(`handle_next` 와 같은 계약)."""
    conn = _conn()
    iid = _mk(conn, "세션 연결")
    conn.close()
    monkeypatch.setattr(issues.claude_run, "rename_session",
                        lambda bg, no, jobs_dir=None: pytest.fail(
                            "거절인데 이름을 고쳤다"))
    code, body, loc = issues.handle_attach_form(iid, {"bg_id": ["zzzz9999"]})
    assert code == 404 and loc == "", "실패를 302 로 접으면 안 된다"
    assert "붙이지 못했다" in body
    conn = _conn()
    assert tracker.sessions_for(conn, iid) == []
    conn.close()


def test_attach_form_post_does_not_fall_through_to_handle_update(live, tmp_path):
    """**catch-all 덮어쓰기 그물**(브리프 결함 1).

    `/issues` POST 분기의 끝은 `handle_update` 다 — 액션 elif 가 없으면 404 가
    아니라 **제목·본문이 폼에 없는 빈 값으로 덮어써진다**. 이 판의 폼은
    title/body/state 를 안 실으므로 그 사고가 그대로 재현된다. 소켓을 지나며
    재는 이유는 라우트(허용목록 → 토큰 → elif → 공유 302)를 한 줄도 안
    건너뛰기 위해서다."""
    _jobs_state(tmp_path, "bbbb2222")
    conn = _conn()
    iid = tracker.create(conn, "덮어쓰이면 안 되는 제목", body="본문도 남아야 한다", size="M")
    conn.close()
    code, loc, _text = live.post(f"/issues/{iid}/attach-form",
                                 {"bg_id": "bbbb2222"}, token="tok")
    assert code == 302 and loc == f"/issues/{iid}", loc
    conn = _conn()
    row = tracker.get(conn, iid)
    rows = tracker.sessions_for(conn, iid)
    conn.close()
    assert row["title"] == "덮어쓰이면 안 되는 제목", \
        "catch-all(handle_update)로 새어 제목이 빈 값으로 덮어써졌다"
    assert row["body"] == "본문도 남아야 한다"
    assert [(r["bg_id"], r["origin"]) for r in rows] == [("bbbb2222", "attach")]
    # 토큰이 없으면 아무것도 안 붙는다(폼 계약 — 헤더 토큰이 아니다)
    code, _loc, _text = live.post(f"/issues/{iid}/attach-form",
                                  {"bg_id": "bbbb2222"})
    assert code == 403


def test_rename_failure_toast_rides_the_query_param(live):
    """`?renamed=0` 이 상세 화면의 토스트가 된다 — `?added=` 와 같은 관용구."""
    conn = _conn()
    iid = _mk(conn, "세션 연결")
    conn.close()
    code, html = live.get(f"/issues/{iid}?renamed=0")
    assert code == 200
    assert "세션 이름은 못 고쳤다" in html and 'class="toast"' in html
    code, plain = live.get(f"/issues/{iid}")
    assert code == 200 and "세션 이름은 못 고쳤다" not in plain, \
        "표식 없이도 실패 토스트가 뜬다"


def test_console_only_lets_digits_reach_the_toast(live, monkeypatch):
    """`?renamed=` 는 `?added=` 와 **같은 폭**(숫자만)으로 거른다 — 그 자리
    주석이 "임의 문자열이 토스트로 화면에 오르면 안 된다"고 못 박았다."""
    seen = {}

    def _spy(*a, **kw):
        seen.update(kw)
        return 200, "<html>ok</html>"

    monkeypatch.setattr(issues, "render_issue_detail", _spy)
    live.get("/issues/1?renamed=zzsentinel")
    assert seen["renamed"] is None, "숫자 아닌 값이 렌더까지 갔다"
    live.get("/issues/1?renamed=0")
    assert seen["renamed"] == 0


# ── Task 9 — SessionStart 주입(`hooks/session-issue-context.py`). 붙은 사실은
#    DB 에 남는데 세션 **안**에서는 안 보인다. 그 한 줄을 세션 시작에 되읽어,
#    재개·이어달리기 세션이 자기 출처를 잃지 않게 한다. ────────────────────

# CLI 무인자 출력의 실제 모양(`bin/issue-attach.main`:
# `f"{mark} #{r['id']} [{r['state']}] {r['title']} ({r['origin']})"`).
_LISTED = ("★ #378 [open] 세션↔이슈 연결 (attach)\n"
           "  #380 [open] /code Find in Files 강화 (commit)\n")


def _load_hook():
    """`hooks/session-issue-context.py` 를 **고유 모듈명으로** 싣는다.

    파일명에 하이픈이 있어 평범한 `import` 가 애초에 안 되고,
    `sys.path.insert` 는 금지다(같은 이름을 남이 먼저 올려 두면 — `tests/test_infra.py` 가
    `tools/relay/relay.py` 를 `sys.modules["relay"]` 에 올린다 — monkeypatch 가 남의 모듈에 붙는다).

    경로는 **이 트리 안 플러그인 원본**이다(`claude-plugin/hooks/`, 이슈 #1107 — 옛
    `hooks/session-issue-context.py` 는 그 원본을 가리키는 호환 심링크다)."""
    p = (pathlib.Path(__file__).resolve().parents[1]
         / "claude-plugin" / "hooks" / "session-issue-context.py")
    spec = importlib.util.spec_from_loader(
        "session_issue_context",
        importlib.machinery.SourceFileLoader("session_issue_context", str(p)))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _attach_cli(tmp_path):
    """가짜 관제소 트리의 `bin/issue-attach` 자리(`_hook_with_stub_cli` 가 만든다)."""
    return tmp_path / "tree" / "bin" / "issue-attach"


def _hook_with_stub_cli(tmp_path, monkeypatch, **fake):
    """(훅, 가짜 subprocess) — 실행권한 있는 가짜 `issue-attach` 를 둔 관제소 트리를 물린 훅.

    훅이 CLI 를 찾는 게이트(`wdtree.cli` —
    트리의 `bin/` 에 실행 파일이 있는가)를 **진짜로** 지나되(스텁하면 그 게이트의 그물이
    사라진다) 실행은 안 되게 `subprocess` 모듈 참조만 갈아 끼운다. 트리는 `WATCHDOG_TREE` 로
    고정한다 — 머신의 `watchdog` 명령에 기대지 않고, 라이브 관제소로는 한 바이트도 안 나간다."""
    tree = tmp_path / "tree"
    (tree / "bin").mkdir(parents=True, exist_ok=True)
    (tree / "config.py").write_text("", encoding="utf-8")
    for name in ("watchdog", "issue-attach"):
        (tree / "bin" / name).write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        (tree / "bin" / name).chmod(0o755)
    monkeypatch.setenv("WATCHDOG_TREE", str(tree))
    hook = _load_hook()
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID",
                       "aaaa1111-2222-3333-4444-555555555555")
    sub = _FakeSubprocess(**fake)
    monkeypatch.setattr(hook, "subprocess", sub)
    return hook, sub


def test_session_hook_injects_with_the_key_the_cli_actually_reads(
        tmp_path, monkeypatch, capsys):
    """주입 형태는 취향이 아니라 실측이다.

    claude 2.1.263 바이너리 실측: JSON 이 아닌 stdout 은
    `(t==="UserPromptSubmit"||t==="UserPromptExpansion")` 일 때만 컨텍스트로
    실리고 나머지 이벤트는 `answer:{}` 로 **버려진다**. SessionStart 를 읽는
    자리는 `hookSpecificOutput.additionalContext` 하나뿐이다
    (`case"SessionStart":D.additionalContext=e.hookSpecificOutput.additionalContext`).
    그래서 이 키가 어긋나면 훅은 에러가 아니라 **침묵**으로 죽는다 —
    이 판이 막으려던 바로 그 실패 모양이라 단언으로 박는다.

    조회는 **무인자**여야 한다: `bin/issue-attach` 는 인자 없이 부르면
    `CLAUDE_CODE_SESSION_ID` 로 자기 자신을 찾아 역조회한다."""
    hook, sub = _hook_with_stub_cli(tmp_path, monkeypatch, out=_LISTED)

    hook.main()

    payload = json.loads(capsys.readouterr().out)
    spec = payload["hookSpecificOutput"]
    assert spec["hookEventName"] == "SessionStart"
    ctx = spec["additionalContext"]
    assert "#378" in ctx and "#380" in ctx, ctx
    assert "★" in ctx, "주 이슈 표식이 사라지면 두 이슈의 우열을 못 읽는다"
    assert "issue-report" in ctx and "issue-close" in ctx
    assert sub.calls == [[str(_attach_cli(tmp_path))]], "무인자 역조회가 아니다"


def test_session_hook_bounds_the_wait(tmp_path, monkeypatch):
    """기다림에 **상한**이 있어야 한다 — 세션 시작마다 도는 자리다.

    `bin/issue-attach` 자신의 HTTP 타임아웃은 30초다(Task 4 에서 10→30).
    여기서 안 자르면 관제소가 안 뜨는 날 이 머신의 **모든** 세션 시작이
    그만큼 멈춘다(실측 2026-09-07: 닿을 수 없는 주소로 12초까지 매달렸고,
    상한을 걸면 3.02초에 끊겼다. 프로세스가 죽어 연결이 거절되는 흔한 쪽은
    0.04초다).

    `stdin` 을 끊는 것도 같은 계약이다 — 훅이 물고 있는 것은 harness 가 쓰는
    페이로드 파이프라, 자식에게 그대로 물리면 남의 입력을 자식이 먹는다.
    `capture_output`·`text` 는 결과를 **문자열로** 받기 위한 것이고, 빠지면
    `p.stdout` 이 None/bytes 가 되어 훅이 조용히 아무것도 안 싣는다."""
    hook, sub = _hook_with_stub_cli(tmp_path, monkeypatch, out=_LISTED)

    hook.main()

    kw = sub.kwargs[0]
    assert "timeout" in kw, "상한이 없다 — CLI 의 30초를 그대로 문다"
    assert 0 < kw["timeout"] <= 5, kw["timeout"]
    assert kw["stdin"] is subprocess.DEVNULL, "훅 페이로드 파이프를 자식에게 물렸다"
    assert kw.get("capture_output") is True and kw.get("text") is True


def test_session_hook_is_silent_without_a_session_id(
        tmp_path, monkeypatch, capsys):
    """세션 id 가 없으면 **프로세스도 안 띄운다**.

    CLI 는 그 경우 rc=1 로 떨어지므로 결과는 어차피 침묵이지만, 세션 시작마다
    헛프로세스를 하나 띄우는 것은 이 훅이 지불하면 안 되는 비용이다. 빈
    문자열·공백만 있는 값도 없는 것으로 본다(`bin/issue-attach.own_bg_id`
    와 같은 판정)."""
    hook, sub = _hook_with_stub_cli(tmp_path, monkeypatch, out=_LISTED)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID")

    hook.main()

    assert capsys.readouterr().out == ""
    assert sub.calls == [], "세션 id 도 없는데 프로세스를 띄웠다"

    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "   ")
    hook.main()
    assert capsys.readouterr().out == ""
    assert sub.calls == [], "공백만 있는 값을 세션 id 로 받았다"


def test_session_hook_is_silent_before_the_cli_is_deployed(
        tmp_path, monkeypatch, capsys):
    """배포 전에는 **조회를 시도조차 안 한다**(옛 relay 승계와 같은
    게이트). 실측 2026-09-07: 머지 전 `<관제소>/bin/issue-attach`
    는 존재하지 않는다 — 이 훅은 그동안 통째로 no-op 이어야 한다.

    실행권한만 빠진 경우도 같다(배포가 `bin/*` 를 모드까지 옮기지 못한 날)."""
    hook, sub = _hook_with_stub_cli(tmp_path, monkeypatch, out=_LISTED)
    cli = _attach_cli(tmp_path)
    cli.unlink()

    hook.main()

    assert capsys.readouterr().out == ""
    assert sub.calls == [], "배포 전인데 프로세스를 띄웠다"

    cli.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    cli.chmod(0o644)
    hook.main()
    assert capsys.readouterr().out == ""
    assert sub.calls == [], "실행권한이 없는데 띄웠다"


def test_session_hook_is_silent_when_nothing_is_attached(
        tmp_path, monkeypatch, capsys):
    """안 붙은 세션에는 **아무것도** 주입하지 않는다.

    세션 대부분이 이슈 없는 잡일이라(실측: 손 발화 316건 중 재료가 있는 것 9%)
    매번 "이슈 없음"을 주입하면 그 줄이 신호가 아니라 배경이 된다. CLI 가
    그때 내는 줄은 `f"{bg} — 붙은 이슈가 없다"` 다."""
    hook, _sub = _hook_with_stub_cli(tmp_path, monkeypatch,
                                     out="aaaa1111 — 붙은 이슈가 없다\n")

    hook.main()

    assert capsys.readouterr().out == ""


def test_session_hook_is_silent_when_the_cli_fails(
        tmp_path, monkeypatch, capsys):
    """rc 가 0이 아니면 stdout 에 뭐가 있든 안 싣는다.

    CLI 는 오류를 stderr 로 내지만(`관제소에 닿지 못했다…`), 그 판정을 rc 로
    안 하면 반쯤 나온 목록·옛 캐시가 이슈 목록인 척 주입된다."""
    hook, _sub = _hook_with_stub_cli(tmp_path, monkeypatch, rc=1, out=_LISTED,
                                     err="관제소에 닿지 못했다(…)")

    hook.main()

    assert capsys.readouterr().out == ""


def test_session_hook_swallows_timeout_and_spawn_failure(
        tmp_path, monkeypatch, capsys):
    """상한에 걸리거나 아예 못 띄워도 **예외가 세션으로 새면 안 된다**.

    이 훅이 죽으면 harness 는 그것을 화면 경고로 알린다 — 이슈에 안 붙은
    세션(대다수)까지 매 시작마다 그 경고를 보게 된다."""
    hook, _sub = _hook_with_stub_cli(
        tmp_path, monkeypatch,
        raises=subprocess.TimeoutExpired(cmd=["issue-attach"], timeout=3))
    hook.main()
    assert capsys.readouterr().out == ""

    hook2, _s2 = _hook_with_stub_cli(tmp_path, monkeypatch,
                                     raises=OSError("Exec format error"))
    hook2.main()
    assert capsys.readouterr().out == ""


def test_session_hook_only_carries_lines_that_name_an_issue(tmp_path):
    """주입문에는 **이슈 번호가 있는 줄만** 싣는다.

    CLI 가 앞으로 안내문을 한 줄 더 내더라도 그것이 이슈 목록인 척 세션마다
    주입되면 안 된다. 반대 방향(형식을 통째로 앵커)으로 조이지 않은 이유는
    띄어쓰기 하나로 기능이 죽는 것보다 못 알아본 줄을 안 싣는 편이 낫기
    때문이다."""
    hook = _load_hook()
    assert hook.build_context("") == ""
    assert hook.build_context(None) == ""
    assert hook.build_context("bbbb2222 — 붙은 이슈가 없다") == ""
    ctx = hook.build_context("경고: 앞으로 늘어날 안내문\n"
                             "★ #378 [open] 제목 (attach)\n")
    assert "앞으로 늘어날 안내문" not in ctx and "#378" in ctx


def test_settings_registers_the_hook_without_dropping_sync_pull():
    """등록은 **한 자리**다 — 세션 쪽 플러그인 `watchdog` 의 `hooks/hooks.json`(이슈 #1107).

    이 훅은 등록 없이는 영영 안 돈다(파일만 있으면 아무 일도 일어나지 않는다). 사용자 머신
    전환(판 C)이 `settings.json` 의 줄을 빼고 플러그인으로 옮겼다 — 두 자리에 다 있으면 세션마다
    두 번 돈다. 그리고 그 배열의 기존 `sync-pull.sh` 는 남아 있어야 한다(줄 빼기가 곧 남의 훅을
    지우는 것이 되는 자리라, 남은 것을 그물로 잡는다). 훅은 **플러그인이 켜져 있는 동안에만** 돈다 —
    그래서 `settings.json` 이 `watchdog@watchdog` 를 켜 두고 그 마켓을 아는지도 잰다."""
    p = skip_without_claude_home("settings.json")             # claude-home 의 하네스 설정(트리 밖)
    settings = json.loads(p.read_text(encoding="utf-8"))
    assert settings.get("enabledPlugins", {}).get("watchdog@watchdog") is True, \
        "플러그인 watchdog@watchdog 이 꺼져 있다 — 훅 넷이 하나도 안 돈다"
    if "extraKnownMarketplaces" in settings:
        assert "watchdog" in settings["extraKnownMarketplaces"], "마켓 watchdog 이 알려지지 않았다"
    entries = settings["hooks"]["SessionStart"]
    cmds = [h["command"] for g in entries for h in g["hooks"]]
    assert any("sync-pull.sh" in c for c in cmds), "기존 SessionStart 훅이 사라졌다"
    assert not any("session-issue-context.py" in c for c in cmds), \
        "settings.json 에도 남아 플러그인 등록과 겹친다 — 세션마다 두 번 돈다"
    # code-inbox 배선도 플러그인 한 자리다 — 옛 claude-home 훅 그물(`hooks/test_code_inbox.py`)이 재던 대조를 옮겼다
    # (이슈 #2294 판 A 작업 4 — 그 그물은 `tests/plugin_hooks/` 로 와 claude-home 자리를 보지 않는다).
    assert not any("code-inbox" in h.get("command", "")
                   for gs in settings.get("hooks", {}).values() for g in gs for h in g.get("hooks", [])), \
        "settings.json 에도 code-inbox 배선이 남아 플러그인 등록과 겹친다 — 이벤트마다 두 번 돈다"
    plugin = pathlib.Path(__file__).resolve().parents[1] / "claude-plugin" / "hooks" / "hooks.json"
    pentries = json.loads(plugin.read_text(encoding="utf-8"))["hooks"]["SessionStart"]
    ours = [h for g in pentries for h in g["hooks"]
            if "session-issue-context.py" in h["command"]]
    assert len(ours) == 1, pentries
    # harness 쪽 상한도 함께 건다 — 훅 안의 상한이 무슨 이유로든 안 걸리면
    # 기본 타임아웃(분 단위)까지 세션 시작이 매달린다.
    assert 0 < ours[0]["timeout"] <= 10, ours[0]


# ── 최종 리뷰 수리 — 접면 결함(옵션 승계·반복 쓰기) ───────────────────────────
#    두 건 다 게이트와 짐이 **다른 태스크**에 있어 태스크별 리뷰가 구조적으로
#    못 보던 자리다. 그물도 접면에 건다: 유닛이 아니라 네 호출부를 **지나가며**
#    `_auto_launch` 가 실제로 받는 행을 잰다.

_LAUNCH_OPTS = dict(ctx_max=95, model="opus", effort="high",
                    skip_perms=1, notify=1)


def _issue_with_launch_row_and_a_newer_attach(conn, title, **kw):
    """발사분(옵션 가득) + **그보다 늦게 시작한** 붙인 세션.

    이 배치가 결함의 전제다 — `sessions_for(...)[0]` 은 옵션이 하나도 없는
    붙인 행이고, 발사 옵션은 그 아래 발사분에만 있다."""
    iid = tracker.create(conn, title, size=kw.pop("size", "M"), **kw)
    conn.execute(
        "INSERT INTO issue_session(issue_id,tmux,claude_sid,created,bg_id,"
        "origin,auto_next,ctx_max,model,effort,skip_perms,notify)"
        " VALUES(?,?,?,?,?,'launch',1,?,?,?,?,?)",
        (iid, "발사분", "", "2026-09-07T08:00:00", "aaaa1111",
         _LAUNCH_OPTS["ctx_max"], _LAUNCH_OPTS["model"],
         _LAUNCH_OPTS["effort"], _LAUNCH_OPTS["skip_perms"],
         _LAUNCH_OPTS["notify"]))
    conn.commit()
    _attach_row(conn, iid, "bbbb2222", "2026-09-07T09:00:00")
    newest = tracker.sessions_for(conn, iid)[0]
    assert newest["bg_id"] == "bbbb2222" and not newest["notify"], \
        "전제: 전체 최신 행은 옵션이 빈 붙인 세션이다"
    return iid


def _assert_launch_options_survived(seen, where):
    """`_auto_launch` 가 받은 행이 **발사분**이어야 한다.

    붙인 행이 오면 후속 회차만 `notify`·`skip_perms` 가 조용히 꺼지고
    model·effort 가 설정 기본으로 떨어진다 — `_auto_launch` 머리말이 이름을
    붙여 둔 해다(권한 프롬프트 고착 · 완주해도 알림 없음)."""
    assert seen, f"{where}: `_auto_launch` 자리에 아예 안 닿았다"
    row = seen[0]
    assert row.get("bg_id") == "aaaa1111", \
        f"{where}: 옵션 출처가 붙인 세션이다 — {row.get('bg_id')}"
    for k, v in _LAUNCH_OPTS.items():
        assert row.get(k) == v, f"{where}: {k} 승계 실패 — {row.get(k)} != {v}"


@pytest.fixture
def seen_auto_launch(monkeypatch):
    """`_auto_launch` 가 받은 **옵션 출처 행**을 모은다(발사는 안 한다)."""
    seen = []

    def _stub(conn, new_id, last, **kw):
        seen.append(dict(last))
        return "launched · ab12cd34 (스텁)"

    monkeypatch.setattr(issues, "_auto_launch", _stub)
    return seen


def test_close_next_pan_inherits_options_from_the_launch_row(seen_auto_launch):
    """닫기 → 다음 판 이어발사(`issues.py` handle_close_api)."""
    conn = _conn()
    iid = _issue_with_launch_row_and_a_newer_attach(conn, "판 1")
    tracker.create(conn, "판 2", parent_id=iid, size="M")
    conn.close()
    code, text = issues.handle_close_api(iid, "끝", no_report="스모크",
                                         end="완료")
    assert code == 200, text
    _assert_launch_options_survived(seen_auto_launch, "닫기 → 다음 판")


def test_handoff_followup_inherits_options_from_the_launch_row(
        seen_auto_launch):
    """인계 → 후속 자동발사(`issues.py` handle_handoff_api)."""
    conn = _conn()
    iid = _issue_with_launch_row_and_a_newer_attach(conn, "인계 원본")
    conn.close()
    code, text = issues.handle_handoff_api(iid, "후속", "본문")
    assert code == 200, text
    _assert_launch_options_survived(seen_auto_launch, "인계 → 후속")


def test_push_resume_inherits_options_from_the_launch_row(
        tmp_path, monkeypatch, seen_auto_launch):
    """push 재개(`batch.resume_on_push`) — 여기는 `_auto_launch` 를 **무조건**
    부르므로 붙인 세션이 있는 이슈는 push 마다 옵션을 잃었다."""
    monkeypatch.setattr(batch, "PUSH_STATE_PATH",
                        str(tmp_path / "push-state.json"))
    conn = _conn()
    _issue_with_launch_row_and_a_newer_attach(conn, "push 대기",       # 저장소를 정한 대기(이슈 #20179 판 2)
                                              tags=batch.WAIT_PUSH_TAG + ",repo:edge")
    conn.close()
    batch.resume_on_push(tip="aaa1111")            # 기준선
    batch.resume_on_push(tip="bbb2222")            # tip 변화 → 재개
    _assert_launch_options_survived(seen_auto_launch, "push 재개")


def test_merge_resume_inherits_options_from_the_launch_row(seen_auto_launch):
    """머지 재개(`batch.resume_on_merge`) — push 재개와 같은 모양."""
    conn = _conn()
    parent = tracker.create(conn, "머지된 판", size="M")
    _issue_with_launch_row_and_a_newer_attach(conn, "머지 대기",
                                              parent_id=parent,
                                              tags=batch.WAIT_MERGE_TAG)
    conn.close()
    batch.resume_on_merge(parent, "abc1234def")
    _assert_launch_options_survived(seen_auto_launch, "머지 재개")


def test_auto_launch_still_uses_the_newest_row_when_nothing_was_launched(
        seen_auto_launch):
    """**양 상태** — 발사분이 하나도 없으면 종전대로 전체 최신 행을 쓴다.

    좁히기가 "없던 승계"를 없애면 안 된다. 발사분이 없는 이슈에서
    `last_launch_session` 은 `{}` 라, `or` 폴백이 없으면 `_auto_launch` 가
    빈 dict 를 받아 ctx_max·model·effort 가 통째로 설정 기본으로 떨어진다.
    (auto_next 게이트는 여전히 꺼져 있으므로 이 갈래를 재려면 게이트를 인자로
    받는 재개 경로를 써야 한다 — `resume_on_*` 이 `_auto_launch` 를 무조건
    부르는 성질이 여기서 그물이 된다.)"""
    conn = _conn()
    parent = tracker.create(conn, "머지된 판", size="M")
    iid = tracker.create(conn, "붙인 세션뿐", parent_id=parent,
                         tags=batch.WAIT_MERGE_TAG, size="M")
    conn.execute(
        "INSERT INTO issue_session(issue_id,tmux,claude_sid,created,bg_id,"
        "origin,attached_at,ctx_max,model) VALUES(?,?,?,?,?,?,?,?,?)",
        (iid, "손 세션", "", "2026-09-07T09:00:00", "bbbb2222", "attach",
         "2026-09-07T11:00:00", 88, "sonnet"))
    conn.commit()
    assert tracker.last_launch_session(conn, iid) == {}, "전제: 발사분이 없다"
    conn.close()
    batch.resume_on_merge(parent, "abc1234def")
    assert seen_auto_launch, "재개 경로에 안 닿았다"
    row = seen_auto_launch[0]
    assert row.get("bg_id") == "bbbb2222" and row.get("ctx_max") == 88 \
        and row.get("model") == "sonnet", \
        f"발사분이 없으면 전체 최신 행이 그대로 와야 한다 — {row}"


@pytest.mark.parametrize("lane", ["push", "merge"])
@pytest.mark.parametrize("with_attach", [True, False], ids=["attach-below", "repair-only"])
def test_resume_fallback_skips_a_merge_repair_row(tmp_path, monkeypatch, seen_auto_launch,
                                                  lane, with_attach):
    """발사분이 없을 때의 폴백 행은 머지 수리 행(`origin='repair'`)을 건너뛴다(이슈 #841 PF-T4c).

    수리 세션은 머지 워커가 권한 우회(skip_perms=1)로 띄운 행이다 — 그 행이 전체 최신 행이라고
    폴백으로 넘기면 아무도 고르지 않은 권한 우회가 무인 재개 발사에 실린다. 그 아래 붙인 행이
    있으면 그 행이 폴백이고(위 테스트와 같은 승계), 수리 행뿐이면 빈 옵션(설정 기본)이다."""
    if lane == "push":
        monkeypatch.setattr(batch, "PUSH_STATE_PATH",
                            str(tmp_path / "push-state.json"))
    conn = _conn()
    parent = tracker.create(conn, "머지된 판", size="M")
    tag = batch.WAIT_PUSH_TAG + ",repo:edge" if lane == "push" else batch.WAIT_MERGE_TAG
    iid = tracker.create(conn, "수리 행이 최신", parent_id=parent, tags=tag, size="M")
    if with_attach:
        _attach_row(conn, iid, "bbbb2222", "2026-09-07T09:00:00")
    conn.execute(
        "INSERT INTO issue_session(issue_id,tmux,claude_sid,created,bg_id,origin,"
        "skip_perms,model) VALUES(?,?,?,?,?,'repair',1,'opus')",
        (iid, "머지 수리", "", "2026-09-07T10:00:00", "dddd4444"))
    conn.commit()
    newest = tracker.sessions_for(conn, iid)[0]
    assert newest["origin"] == "repair" and newest["skip_perms"] == 1, "전제: 최신 행은 수리 행이다"
    assert tracker.last_launch_session(conn, iid) == {}, "전제: 발사분이 없다"
    conn.close()
    if lane == "push":
        batch.resume_on_push(tip="aaa1111")        # 기준선
        batch.resume_on_push(tip="bbb2222")        # tip 변화 → 재개
    else:
        batch.resume_on_merge(parent, "abc1234def")
    assert len(seen_auto_launch) == 1, "재개 경로에 안 닿았다"
    row = seen_auto_launch[0]
    assert not row.get("skip_perms") and row.get("origin") != "repair", \
        f"수리 행의 권한 우회가 재개 발사로 샜다 — {row}"
    assert row.get("bg_id") == ("bbbb2222" if with_attach else None), row


def test_rename_does_not_rewrite_a_file_that_already_has_the_tag(tmp_path):
    """같은 이름을 다시 박지 않는다 — 반복 호출은 **파일을 안 건드린다**.

    `_attach_core` 는 이미 붙어 있던 세션에도 `rename_session` 을 부르고,
    Task 5 의 커밋 훅이 `[#N]` 커밋마다 그 경로를 탄다. 무조건 쓰면 남의
    `state.json` 을 하루에도 수십 번 통째로 갈아 끼우고, 그때마다 우리
    `json.load()` 와 `os.replace()` 사이에 떨어진 CLI 의 쓰기가 사라진다.
    짝인 `strip_issue_tag` 는 이미 이 계약이다(뗄 접두가 없으면 안 건드리고
    True).

    `os.replace` 는 새 임시 파일로 갈아 끼우므로 **inode 가 반드시 바뀐다** —
    벽시계에 기대지 않고도 쓰기 여부를 가른다."""
    d = tmp_path / "aaaa1111"
    d.mkdir()
    p = d / "state.json"
    p.write_text(json.dumps({"name": "세션 이름", "nameSource": "auto",
                             "cwd": "~"}), encoding="utf-8")
    assert claude_run.rename_session("aaaa1111", 378, str(tmp_path)) is True
    first = p.read_text(encoding="utf-8")
    st = os.stat(p)
    assert json.loads(first)["name"] == "#378 세션 이름"

    assert claude_run.rename_session("aaaa1111", 378, str(tmp_path)) is True, \
        "이미 맞는 이름이어도 계약은 True 다(화면 입구가 `is False` 만 본다)"
    st2 = os.stat(p)
    assert p.read_text(encoding="utf-8") == first, "내용이 바뀌었다"
    assert (st2.st_ino, st2.st_mtime_ns) == (st.st_ino, st.st_mtime_ns), \
        "같은 이름을 다시 박느라 파일을 통째로 갈아 끼웠다(유실 창을 또 열었다)"
    assert not list(d.glob("*.tmp")), "임시 파일 잔재"


def test_rename_still_writes_when_only_the_name_source_is_wrong(tmp_path):
    """**양 상태** — 이름은 같은데 `nameSource` 가 'auto' 면 안 됐다.

    그 상태로 두면 harness 가 제목을 다시 지어 우리 이름을 덮는다. 「이미
    됐다」로 접으면 안 쓰는 최적화가 기능을 지운다."""
    d = tmp_path / "bbbb2222"
    d.mkdir()
    p = d / "state.json"
    p.write_text(json.dumps({"name": "#378 세션 이름", "nameSource": "auto"}),
                 encoding="utf-8")
    st = os.stat(p)
    assert claude_run.rename_session("bbbb2222", 378, str(tmp_path)) is True
    assert json.loads(p.read_text(encoding="utf-8"))["nameSource"] == "user"
    assert os.stat(p).st_ino != st.st_ino, "안 쓰고 넘어갔다 — 이름이 곧 덮인다"
