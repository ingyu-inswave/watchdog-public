"""핵심 자체 점검(이슈 #1051, 결정 1049.8) — 상태 저장소 백업 신선도와 TLS 인증서 만료.

두 점검은 home 플러그인(`checks`·`collectors`·`watch.gather`)에 있다가 핵심 tick 의 한 자리로 왔다. 판정
함수와 그 그물(이슈 #534·#732)은 옮겨 온 것이고, 새로 재는 것은 셋이다 — site.toml 에 백업 자리가 없으면
백업과 그 점검이 함께 꺼진다, 인증서가 없으면 TLS 점검이 꺼진다, 전이 때만 알린다(첫 관측 ok 는 조용하다).

`systemctl` 을 부르는 `unit_status` 는 루트 conftest 가 테스트마다 「못 읽음」 스텁으로 덮는다 — `tick.main`
을 지나가는 테스트가 진짜 사용자 매니저에 묻지 않게. 그 함수 자체는 수집 시점에 붙잡은 진짜 구현으로 잰다."""
import json
import os
import subprocess
import sys
import time

import pytest

import config
import selfcheck
import state_backup
import tlsserve
from helpers import capture_notes, notices_to_phone

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 수집 시점의 진짜 구현 — autouse 스텁은 테스트 함수가 돌 때 걸린다.
_REAL_UNIT_STATUS = selfcheck.unit_status


@pytest.fixture(autouse=True)
def _no_rules_measure(monkeypatch):
    """`run` 이 규칙 재기(이슈 #20293)를 실제로 돌려 알림을 더하지 않게 한다 — 규칙 알림은 `test_selfcheck_rules.py` 가 잰다."""
    monkeypatch.setattr(selfcheck, "_rules_data", lambda: None)
    monkeypatch.setattr(selfcheck, "_handoff_ids", lambda today: None)


# ── check_backup_state: 백업이 죽은 밤이 사람에게 닿는가(이슈 #534, home 에서 옮김) ──────────
#
# #531 의 백업은 퇴화하면 stderr 에 찍고 1 로 죽는데, **그 신호를 읽는 것이 아무 데도 없었다**. 잡아야 하는
# 실패는 셋이고 서로 갈린다 — A 마지막 실행 실패(service), B 타이머가 안 떠 있다(timer), C 아무것도 안
# 떨어진다(latest). A·B 가 멀쩡해도 C 가 빌 수 있다.

DAY = 86400
OKSVC = {"active_state": "inactive", "result": "success", "exit_status": 0}
OKTMR = {"active_state": "active", "result": "success", "exit_status": None}
NOW = 1_789_000_000


def _fresh(now=NOW, hours=3):
    return {"dir": "d/2026-09-13", "at": now - hours * 3600}


def _bs(service=OKSVC, timer=OKTMR, latest=None, now=NOW, max_age_sec=2 * DAY):
    return selfcheck.check_backup_state(service, timer,
                                        _fresh(now) if latest is None else latest,
                                        now=now, max_age_sec=max_age_sec)


def test_backup_all_green():
    r = _bs()
    assert r["ok"] is True and r["name"] == "backup_state"
    assert r["severity"] == "high" and "recoveries" not in r


def test_backup_service_failed_is_a_fail():
    """`bin/backup-state` 가 1 로 죽는 길이 바로 이것이다 — 퇴화한 밤."""
    r = _bs(service={"active_state": "failed", "result": "exit-code", "exit_status": 1})
    assert r["ok"] is False
    assert "마지막 실행" in r["detail"] and "실패" in r["detail"]
    assert r["severity"] == "high"


def test_backup_service_active_state_failed_even_when_result_reads_success():
    """둘은 **따로 뒤집힌다** — 시그널로 죽은 회차는 `ActiveState=failed` 인데 `Result` 가 success 로 남는다."""
    r = _bs(service={"active_state": "failed", "result": "success", "exit_status": 0})
    assert r["ok"] is False and "마지막 실행" in r["detail"]


def test_backup_timer_not_armed_is_a_fail():
    """`disable`·`mask`·`stop` — 어느 길로 꺼졌든 그 뒤로 백업은 **한 번도 안 돈다.**"""
    for st in ("inactive", "failed", "activating"):
        r = _bs(timer={"active_state": st, "result": "success", "exit_status": None})
        assert r["ok"] is False, st
        assert "타이머" in r["detail"], st


def test_backup_snapshot_too_old_is_a_fail():
    r = _bs(latest={"dir": "d", "at": NOW - 3 * DAY}, max_age_sec=2 * DAY)
    assert r["ok"] is False and "스냅샷" in r["detail"]


def test_backup_snapshot_at_the_threshold_is_still_ok():
    """양 상태 — 임계를 넘긴 것만 운다."""
    assert _bs(latest={"dir": "d", "at": NOW - 2 * DAY}, max_age_sec=2 * DAY)["ok"]
    assert not _bs(latest={"dir": "d", "at": NOW - 2 * DAY - 1}, max_age_sec=2 * DAY)["ok"]


def test_backup_zero_snapshots_is_a_fail():
    r = selfcheck.check_backup_state(OKSVC, OKTMR, None, now=NOW, max_age_sec=2 * DAY)
    assert r["ok"] is False and "한 장도 없다" in r["detail"]


def test_backup_unit_unreadable_is_not_ok():
    """**못 읽은 것은 정상이 아니다.** 초록으로 발행하면 직전 실패를 '✅ 복구'로까지 쏜다."""
    r = selfcheck.check_backup_state(None, None, _fresh(), now=NOW, max_age_sec=2 * DAY)
    assert r["ok"] is False
    assert r["detail"].count("못 읽었다") == 2, r["detail"]
    assert "recoveries" not in r


def test_backup_every_failing_part_is_reported_together():
    """하나가 다른 하나를 가리면 안 된다 — 사람은 실행만 고치고 타이머는 꺼진 채로 둔다."""
    r = selfcheck.check_backup_state(
        {"active_state": "failed", "result": "exit-code", "exit_status": 1},
        {"active_state": "inactive", "result": "success", "exit_status": None},
        {"dir": "d", "at": NOW - 9 * DAY}, now=NOW, max_age_sec=2 * DAY)
    assert r["ok"] is False
    assert "마지막 실행" in r["detail"] and "타이머" in r["detail"] and "스냅샷" in r["detail"]


def test_backup_unreadable_unit_does_not_hide_a_stale_snapshot():
    r = selfcheck.check_backup_state(None, OKTMR, {"dir": "d", "at": NOW - 9 * DAY},
                                     now=NOW, max_age_sec=2 * DAY)
    assert "못 읽었다" in r["detail"] and "스냅샷" in r["detail"]


def test_backup_detail_says_how_old_the_snapshot_is():
    r = _bs(latest={"dir": "d", "at": NOW - 50 * 3600}, max_age_sec=2 * DAY)
    assert "50시간" in r["detail"]


# ── check_tls_cert(이슈 #732, home 에서 옮김) ──────────────────────────────────────────────

def test_tls_cert_unknown_expired_soon_ok():
    """못 읽음·만료는 urgent, 30일 안은 high, 복구 동작은 없다."""
    now, day = 1_800_000_000, 86400
    r = selfcheck.check_tls_cert(None, now, 30 * day)
    assert (r["name"], r["ok"], r["severity"]) == ("tls_cert", False, "urgent")
    assert "docs/deploy.md" in r["detail"]
    r = selfcheck.check_tls_cert(now - 1, now, 30 * day)
    assert (r["ok"], r["severity"]) == (False, "urgent") and "만료됐다" in r["detail"]
    r = selfcheck.check_tls_cert(now + 10 * day, now, 30 * day)
    assert (r["ok"], r["severity"]) == (False, "high") and "10일" in r["detail"]
    r = selfcheck.check_tls_cert(now + 400 * day, now, 30 * day)
    assert r["ok"] is True and "recoveries" not in r


def test_g6_14_tls_expiry_reads_as_time_left():
    """「만료까지 N일」 이다(#760 G6-14) — 「만료 N일 전」 은 과거로 읽힌다."""
    now, day = 1_800_000_000, 86400
    ok = selfcheck.check_tls_cert(now + 820 * day, now, 30 * day)
    assert "만료까지 820일" in ok["detail"] and "일 전" not in ok["detail"]
    warn = selfcheck.check_tls_cert(now + 10 * day, now, 30 * day)
    assert "만료까지 10일" in warn["detail"] and "일 전" not in warn["detail"]


# ── unit_status: 백업 타이머·서비스의 신호(이슈 #534, home collectors 에서 옮김) ──────────────

class _Proc:
    def __init__(self, stdout="", returncode=0):
        self.stdout = stdout
        self.returncode = returncode


# 실측 출력 — **알파벳순도 요청순도 아니다.** 키로 갈라야 한다.
SERVICE_OUT = "Result=success\nExecMainStatus=0\nLoadState=loaded\nActiveState=inactive\n"
# 타이머에는 `ExecMainStatus` 가 **아예 없다** — 띄우는 프로세스가 없다.
TIMER_OUT = "Result=success\nLoadState=loaded\nActiveState=active\n"


def _fake_show(monkeypatch, stdout="", returncode=0, calls=None, raises=None):
    def _run(argv, capture_output=None, text=None, timeout=None):
        if calls is not None:
            calls.append(argv)
        if raises:
            raise raises
        return _Proc(stdout, returncode)
    monkeypatch.setattr(selfcheck.subprocess, "run", _run)


def test_unit_status_reads_the_token_properties(monkeypatch):
    _fake_show(monkeypatch, SERVICE_OUT)
    assert _REAL_UNIT_STATUS("backup-state.service") == {
        "active_state": "inactive", "result": "success", "exit_status": 0}


def test_unit_status_reads_a_timer_that_has_no_exec_main(monkeypatch):
    """없다고 None(못 읽음)으로 접으면 **떠 있는 타이머가 매번 '못 읽었다'로 빨개진다.**"""
    _fake_show(monkeypatch, TIMER_OUT)
    assert _REAL_UNIT_STATUS("backup-state.timer") == {
        "active_state": "active", "result": "success", "exit_status": None}


def test_unit_status_returns_none_for_an_unknown_unit(monkeypatch):
    """유닛이 없어도 `systemctl show` 는 rc=0 에 `Result=success` 를 낸다 — `LoadState=not-found` 로 가른다."""
    _fake_show(monkeypatch, "Result=success\nExecMainStatus=0\nLoadState=not-found\nActiveState=inactive\n")
    assert _REAL_UNIT_STATUS("no-such-unit.service") is None


def test_unit_status_distrusts_output_from_a_command_that_failed(monkeypatch):
    """rc 가 0 이 아니면 내용이 아무리 그럴싸해도 안 믿는다."""
    _fake_show(monkeypatch, SERVICE_OUT, returncode=1)
    assert _REAL_UNIT_STATUS("backup-state.service") is None


def test_unit_status_returns_none_not_a_half_dict_on_empty_output(monkeypatch):
    _fake_show(monkeypatch, "", returncode=1)
    assert _REAL_UNIT_STATUS("backup-state.service") is None


def test_unit_status_returns_none_when_the_subprocess_cannot_run(monkeypatch):
    for err in (OSError("systemctl 없음"), subprocess.TimeoutExpired(cmd="systemctl", timeout=10)):
        _fake_show(monkeypatch, raises=err)
        assert _REAL_UNIT_STATUS("backup-state.service") is None


def test_unit_status_never_asks_for_a_timestamp_property(monkeypatch):
    """`ExecMainExitTimestamp` 는 로케일로 찍힌 문자열이다 — 신선도는 스냅샷 실물로 잰다."""
    calls = []
    _fake_show(monkeypatch, SERVICE_OUT, calls=calls)
    _REAL_UNIT_STATUS("backup-state.service")
    assert calls and not any("Timestamp" in a for a in calls[0]), calls


def test_unit_status_asks_the_user_manager_for_that_unit(monkeypatch):
    calls = []
    _fake_show(monkeypatch, SERVICE_OUT, calls=calls)
    _REAL_UNIT_STATUS("backup-state.service")
    assert calls[0][:3] == ["systemctl", "--user", "show"]
    assert "backup-state.service" in calls[0]


def test_conftest_keeps_unit_status_off_the_real_user_manager():
    """루트 conftest 가 이 함수를 스텁으로 덮는다 — `tick.main` 을 지나가는 테스트가 진짜 systemctl 을 안 돈다."""
    assert selfcheck.unit_status is not _REAL_UNIT_STATUS
    assert selfcheck.unit_status("backup-state.service") is None


# ── gather 배선 — 세 입력이 각각 제 자리에서 오는가, 그리고 꺼짐 규칙 ─────────────────────────

def _cert(tmp_path, monkeypatch, not_after):
    p = tmp_path / "console.crt"
    p.write_text("인증서 자리", encoding="utf-8")
    monkeypatch.setattr(config, "TLS_CERT", str(p))
    asked = []
    monkeypatch.setattr(tlsserve, "cert_not_after", lambda path: asked.append(path) or not_after)
    return str(p), asked


def test_gather_wires_the_backup_check_to_its_three_inputs(monkeypatch):
    asked = []

    def _unit(name):
        asked.append(name)
        # 서비스는 죽었고 타이머는 떠 있다 — 셋 중 A 만 뒤집어 둔다.
        if name == selfcheck.BACKUP_SERVICE_UNIT:
            return {"active_state": "failed", "result": "exit-code", "exit_status": 1}
        return {"active_state": "active", "result": "success", "exit_status": None}

    monkeypatch.setattr(selfcheck, "unit_status", _unit)
    now = time.time()
    monkeypatch.setattr(state_backup, "latest", lambda *a, **k: {"dir": "d", "at": now - 99 * 86400})
    res = [c for c in selfcheck.gather(now) if c["name"] == "backup_state"]
    assert len(res) == 1
    assert asked == [selfcheck.BACKUP_SERVICE_UNIT, selfcheck.BACKUP_TIMER_UNIT]
    assert res[0]["ok"] is False
    assert "마지막 실행" in res[0]["detail"] and "스냅샷" in res[0]["detail"]


def test_gather_backup_check_is_green_when_everything_is_healthy(monkeypatch):
    monkeypatch.setattr(selfcheck, "unit_status", lambda name: {
        "active_state": "active" if name == selfcheck.BACKUP_TIMER_UNIT else "inactive",
        "result": "success", "exit_status": 0})
    now = time.time()
    monkeypatch.setattr(state_backup, "latest", lambda *a, **k: {"dir": "d", "at": now - 3600})
    res = [c for c in selfcheck.gather(now) if c["name"] == "backup_state"]
    assert res and res[0]["ok"] is True, res


def test_gather_uses_the_module_threshold_for_snapshot_age(monkeypatch):
    """임계는 `selfcheck.BACKUP_MAX_AGE_SEC` 하나다 — 값이 코드에 박히면 조정이 두 자리가 된다."""
    monkeypatch.setattr(selfcheck, "unit_status", lambda name: {
        "active_state": "active" if name == selfcheck.BACKUP_TIMER_UNIT else "inactive",
        "result": "success", "exit_status": 0})
    monkeypatch.setattr(selfcheck, "BACKUP_MAX_AGE_SEC", 10)
    now = time.time()
    monkeypatch.setattr(state_backup, "latest", lambda *a, **k: {"dir": "d", "at": now - 600})
    res = [c for c in selfcheck.gather(now) if c["name"] == "backup_state"]
    assert res and res[0]["ok"] is False, res


def test_gather_wires_the_tls_cert_check_to_the_config_cert(monkeypatch, tmp_path):
    now = time.time()
    path, asked = _cert(tmp_path, monkeypatch, now + 5 * 86400)
    res = [c for c in selfcheck.gather(now) if c["name"] == "tls_cert"]
    assert len(res) == 1
    assert asked == [path]
    assert (res[0]["ok"], res[0]["severity"]) == (False, "high")   # 30일 문턱 안


def test_gather_order_is_backup_then_tls(monkeypatch, tmp_path):
    """화면의 점검 줄 순서가 옮기기 전과 같다(home 넷 뒤에 백업, 그 뒤 TLS)."""
    now = time.time()
    _cert(tmp_path, monkeypatch, now + 400 * 86400)
    monkeypatch.setattr(state_backup, "latest", lambda *a, **k: None)
    assert [c["name"] for c in selfcheck.gather(now)] == ["backup_state", "tls_cert"]


def test_backup_off_without_dir(monkeypatch, tmp_path):
    """site.toml 에 `[backup] dir` 가 없으면 백업도 그 점검도 없다 — `bin/backup-state` 는 0 으로 끝나고
    아무 디렉터리도 안 만든다. 자리가 있으면 그 값을 받는다(자식 프로세스 — 상수는 import 때 정해진다)."""
    monkeypatch.setattr(state_backup, "BACKUP_DIR", "")
    monkeypatch.setattr(selfcheck, "unit_status", lambda name: (_ for _ in ()).throw(AssertionError(name)))
    assert [c["name"] for c in selfcheck.gather(time.time())
            if c["name"] == "backup_state"] == []

    home = tmp_path / "home"
    home.mkdir()
    work = tmp_path / "cwd"
    work.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "PYTEST_"))}
    env.update(HOME=str(home), WATCHDOG_SITE=str(tmp_path / "site.toml"),
               WATCHDOG_TRACKER_DB=str(tmp_path / "t.db"))
    (tmp_path / "site.toml").write_text("", encoding="utf-8")
    p = subprocess.run([sys.executable, os.path.join(WD, "bin", "backup-state")], env=env,
                       capture_output=True, text=True, timeout=120, cwd=str(work))
    assert p.returncode == 0, p.stderr
    assert "백업 꺼짐" in p.stdout + p.stderr
    assert os.listdir(work) == []
    assert not os.path.exists(tmp_path / "t.db")

    code = "import sys; sys.path.insert(0, sys.argv[1]); import state_backup; print(repr(state_backup.BACKUP_DIR))"
    p = subprocess.run([sys.executable, "-c", code, WD], env=env, capture_output=True, text=True,
                       timeout=120, cwd=str(work))
    assert p.returncode == 0, p.stderr
    assert p.stdout.strip().splitlines()[-1] == "''"
    (tmp_path / "site.toml").write_text('[backup]\ndir = "~/bk"\n', encoding="utf-8")
    p = subprocess.run([sys.executable, "-c", code, WD], env=env, capture_output=True, text=True,
                       timeout=120, cwd=str(work))
    assert p.returncode == 0, p.stderr
    assert p.stdout.strip().splitlines()[-1] == repr(str(home / "bk"))


def test_backup_functions_do_nothing_without_dir(monkeypatch, tmp_path):
    """빈 자리에서 `latest` 는 None, `prune` 은 0 이고, `backup` 은 현재 디렉터리에 담지 않고 거절한다."""
    monkeypatch.setattr(state_backup, "BACKUP_DIR", "")
    work = tmp_path / "cwd"
    work.mkdir()
    monkeypatch.chdir(work)
    assert state_backup.latest() is None
    assert state_backup.prune(0) == 0
    try:
        state_backup.backup()
    except RuntimeError as e:
        assert "site.toml" in str(e)
    else:
        raise AssertionError("빈 자리에서 backup() 이 돌았다")
    assert os.listdir(work) == []


def test_tls_check_off_without_cert(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "TLS_CERT", str(tmp_path / "없는.crt"))
    monkeypatch.setattr(tlsserve, "cert_not_after", lambda path: (_ for _ in ()).throw(AssertionError(path)))
    monkeypatch.setattr(state_backup, "latest", lambda *a, **k: None)
    assert [c["name"] for c in selfcheck.gather(time.time())] == ["backup_state"]


# ── run — 전이 때만 알리고 결과를 따로 둔 파일에 남긴다 ─────────────────────────────────────

def _res(name, ok, severity="high", detail="d"):
    return {"name": name, "ok": ok, "severity": severity, "detail": detail}


def test_selfcheck_publishes_on_transition(monkeypatch):
    sent = capture_notes(monkeypatch)
    notices_to_phone()          # 복구(`watch_ok`)는 통지라 기본은 폰 보류다 — 여기는 알림 내용을 잰다
    cur = [_res("backup_state", True, detail="백업 정상")]
    monkeypatch.setattr(selfcheck, "gather", lambda now: list(cur))
    selfcheck.run(100)
    assert sent == []                                   # 첫 관측 ok — 기준선이라 조용하다
    cur[:] = [_res("backup_state", False, detail="백업 스냅샷이 한 장도 없다")]
    selfcheck.run(200)
    selfcheck.run(300)                                  # 같은 실패 반복 — 무발행
    assert len(sent) == 1
    n = sent[0]
    assert (n["kind"], n["title"], n["prio"], n["tags"]) == ("watch_fail", "이상 · backup_state", 4, ["warning"])
    assert n["body"] == "백업 스냅샷이 한 장도 없다\n→ 점검"      # 꼴 손질(판 3) — 갈 곳 줄
    assert n["url"] == f"{config.OPS_SVC_BASE}/infra/check" and n["actions"] == []
    cur[:] = [_res("backup_state", True, detail="백업 정상")]
    selfcheck.run(400)
    assert len(sent) == 2
    assert (sent[1]["kind"], sent[1]["title"], sent[1]["prio"], sent[1]["tags"], sent[1]["actions"]) == (
        "watch_ok", "기록 · 복구: backup_state", 3, ["white_check_mark"], [])


def test_selfcheck_first_fail_is_published_and_urgent_maps_to_prio_5(monkeypatch):
    sent = capture_notes(monkeypatch)
    monkeypatch.setattr(selfcheck, "gather", lambda now: [_res("tls_cert", False, severity="urgent")])
    selfcheck.run(1)
    assert [(n["title"], n["prio"], n["tags"]) for n in sent] == [("이상 · tls_cert", 5, ["rotating_light"])]


def test_selfcheck_keeps_its_own_state_and_snapshot_files(monkeypatch, tmp_path):
    """상태와 결과는 `config` 의 두 자리에 둔다(home `state.json` 과 섞지 않는다). `latest` 가 결과를 읽는다."""
    capture_notes(monkeypatch)
    assert selfcheck.latest() is None
    monkeypatch.setattr(selfcheck, "gather", lambda now: [_res("backup_state", True)])
    selfcheck.run(1234)
    with open(config.SELFCHECK_STATE_PATH, encoding="utf-8") as f:
        assert json.load(f)["backup_state"]["status"] == "ok"
    assert selfcheck.latest() == {"ts": 1234, "checks": [_res("backup_state", True)]}
    assert os.path.dirname(config.SELFCHECK_STATE_PATH).startswith(str(tmp_path))


def test_selfcheck_paths_have_env_names():
    """두 자리는 env(`WATCHDOG_SELFCHECK_STATE`, `WATCHDOG_SELFCHECK_SNAPSHOT`) → `~/.watchdog/` 아래다."""
    src = open(os.path.join(WD, "config.py"), encoding="utf-8").read()
    assert 'os.environ.get("WATCHDOG_SELFCHECK_STATE"' in src
    assert 'os.environ.get("WATCHDOG_SELFCHECK_SNAPSHOT"' in src
    assert config.SELFCHECK_STATE_PATH != config.SELFCHECK_SNAPSHOT_PATH


# ── checks — 화면이 이어 붙일 줄. 낡은 결과는 정상으로 보이지 않는다(리뷰, 이슈 #1051) ──────────
#
# `run` 이 회차마다 실패하면(import 실패, `state_backup.latest()`·`state.save` 예외 — tick 이 삼킨다)
# `selfcheck.json` 은 마지막 성공에 멈춘다. 그 「백업 정상」 이 새 home 스냅숏 시각 아래 신선하게 보이면
# 안 된다 — 옮기기 전에는 같은 실패가 스냅숏 전체를 낡게 만들어 정직하게 「모름」 이었다.

def _write_core(ts, checks):
    os.makedirs(os.path.dirname(config.SELFCHECK_SNAPSHOT_PATH), exist_ok=True)
    data = {"checks": checks} if ts is None else {"ts": ts, "checks": checks}
    with open(config.SELFCHECK_SNAPSHOT_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)


_CORE_OK = [_res("backup_state", True, detail="백업 정상 — 최신 스냅샷 3시간 전"),
            _res("tls_cert", True, severity="high", detail="TLS 인증서 정상(만료까지 400일)")]


def test_checks_fresh_result_is_returned_as_is():
    """신선하면(기준 시각과의 차가 문턱 이하) 결과 줄 그대로다 — 문턱 경계도 신선이다."""
    _write_core(1000, _CORE_OK)
    assert selfcheck.checks(1000) == _CORE_OK
    assert selfcheck.checks(1000 + config.SNAPSHOT_STALE_SEC) == _CORE_OK
    assert selfcheck.checks(900) == _CORE_OK          # home 쪽이 더 오래된 것은 낡음이 아니다


def test_checks_stale_result_turns_every_line_into_a_failure():
    """문턱을 넘게 낡으면 줄마다 ok=False 에 「낡았다」 사유 — 이름·심각도는 그대로라 줄 수와 순서가 같다."""
    _write_core(1000, _CORE_OK)
    got = selfcheck.checks(1000 + config.SNAPSHOT_STALE_SEC + 1)
    assert [c["name"] for c in got] == ["backup_state", "tls_cert"]
    assert [c["ok"] for c in got] == [False, False]
    assert [c["severity"] for c in got] == ["high", "high"]
    assert all("자체 점검 결과가 낡았다" in c["detail"] for c in got), got
    assert all("recoveries" not in c for c in got)


def test_checks_without_ts_is_stale():
    _write_core(None, _CORE_OK)
    got = selfcheck.checks(1000)
    assert [c["ok"] for c in got] == [False, False]
    assert all("자체 점검 결과가 낡았다" in c["detail"] for c in got), got


def test_checks_without_result_is_empty_and_defaults_to_now(monkeypatch):
    """결과 파일이 없으면 줄도 없다. 기준 시각을 안 주면 지금이다(home 이 없는 설치)."""
    assert selfcheck.checks(1000) == []
    now = int(time.time())
    _write_core(now - config.SNAPSHOT_STALE_SEC - 60, _CORE_OK)
    assert [c["ok"] for c in selfcheck.checks()] == [False, False]
    _write_core(now, _CORE_OK)
    assert selfcheck.checks() == _CORE_OK


def test_a_failed_backup_says_whether_the_snapshot_was_taken(monkeypatch):
    """실패는 다 같은 빨강이라 스냅샷을 못 뜬 밤과 떠 놓고 진 밤이 안 갈렸다(이슈 #20872). 성한 회차는 묻지 않는다."""
    import timers
    monkeypatch.setattr(timers, "start_at", lambda unit: 100.0)
    monkeypatch.setattr(state_backup, "run_word", lambda at: f"스냅샷은 떴다@{at:.0f}")
    bad = {"active_state": "failed", "result": "timeout", "exit_status": 15}
    word = selfcheck._backup_run_word(bad)
    assert word == "스냅샷은 떴다@100"
    r = selfcheck.check_backup_state(bad, {"active_state": "active"}, {"at": 0}, now=60, max_age_sec=3600, run_word=word)
    assert not r["ok"] and "종료코드 15) — 스냅샷은 떴다@100" in r["detail"]
    assert selfcheck._backup_run_word({"active_state": "inactive", "result": "success", "exit_status": 0}) == ""
    assert selfcheck._backup_run_word(None) == ""
