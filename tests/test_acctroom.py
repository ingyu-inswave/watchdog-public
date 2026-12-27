"""계정 여유 스냅숏(이슈 #20259 설계 4.1) — 쓰기 꼴, 읽기 판정(활성 계정·초기화·낡음·꼴 깨짐)."""
import datetime
import json
import os
import time

import pytest

import acctroom
import config


def _acct(name, pct, *, active=False, resets_at=None):
    return {"name": name, "weekly_pct": pct, "resets_at": resets_at, "active": active}


def _iso(hours):
    return (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=hours)).isoformat()


def test_room_path_is_isolated(tmp_path):
    assert config.ACCT_ROOM_PATH.startswith(str(tmp_path))


def test_sample_and_pace_logs_are_isolated(tmp_path):
    assert config.ACCT_ROOM_LOG_PATH.startswith(str(tmp_path))
    assert config.PACE_LOG_PATH.startswith(str(tmp_path))


def test_missing_file_reads_none():
    assert acctroom.read() is None


def test_active_account_is_judged_even_when_others_have_room():
    acctroom.publish([_acct("a1", 95, active=True), _acct("a2", 10)])
    pct, name, age = acctroom.read()
    assert (pct, name) == (95, "a1") and 0 <= age < 5


def test_without_active_mark_the_roomiest_account_is_judged():
    acctroom.publish([_acct("a1", 95), _acct("a2", 40)])
    assert acctroom.read()[:2] == (40, "a2")


def test_passed_reset_counts_as_zero_and_future_reset_keeps_value():
    acctroom.publish([_acct("a1", 99, active=True, resets_at=_iso(-1))])
    assert acctroom.read()[:2] == (0, "a1")
    acctroom.publish([_acct("a1", 99, active=True, resets_at=_iso(5))])
    assert acctroom.read()[:2] == (99, "a1")


def test_unknown_pct_account_is_left_out():
    acctroom.publish([_acct("a1", None, active=True)])
    assert acctroom.read() is None
    acctroom.publish([_acct("a1", None), _acct("a2", 70)])
    assert acctroom.read()[:2] == (70, "a2")


def test_stale_or_future_snapshot_reads_none():
    t = time.time()
    acctroom.publish([_acct("a1", 99, active=True)], now=t - acctroom.STALE_S - 1)
    assert acctroom.read(now=t) is None
    assert acctroom.read(now=t - 60) is not None
    acctroom.publish([_acct("a1", 99, active=True)], now=t + 120)
    assert acctroom.read(now=t) is None


def test_broken_file_reads_none():
    os.makedirs(os.path.dirname(config.ACCT_ROOM_PATH), exist_ok=True)
    for raw in ("{", "[]", '{"ts": "x", "accounts": []}', '{"ts": 1, "accounts": {}}'):
        with open(config.ACCT_ROOM_PATH, "w", encoding="utf-8") as f:
            f.write(raw)
        assert acctroom.read() is None, raw


def test_publish_filters_rows_and_leaves_no_temp_file():
    n = acctroom.publish([_acct("a1", 130, active=True), {"name": "", "weekly_pct": 5}, "junk", _acct("a2", "x")])
    with open(config.ACCT_ROOM_PATH, encoding="utf-8") as f:
        data = json.load(f)
    assert n == 2 and isinstance(data["ts"], int)
    assert data["accounts"] == [{"name": "a1", "weekly_pct": 100, "resets_at": None, "active": True},
                                {"name": "a2", "weekly_pct": None, "resets_at": None, "active": False}]
    assert [p for p in os.listdir(os.path.dirname(config.ACCT_ROOM_PATH)) if p.endswith(".tmp")] == []


def test_publish_failure_leaves_no_temp_file(monkeypatch):
    """쓰다 실패하면 임시 파일을 지우고 예외를 올린다 — 있던 스냅숏은 그대로다."""
    acctroom.publish([_acct("a1", 40, active=True)])

    def _boom(*a, **k):
        raise OSError("디스크가 찼다")
    monkeypatch.setattr(acctroom.json, "dump", _boom)
    with pytest.raises(OSError):
        acctroom.publish([_acct("a1", 99, active=True)])
    d = os.path.dirname(config.ACCT_ROOM_PATH)
    assert [n for n in os.listdir(d) if n.endswith(".tmp")] == []
    assert acctroom.read()[:2] == (40, "a1")


def _raw():
    with open(config.ACCT_ROOM_PATH, encoding="utf-8") as f:
        return json.load(f)


def test_publish_without_new_kwargs_writes_old_shape():
    acctroom.publish([_acct("a1", 50, active=True)])
    assert set(_raw()) == {"ts", "accounts"}


def test_publish_new_fields_round_trip():
    acctroom.publish([_acct("a1", 50, active=True) | {"session_pct": 30, "session_resets_at": _iso(2), "at": 123}],
                     switch_pct=95, next_name="a2", switched_at=1000)
    data = _raw()
    assert (data["switch_pct"], data["next"], data["switched_at"]) == (95, "a2", 1000)
    row = data["accounts"][0]
    assert row["session_pct"] == 30 and row["at"] == 123 and isinstance(row["session_resets_at"], str)


def test_bad_new_fields_are_dropped():
    acctroom.publish([_acct("a1", 50, active=True) | {"session_pct": "x", "session_resets_at": 5, "at": True}],
                     switch_pct=True, next_name=7, switched_at="x")
    data = _raw()
    row = data["accounts"][0]
    assert row.get("session_pct") is None and row.get("session_resets_at") is None and row.get("at") is None
    assert (data["switch_pct"], data["next"], data["switched_at"]) == (0, "", 0)


def _two(switch_pct, next_name):
    acctroom.publish([_acct("a1", 99, active=True), _acct("a2", 10)], switch_pct=switch_pct, next_name=next_name)


def test_read_judges_next_when_autoswitch_on():
    _two(95, "a2")
    assert acctroom.read()[:2] == (10, "a2")


def test_read_ignores_next_when_autoswitch_off():
    _two(0, "a2")
    assert acctroom.read()[:2] == (99, "a1")


def test_read_ignores_unknown_next():
    _two(95, "zz")
    assert acctroom.read()[:2] == (99, "a1")


def test_read_takes_the_roomier_of_active_and_next():
    """바꿀 계정이 활성 계정보다 더 썼으면 활성 계정으로 판정한다 — 전환은 활성 계정이 기준에 닿아야 일어난다(최종 리뷰 I1)."""
    acctroom.publish([_acct("a1", 10, active=True), _acct("a2", 88)], switch_pct=95, next_name="a2")
    assert acctroom.read()[:2] == (10, "a1")
    acctroom.publish([_acct("a1", 50, active=True), _acct("a2", 50)], switch_pct=95, next_name="a2")
    assert acctroom.read()[:2] == (50, "a1")                  # 같으면 쓰는 계정 이름을 댄다


def test_read_next_applies_reset_and_falls_back_on_unknown_pct():
    acctroom.publish([_acct("a1", 99, active=True), _acct("a2", 80, resets_at=_iso(-1))], switch_pct=95, next_name="a2")
    assert acctroom.read()[:2] == (0, "a2")
    acctroom.publish([_acct("a1", 99, active=True), _acct("a2", None)], switch_pct=95, next_name="a2")
    assert acctroom.read()[:2] == (99, "a1")


def test_active_reports_both_windows_and_reset():
    acctroom.publish([_acct("a1", 97, active=True, resets_at=_iso(-1)) | {"session_pct": 40, "session_resets_at": _iso(3)},
                      _acct("a2", 10)], switch_pct=95, next_name="a2", switched_at=1000)
    got = acctroom.active()
    assert abs(got.pop("ts") - time.time()) < 60
    assert got == {"name": "a1", "weekly": 0, "session": 40, "switch_pct": 95, "switched_at": 1000}


def test_active_none_when_stale_or_no_active_row():
    assert acctroom.active() is None
    t = time.time()
    acctroom.publish([_acct("a1", 50, active=True)], now=t - acctroom.STALE_S - 1)
    assert acctroom.active(now=t) is None
    acctroom.publish([_acct("a1", 50), _acct("a2", 10)])
    assert acctroom.active() is None
    with open(config.ACCT_ROOM_PATH, "w", encoding="utf-8") as f:
        f.write("{")
    assert acctroom.active() is None


# ---- 계정 전환 기록(이슈 #20436 판 3) ----

def _kst(epoch):
    return datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc).replace(tzinfo=None) + datetime.timedelta(hours=9)


def _sw_lines():
    with open(config.ACCT_SWITCH_PATH, encoding="utf-8") as f:
        return [json.loads(x) for x in f.read().splitlines()]


def test_switch_path_is_isolated(tmp_path):
    assert config.ACCT_SWITCH_PATH.startswith(str(tmp_path))
    assert config.ACCT_SWITCH_PATH != config.ACCT_ROOM_PATH


def test_switches_empty_without_file():
    assert acctroom.switches() == []


def test_first_publish_writes_one_line():
    acctroom.publish([_acct("edge01", 10, active=True)], now=1_800_000_000)
    assert _sw_lines() == [{"at": _kst(1_800_000_000).isoformat(timespec="seconds"), "name": "edge01"}]
    assert acctroom.switches() == [(_kst(1_800_000_000), "edge01")]


def test_same_account_does_not_append():
    acctroom.publish([_acct("edge01", 10, active=True)], now=1_800_000_000)
    acctroom.publish([_acct("edge01", 20, active=True)], now=1_800_000_300)
    assert len(_sw_lines()) == 1


def test_other_account_appends_one_line():
    acctroom.publish([_acct("edge01", 10, active=True), _acct("edge02", 5)], now=1_800_000_000)
    acctroom.publish([_acct("edge01", 10), _acct("edge02", 5, active=True)], now=1_800_000_300)
    assert [n for _, n in acctroom.switches()] == ["edge01", "edge02"]
    assert acctroom.switches()[1][0] == _kst(1_800_000_300)


def test_no_active_row_writes_nothing():
    acctroom.publish([_acct("edge01", 10), _acct("edge02", 5)], now=1_800_000_000)
    assert not os.path.exists(config.ACCT_SWITCH_PATH)
    assert acctroom.switches() == []


def test_switched_at_after_last_line_is_the_time():
    acctroom.publish([_acct("edge01", 10, active=True)], now=1_800_000_000)
    acctroom.publish([_acct("edge02", 10, active=True)], now=1_800_000_900,
                     switch_pct=95, next_name="edge01", switched_at=1_800_000_500)
    assert acctroom.switches()[-1] == (_kst(1_800_000_500), "edge02")


def test_switched_at_not_after_last_line_falls_back_to_now():
    acctroom.publish([_acct("edge01", 10, active=True)], now=1_800_000_000)
    acctroom.publish([_acct("edge02", 10, active=True)], now=1_800_000_900,
                     switch_pct=95, next_name="edge01", switched_at=1_799_999_000)
    assert acctroom.switches()[-1] == (_kst(1_800_000_900), "edge02")


def test_broken_lines_are_skipped_and_do_not_block_append():
    with open(config.ACCT_SWITCH_PATH, "w", encoding="utf-8") as f:
        f.write('not json\n{"at": "x", "name": "a"}\n[1]\n{"at": "2026-12-01T10:00:00", "name": "edge01"}\n'
                '{"at": "2026-12-01T09:00:00", "name": 5}\n')
    assert acctroom.switches() == [(datetime.datetime(2026, 12, 1, 10, 0, 0), "edge01")]
    acctroom.publish([_acct("edge01", 10, active=True)], now=1_800_000_000)      # 마지막 유효 줄과 같아 안 적는다
    assert len(acctroom.switches()) == 1
    acctroom.publish([_acct("edge02", 10, active=True)], now=1_800_000_100)
    assert [n for _, n in acctroom.switches()] == ["edge01", "edge02"]


def test_switches_sorted_oldest_first():
    with open(config.ACCT_SWITCH_PATH, "w", encoding="utf-8") as f:
        f.write('{"at": "2026-12-02T10:00:00", "name": "b"}\n{"at": "2026-12-01T10:00:00", "name": "a"}\n')
    assert [n for _, n in acctroom.switches()] == ["a", "b"]


def test_write_failure_does_not_fail_publish(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ACCT_SWITCH_PATH", str(tmp_path / "no" / "dir" / "x"))
    (tmp_path / "no").write_text("file blocks dir")          # 디렉터리를 못 만든다
    assert acctroom.publish([_acct("edge01", 10, active=True)], now=1_800_000_000) == 1
    assert acctroom.read(now=1_800_000_000)[1] == "edge01"


def test_append_after_unterminated_last_line_starts_a_new_line():
    with open(config.ACCT_SWITCH_PATH, "w", encoding="utf-8") as f:
        f.write('{"at": "2026-12-01T10:00:00", "name": "edge01"}\n{"at": "2026-12-01T1')
    acctroom.publish([_acct("edge02", 10, active=True)], now=1_800_000_000)
    assert [n for _, n in acctroom.switches()] == ["edge01", "edge02"]


# ---- bin/acct-switch-seed ----

import subprocess
import sys

_SEED = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "acct-switch-seed")
_LOG = (
    "2026-10-01 15:31:14 edgeA ok 전환됨: 이 머신 → edgeA(x@example.test) · 이전 로그인은 edgeB 에 파킹\n"
    "2026-10-01 17:54:14 edgeB ok 자동 전환됨: 이 머신 → edgeB(x@example.test)\n"
    "2026-10-01 18:00:00 edgeC fail 전환됨: 이 머신\n"
    "2026-10-01 18:10:00 edgeC ok 전환됨: 다른 머신\n"
    "엉뚱한 줄\n"
    "2026-10-02 09:00:00 edgeA ok 전환됨: 이 머신\n")


def _seed(tmp_path, *args, log=_LOG):
    lg = tmp_path / "sw.log"
    lg.write_text(log, encoding="utf-8")
    env = dict(os.environ, WATCHDOG_ACCT_SWITCH=config.ACCT_SWITCH_PATH, WATCHDOG_HOME=str(tmp_path))
    return subprocess.run([sys.executable, _SEED, str(lg), *args], env=env, capture_output=True, text=True, timeout=60)


def test_seed_fills_empty_record_with_matching_lines_only(tmp_path):
    r = _seed(tmp_path)
    assert r.returncode == 0, r.stderr
    assert [(a.isoformat(), n) for a, n in acctroom.switches()] == [
        ("2026-10-01T15:31:14", "edgeA"), ("2026-10-01T17:54:14", "edgeB"), ("2026-10-02T09:00:00", "edgeA")]


def test_seed_fills_only_lines_before_first_record_and_keeps_the_rest_verbatim(tmp_path):
    keep = '{"at": "2026-10-01T17:00:00", "name": "edgeB"}\n{"at": "2026-10-03T00:00:00", "name": "edgeA"}'   # 끝 줄바꿈 없음
    with open(config.ACCT_SWITCH_PATH, "w", encoding="utf-8") as f:
        f.write(keep)
    assert _seed(tmp_path).returncode == 0
    text = open(config.ACCT_SWITCH_PATH, encoding="utf-8").read()
    assert text.endswith(keep + "\n")
    assert [a.isoformat() for a, _ in acctroom.switches()] == [
        "2026-10-01T15:31:14", "2026-10-01T17:00:00", "2026-10-03T00:00:00"]


def test_seed_twice_is_the_same(tmp_path):
    _seed(tmp_path)
    once = open(config.ACCT_SWITCH_PATH, encoding="utf-8").read()
    r = _seed(tmp_path)
    assert r.returncode == 0 and open(config.ACCT_SWITCH_PATH, encoding="utf-8").read() == once
    assert not [p for p in os.listdir(os.path.dirname(config.ACCT_SWITCH_PATH)) if p.endswith(".tmp")]


def test_seed_dry_run_writes_nothing(tmp_path):
    r = _seed(tmp_path, "--dry-run")
    assert r.returncode == 0 and "3" in r.stdout
    assert not os.path.exists(config.ACCT_SWITCH_PATH)


def test_seed_missing_log_fails_without_writing(tmp_path):
    env = dict(os.environ, WATCHDOG_ACCT_SWITCH=config.ACCT_SWITCH_PATH, WATCHDOG_HOME=str(tmp_path))
    r = subprocess.run([sys.executable, _SEED, str(tmp_path / "none.log")], env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 1 and not os.path.exists(config.ACCT_SWITCH_PATH)


def test_끝이_글자_중간에서_끊긴_기록에도_다음_줄을_붙인다():
    """끝 확인을 글자로 하면 끊긴 다중 바이트에서 디코드 오류가 나고, 삼켜져 기록이 영영 안 쌓였다(#20436 리뷰)."""
    with open(config.ACCT_SWITCH_PATH, "wb") as f:
        f.write('{"at": "2026-12-01T10:00:00", "name": "edge01"}\n{"at": "2026-12-01T11:00:00", "name": "계'.encode()[:-1])
    acctroom.publish([_acct("edge02", 10, active=True)], now=1_800_000_000)
    assert [n for _, n in acctroom.switches()] == ["edge01", "edge02"]


# ── 판정 계정 한 벌(이슈 #20485 3-2) ───────────────────────────────────────────

def test_judged_matches_read_and_carries_reset_active_side():
    reset = _iso(30)
    acctroom.publish([_acct("a1", 95, active=True, resets_at=reset), _acct("a2", 10, resets_at=_iso(5))])
    j = acctroom.judged()
    assert (j["pct"], j["name"]) == acctroom.read()[:2] == (95, "a1") and j["resets_at"] == reset and j["age"] >= 0


def test_judged_carries_reset_next_side():
    reset = _iso(7)
    acctroom.publish([_acct("a1", 99, active=True, resets_at=_iso(30)), _acct("a2", 10, resets_at=reset)],
                     switch_pct=95, next_name="a2")
    j = acctroom.judged()
    assert (j["pct"], j["name"]) == acctroom.read()[:2] == (10, "a2") and j["resets_at"] == reset


def test_judged_none_when_unreadable():
    assert acctroom.judged() is None


T0 = 1_800_000_000


def _samples():
    try:
        with open(config.ACCT_ROOM_LOG_PATH, encoding="utf-8") as f:
            return [json.loads(x) for x in f if x.strip()]
    except FileNotFoundError:
        return []


def test_publish_appends_one_sample_per_account():
    acctroom.publish([_acct("a1", 40, active=True) | {"at": T0 - 30, "session_pct": 10},
                      _acct("a2", 100) | {"at": T0 - 30, "no_auto": True}], now=T0)
    got = _samples()
    assert [(s["name"], s["at"], s["weekly_pct"]) for s in got] == [("a1", T0 - 30, 40), ("a2", T0 - 30, 100)]
    assert set(got[0]) == {"at", "name", "weekly_pct", "resets_at", "session_pct", "session_resets_at", "active", "error", "no_auto"}
    assert (got[0]["active"], got[0]["session_pct"], got[1]["active"], got[1]["no_auto"]) == (True, 10, False, True)


def test_row_without_at_uses_publish_time():
    acctroom.publish([_acct("a1", 40, active=True)], now=T0)
    assert _samples()[0]["at"] == T0


def test_same_fetch_is_not_appended_twice_even_if_at_jitters():
    acctroom.publish([_acct("a1", 40, active=True) | {"at": T0}], now=T0)
    acctroom.publish([_acct("a1", 40, active=True) | {"at": T0 + 1}], now=T0 + 300)    # cache.load 의 int(age) 로 1초 흔들린다
    acctroom.publish([_acct("a1", 41, active=True) | {"at": T0 + 900}], now=T0 + 900)
    assert [s["at"] for s in _samples()] == [T0, T0 + 900]


def test_rows_without_any_pct_and_too_old_rows_are_not_sampled():
    acctroom.publish([_acct("a1", None, active=True) | {"at": T0}, _acct("a2", 5) | {"at": 123}], now=T0)
    assert _samples() == []


def test_samples_older_than_keep_days_are_trimmed_before_append():
    old = T0 - acctroom.KEEP_DAYS * 86400 - 60
    with open(config.ACCT_ROOM_LOG_PATH, "w", encoding="utf-8") as f:
        f.write(json.dumps({"at": old, "name": "a1", "weekly_pct": 1}) + "\nnot json\n"
                + json.dumps({"at": T0 - 3600, "name": "a1", "weekly_pct": 39}) + "\n")
    acctroom.publish([_acct("a1", 40, active=True) | {"at": T0}], now=T0)
    assert [s["at"] for s in _samples()] == [T0 - 3600, T0]


def test_sample_write_failure_does_not_fail_publish(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ACCT_ROOM_LOG_PATH", str(tmp_path / "no" / "dir" / "x"))
    (tmp_path / "no").write_text("file blocks dir")
    assert acctroom.publish([_acct("a1", 40, active=True)], now=T0) == 1
    assert acctroom.read(now=T0)[1] == "a1"


def test_stale_cache_point_after_a_hot_refetch_is_not_reappended():
    """판 1 리뷰 Minor ① — 뜨거운 활성 계정을 tick 마다 새로 받다(`at`=그 tick) 한 번 못 받으면 캐시의 옛 점(`at` 이 더 이르다)이 온다.
    옛 꼴은 마지막 `at` 과의 거리만 봐 tick 마다 옛 점이 다시 붙었다. 마지막 표본보다 `SAME_S` 넘게 늦을 때만 적는다."""
    acctroom.publish([_acct("a1", 90, active=True) | {"at": T0}], now=T0)               # 15분 받기
    acctroom.publish([_acct("a1", 92, active=True) | {"at": T0 + 300}], now=T0 + 300)   # 뜨거워 새로 받음
    acctroom.publish([_acct("a1", 90, active=True) | {"at": T0 + 1}], now=T0 + 600)     # 새로 받기 실패 — 캐시 값(1초 흔들림)
    acctroom.publish([_acct("a1", 90, active=True) | {"at": T0 + 2}], now=T0 + 900)
    assert [(s["at"], s["weekly_pct"]) for s in _samples()] == [(T0, 90), (T0 + 300, 92)]


def test_a_future_line_does_not_block_new_samples():
    with open(config.ACCT_ROOM_LOG_PATH, "w", encoding="utf-8") as f:
        f.write(json.dumps({"at": T0 + 86400, "name": "a1", "weekly_pct": 50}) + "\n")      # 시계가 앞서 적힌 줄
    acctroom.publish([_acct("a1", 40, active=True) | {"at": T0}], now=T0)
    assert [s["at"] for s in _samples()] == [T0 + 86400, T0]


# ── 손으로 바꾼 계정 적기(`mark_active`, 이슈 #20744) ───────────────────────


def _snapshot():
    with open(config.ACCT_ROOM_PATH, encoding="utf-8") as f:
        return json.load(f)


def _others():
    """스냅숏 옆의 기록 둘 — 있으면 내용."""
    out = []
    for path in (config.ACCT_SWITCH_PATH, config.ACCT_ROOM_LOG_PATH):
        try:
            with open(path, encoding="utf-8") as f:
                out.append(f.read())
        except FileNotFoundError:
            out.append(None)
    return out


def test_mark_active_moves_only_the_mark():
    acctroom.publish([dict(_acct("a1", 95, active=True, resets_at=_iso(5)), session_pct=40, no_auto=True),
                      dict(_acct("a2", 10), error=True)], now=int(time.time()) - 100, switch_pct=90, next_name="a2", switched_at=7)
    data = _snapshot()
    data["accounts"][0]["later"], data["top"] = [1], {"x": 1}           # 이 판이 모르는 칸도 남는다
    with open(config.ACCT_ROOM_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f)
    logs = _others()
    assert acctroom.mark_active("a2") is True
    data["accounts"][0]["active"], data["accounts"][1]["active"] = False, True
    assert _snapshot() == data and _others() == logs
    assert acctroom.active()["name"] == "a2" and acctroom.active()["weekly"] == 10
    assert [n for n in os.listdir(os.path.dirname(config.ACCT_ROOM_PATH)) if n.endswith(".tmp")] == []


def test_mark_active_adds_an_unlisted_account_with_unknown_usage():
    acctroom.publish([_acct("a1", 95, active=True)])
    assert acctroom.mark_active("새 계정") is True
    now = acctroom.active()
    assert (now["name"], now["weekly"], now["session"]) == ("새 계정", None, None)
    assert [(r["name"], r["active"]) for r in acctroom.rows()["rows"]] == [("a1", False), ("새 계정", True)]


def test_the_next_publish_logs_the_marked_switch():
    acctroom.publish([_acct("a1", 95, active=True), _acct("a2", 10)])
    acctroom.mark_active("a2")
    assert [n for _at, n in acctroom.switches()] == ["a1"]
    acctroom.publish([_acct("a1", 95), _acct("a2", 10, active=True)])
    assert [n for _at, n in acctroom.switches()] == ["a1", "a2"]


@pytest.mark.parametrize("text", [None, "", "{", "[]", '{"ts": 1}', '{"ts": 1, "accounts": {}}', '{"accounts": []}'])
def test_mark_active_without_a_readable_snapshot_writes_nothing(text):
    path = config.ACCT_ROOM_PATH
    if text is not None:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    assert acctroom.mark_active("a1") is False
    if text is None:
        assert not os.path.exists(path)
    else:
        with open(path, encoding="utf-8") as f:
            assert f.read() == text
    assert _others() == [None, None]


def test_mark_active_refuses_an_empty_name_and_survives_a_full_disk(monkeypatch):
    """부르는 쪽은 이미 바꾼 뒤다 — 못 적어도 예외로 「전환 실패」처럼 보이게 하지 않는다."""
    acctroom.publish([_acct("a1", 95, active=True)])
    before = _snapshot()
    assert acctroom.mark_active("") is False and acctroom.mark_active(None) is False

    def full(*_a):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(acctroom.os, "replace", full)
    assert acctroom.mark_active("a2") is False and _snapshot() == before
    assert [n for n in os.listdir(os.path.dirname(config.ACCT_ROOM_PATH)) if n.endswith(".tmp")] == []
