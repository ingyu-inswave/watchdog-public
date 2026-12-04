"""관리자 셸의 사람 설정 명령 `watchdog user pref <GitHub 아이디> <키> [<값>]`(이슈 #1165 A11, 결정 D4).

`bin/user` 는 콘솔 머신 셸에서 DB 를 직접 여는 CLI 라 자식 프로세스로 돌리되, DB 는 시험마다의 tmp 파일이고
(env `WATCHDOG_TRACKER_DB`) 모드는 env `WATCHDOG_MODE` 로 세운다(`test_people_cli` 와 같은 틀). 값 꼴은 제출 트리거가
읽는 자리(`team_queue.submit_mode`·`submit_schedule`)가 그대로 받는 꼴이어야 한다."""
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import config
import people
import team_queue
import tracker

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN_USER = os.path.join(WD, "bin", "user")


@pytest.fixture
def env(tmp_path):
    return dict(os.environ, WATCHDOG_TRACKER_DB=tracker.DB_PATH, WATCHDOG_MODE="team", HOME=str(tmp_path))


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    c = tracker.connect()
    yield c
    c.close()


def run(env, *args):
    return subprocess.run([sys.executable, BIN_USER, *args], cwd=WD, env=env, capture_output=True,
                          text=True, timeout=60)


def _alice(db):
    return people.add(db, "alice", role="member")


def test_pref_set_and_get(env, db):
    uid = _alice(db)
    r = run(env, "pref", "alice", "merge.submit_mode")
    assert r.returncode == 0, r.stderr
    assert "(없음)" in r.stdout                       # 아직 안 정했다 — 팀 기본을 따른다
    r = run(env, "pref", "alice", "merge.submit_mode", '{"edge":"schedule"}')
    assert r.returncode == 0, r.stderr
    r = run(env, "pref", "alice", "merge.submit_schedule", '{"edge": "mon-fri 07:30,12:00,18:00"}')
    assert r.returncode == 0, r.stderr
    mode = people.pref_get(db, "merge.submit_mode", uid)
    sched = people.pref_get(db, "merge.submit_schedule", uid)
    assert json.loads(mode) == {"edge": "schedule"}
    assert json.loads(sched) == {"edge": "mon-fri 07:30,12:00,18:00"}
    # 제출 트리거가 읽는 자리 그대로 받는다.
    assert team_queue._per_repo(mode, "edge") == "schedule"
    assert team_queue.parse_schedule(team_queue._per_repo(sched, "edge"))
    r = run(env, "pref", "alice", "merge.submit_schedule")
    assert r.returncode == 0 and "mon-fri 07:30,12:00,18:00" in r.stdout
    # 빈 글은 지운다 — 팀 기본으로 돌아간다.
    r = run(env, "pref", "alice", "merge.submit_mode", "")
    assert r.returncode == 0, r.stderr
    assert people.pref_get(db, "merge.submit_mode", uid) == ""
    # 다른 사람의 설정에는 닿지 않는다.
    bob = people.add(db, "bob", role="member")
    assert people.pref_get(db, "merge.submit_mode", bob) == ""


def test_pref_empty_clears_row_back_to_default(env, db):
    """빈 글은 「지웠다 — 팀 기본을 따른다」 그대로 행을 지운다. `notify.digest_at` 은 빈 값이 「낮 묶음 끔」이라
    빈 값을 적어 두면 문구와 반대로 묶음이 꺼진다 — 지운 뒤엔 기본 두 칸으로 돌아간다."""
    import notify
    uid = _alice(db)
    r = run(env, "pref", "alice", "notify.digest_at", "09:00")
    assert r.returncode == 0, r.stderr
    assert notify.load_pref(db, uid)["digest_at"] == ("09:00",)
    r = run(env, "pref", "alice", "notify.digest_at", "")
    assert r.returncode == 0, r.stderr
    assert "지웠다" in r.stdout and "팀 기본" in r.stdout
    assert db.execute("SELECT COUNT(*) FROM user_setting WHERE user_id=? AND key='notify.digest_at'",
                      (uid,)).fetchone()[0] == 0
    assert notify.load_pref(db, uid)["digest_at"] == notify.DEFAULTS["digest_at"]


def test_pref_unknown_key_refused(env, db):
    _alice(db)
    for key in ("merge.auto", "merge.submit_mode_default", "nope"):
        r = run(env, "pref", "alice", key, "1")
        assert r.returncode == 1, (key, r.stdout)
        assert "사람 설정 키가 아니다" in r.stderr
    r = run(env, "pref", "nobody", "merge.submit_mode", '{"edge":"schedule"}')
    assert r.returncode == 1 and "그런 사람이 없다" in r.stderr
    assert db.execute("SELECT COUNT(*) FROM user_setting").fetchone()[0] == 0


@pytest.mark.parametrize("key,value", [
    ("merge.submit_mode", "schedule"),                       # 저장소 → 값 JSON 이어야 한다
    ("merge.submit_mode", '{"edge":"weekly"}'),              # 목록 밖 방법
    ("merge.submit_mode", '["edge"]'),
    ("merge.submit_mode", '{"":"schedule"}'),
    ("merge.submit_schedule", '{"edge":"mon-fri 7:3"}'),     # parse_schedule 이 못 읽는다
    ("merge.submit_schedule", '{"edge":"everyday 07:30"}'),
    ("merge.submit_schedule", '{"edge":""}'),
    ("merge.submit_schedule", "{깨진"),
    ("notify.discord_webhook", "https://example.com/hook"),  # 화면의 저장 게이트(defaults.accepts)와 같다
    ("code.server_url", "javascript:alert(1)"),              # 링크가 되는 값 — http(s) 만(이슈 #1246)
    ("code.server_url", "http://h/a b"),
])
def test_pref_value_must_parse(env, db, key, value):
    uid = _alice(db)
    r = run(env, "pref", "alice", key, value)
    assert r.returncode == 1, r.stdout
    assert people.pref_get(db, key, uid) == ""


def test_pref_code_server_url(env, db):
    """사람 code-server 주소(이슈 #1246)는 `watchdog user pref` 로 고친다 — 맥박이 채운 값을 사람이 덮는 길."""
    uid = _alice(db)
    r = run(env, "pref", "alice", "code.server_url", "https://192.0.2.5:9443")
    assert r.returncode == 0, r.stderr
    assert people.pref_get(db, "code.server_url", uid) == "https://192.0.2.5:9443"


def test_check_submit_pref_normalizes():
    assert team_queue.check_submit_pref("merge.submit_mode", ' { "edge" : "manual" } ') == '{"edge": "manual"}'
    with pytest.raises(ValueError):
        team_queue.check_submit_pref("merge.submit_mode", '{"edge": 1}')
