"""PC 등록부의 ssh 한 번 부르기·표본 정리·「일을 받나」 판정(`pcs`, 이슈 #20228 판 2).

시험 자료의 호스트·주소는 예약 호스트(`*.example`)와 문서용 대역(192.0.2.0/24·198.51.100.0/24·203.0.113.0/24)만 쓴다(발행 게이트).
ssh 는 늘 주입한 `Runner` 로 잰다 — 진짜 ssh 를 띄우지 않는다."""
import time
import pytest
import config
import pcs, pcagent

NOW = 1_765_335_600.0
ROW = {"name": "lap", "ssh": "user@pc-a.example", "slots": 3, "jobs": "session", "session_slots": 3, "on_mode": "sometimes",
       "rank": 3, "only_on_power": 0, "only_on_net": "", "wd_dir": "", "off_until": 0, "off_by": "", "off_at": "",
       "created": "x", "updated": "x"}
NET = "203.0.112.0/22"          # 203.0.112.0 ~ 203.0.115.255


def _sample(**over):
    s = {"at": NOW, "nproc": 20, "load": [1.0, 2.0, 4.0], "load5_core": 0.1, "load15_core": 0.2, "mem_total": 100,
         "mem_avail": 50, "mem_avail_pct": 50.0, "psi_cpu10": 1.0, "psi_cpu60": 1.0, "psi_mem10": 0.0, "psi_mem60": 0.0,
         "home_free": 10, "home_size": 20, "mains": True, "addrs": ["203.0.113.231"], "accepting": True,
         "version": pcagent.AGENT_VERSION, "python": "3.14.4"}
    return {**s, **over}


def _st(kind="ok", **over):
    return {"kind": kind, "err": "", "at": NOW, "last_ok_at": NOW if kind == "ok" else None,
            "sample": _sample(**over) if kind == "ok" else None}


def codes(row, st, now=NOW):
    return [r["code"] for r in pcs.reasons(row, st, now)]


class Runner:
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def __call__(self, argv, timeout):
        self.calls.append(argv)
        return self.answers.pop(0)


@pytest.fixture
def key(tmp_path):
    p = tmp_path / "id_watchdog_pc"
    p.write_text("k")
    return str(p)


def test_call_retries_name_resolution_once(key):
    bad = (255, b"", "ssh: Could not resolve hostname pc-a.example: Name or service not known")
    r = Runner(bad, (0, b'{"ok": true, "version": 1}\n', ""))
    assert pcs.call("user@pc-a.example", ["stat"], runner=r, key=key).kind == "ok" and len(r.calls) == 2
    r = Runner(bad, bad, bad)
    assert pcs.call("user@pc-a.example", ["stat"], runner=r, key=key).kind == "resolve" and len(r.calls) == 2


@pytest.mark.parametrize("answer,kind", [((255, b"", "user@h: Permission denied (publickey)."), "auth"),
                                         ((255, b"", "Host key verification failed."), "hostkey"),
                                         ((255, b"", "ssh: connect to host h port 22: Connection refused"), "conn"),
                                         ((124, b"", ""), "timeout"), ((0, b"Traceback", ""), "agent"),
                                         ((1, b'{"ok": false, "code": "bad-request"}\n', ""), "agent")])
def test_call_classifies(key, answer, kind):
    r = Runner(answer)
    assert pcs.call("h", ["stat"], runner=r, key=key).kind == kind and len(r.calls) == 1


def test_call_ok_carries_the_last_json_line(key):
    r = Runner((0, b'motd noise\n{"ok": true, "version": 1, "load": [1, 2, 3]}\n', ""))
    got = pcs.call("h", ["stat"], runner=r, key=key)
    assert got.kind == "ok" and got.data["load"] == [1, 2, 3]


def test_missing_key_never_spawns_ssh(tmp_path):
    r = Runner()
    assert pcs.call("h", ["stat"], runner=r, key=str(tmp_path / "none")).kind == "nokey" and r.calls == []


def test_default_key_and_ssh_are_isolated_in_tests():
    """루트 conftest 가 키·ssh 자리를 없는 임시 경로로 돌린다 — 시험이 진짜 키·ssh 에 못 닿는다."""
    assert pcs.call("h", ["stat"]).kind == "nokey"
    assert "no-pc-ssh" in config.PC_SSH_BIN and "no-pc-key" in config.PC_SSH_KEY


def test_default_runner_maps_timeout_and_missing_binary(tmp_path):
    assert pcs._run([str(tmp_path / "none")], 1)[0] == 255
    fake = tmp_path / "slow"
    fake.write_text("#!/bin/sh\nexec sleep 5\n")
    fake.chmod(0o755)
    assert pcs._run([str(fake)], 0.2)[0] == 124


def test_ssh_argv_disables_multiplexing(key):
    a = pcs.ssh_argv("user@pc-a.example", ["stat"], key)
    assert a[-2:] == ["user@pc-a.example", "stat"] and "ControlMaster=no" in a and "ControlPath=none" in a and "BatchMode=yes" in a
    assert a[:3] == [config.PC_SSH_BIN, "-i", key]


def test_normalize_per_core_and_pct():
    st = {"ok": True, "version": 1, "at": NOW, "nproc": 8, "load": [1.0, 4.0, 12.0], "mem": {"total": 1000, "avail": 40},
          "psi": {"cpu": {"avg10": 3.0, "avg60": 2.0}, "memory": None}, "home": {"path": "/opt/h", "free": 5, "size": 9},
          "mains": None, "addrs": [], "accepting": True, "python": "3.13.1"}
    s = pcs.normalize(st)
    assert (s["load5_core"], s["load15_core"], s["mem_avail_pct"]) == (0.5, 1.5, 4.0)
    assert (s["psi_cpu10"], s["psi_cpu60"], s["psi_mem60"]) == (3.0, 2.0, None)
    assert (s["home_free"], s["home_size"], s["version"]) == (5, 9, 1)


def test_normalize_unreadable_everything_is_none():
    s = pcs.normalize({"ok": True, "version": 1, "at": NOW, "nproc": None, "load": None, "mem": None,
                       "psi": {"cpu": None, "memory": None}, "home": None, "mains": None, "addrs": None,
                       "accepting": True, "python": None})
    assert all(s[k] is None for k in ("load", "load5_core", "load15_core", "mem_avail_pct", "psi_cpu10", "psi_mem60",
                                      "home_free", "home_size", "addrs", "python"))


def test_overloaded_thresholds():
    assert not pcs.overloaded(_sample(load15_core=1.5, psi_mem60=20.0, mem_avail_pct=5.0))
    assert pcs.overloaded(_sample(load15_core=1.51))
    assert pcs.overloaded(_sample(psi_mem60=20.1))
    assert pcs.overloaded(_sample(mem_avail_pct=4.9))
    assert not pcs.overloaded(_sample(psi_mem60=None))
    assert not pcs.overloaded(None)


def test_crowded_reads_the_five_minute_load_and_never_the_unread():
    """바쁨(이슈 #20545) — 5분 부하만, 문턱과 같으면 바쁨, 0 은 끔, 못 쟀으면 안 바쁨."""
    assert pcs.crowded({"load5_core": 0.3, "load15_core": None}, 30)
    assert not pcs.crowded({"load5_core": 0.1, "load15_core": 0.9}, 30)        # 막 끝난 PC 는 바쁘지 않다
    assert not pcs.crowded({"load5_core": 0.29, "load15_core": 0.1}, 30)
    assert not pcs.crowded({"load5_core": 9, "load15_core": 9}, 0)
    assert not pcs.crowded(None, 30) and not pcs.crowded({"load5_core": None, "load15_core": "x"}, 30)


def test_reasons_order_and_layers():
    assert codes(ROW, _st()) == []
    assert codes(ROW, None) == ["unseen"]
    assert codes({**ROW, "only_on_power": 1}, _st(mains=False)) == ["power"]
    assert codes({**ROW, "only_on_power": 1}, _st(mains=None)) == ["power"]
    assert codes({**ROW, "only_on_net": NET}, _st(addrs=["198.51.100.9"])) == ["net"]
    assert codes({**ROW, "only_on_net": NET}, _st()) == []
    assert codes(ROW, _st(accepting=False)) == ["closed"]
    assert codes(ROW, _st(load15_core=3.0)) == ["busy"]
    assert codes(ROW, _st(version=0)) == ["agent"]
    assert codes({**ROW, "off_until": -1, "only_on_power": 1}, _st("conn")) == ["off", "down"]   # 안 닿으면 조건은 모른다
    assert codes(ROW, _st("auth")) == ["auth"] and codes(ROW, _st("nokey")) == ["auth"]


def test_net_holds_when_any_address_is_inside_the_range():
    """도커·브리지 주소가 섞여 있어도 대역 안 주소가 하나만 있으면 사내망이다."""
    row = {**ROW, "only_on_net": NET}
    assert codes(row, _st(addrs=["192.0.2.1", "203.0.114.7"])) == []
    assert codes(row, _st(addrs=[])) == ["net"] and codes(row, _st(addrs=None)) == ["net"]


def test_failed_sample_is_not_overloaded_and_shows_not_measured():
    """P5 — 표본 없음(`sample=None`)은 과부하로 안 센다. 닿은 적 있는데 이번에 못 쟀다면 까닭은 못 잰 쪽이다."""
    assert codes(ROW, {"kind": "ok", "err": "", "at": NOW, "last_ok_at": NOW, "sample": None}) == ["unseen"]
    assert codes(ROW, {"kind": "conn", "err": "x", "at": NOW, "last_ok_at": NOW - 60, "sample": None}) == ["down"]
    assert "busy" not in codes(ROW, {"kind": "agent", "err": "x", "at": NOW, "last_ok_at": None, "sample": None})


def test_reason_texts():
    texts = {k: pcs.reasons(ROW, st, NOW)[0]["text"] for k, st in
             (("unseen", None), ("agent", _st(version=0)), ("nokey", _st("nokey")), ("auth", _st("auth")),
              ("hostkey", _st("hostkey")))}
    assert texts["unseen"] == "아직 안 쟀다"
    assert texts["agent"] == "PC 쪽 프로그램이 없거나 낡았다 — bin/pc check lap"
    assert texts["nokey"] == "관제소 키가 없다 — bin/pc check lap"
    assert texts["auth"] == "관제소 키를 안 받는다 — bin/pc check lap"
    # K2 — 호스트 키 실패는 관제소 키 탓이 아니다(code 는 `auth` 그대로)
    assert texts["hostkey"] == "이 PC 의 호스트 키를 모른다 — bin/pc check lap"
    assert pcs.reasons(ROW, _st("hostkey"), NOW)[0]["code"] == "auth"
    assert pcs.reasons({**ROW, "only_on_power": 1}, _st(mains=False), NOW)[0]["text"] == "전원에 안 꽂혔다"
    assert pcs.reasons({**ROW, "only_on_net": NET}, _st(addrs=[]), NOW)[0]["text"] == "사내망 밖이다"
    assert pcs.reasons(ROW, _st(accepting=False), NOW)[0]["text"] == "PC 에서 닫음"
    assert pcs.reasons(ROW, _st(load15_core=9), NOW)[0]["text"] == "과부하"


def test_down_text_names_last_contact():
    last = NOW - 86400 * 2
    st = {"kind": "timeout", "err": "", "at": NOW, "last_ok_at": last, "sample": None}
    assert pcs.reasons(ROW, st, NOW)[0]["text"] == "PC 가 답이 없다 — 마지막 닿음 " + time.strftime("%m-%d %H:%M", time.localtime(last))
    assert pcs.reasons(ROW, {**st, "last_ok_at": None}, NOW)[0]["text"] == "PC 가 답이 없다"


def test_off_window_expires_by_itself():
    row = {**ROW, "off_until": int(NOW) + 60}
    assert codes(row, _st()) == ["off"] and codes(row, _st(), NOW + 61) == []
    assert codes({**ROW, "off_until": -1}, _st(), NOW + 10 ** 7) == ["off"]


def test_off_text_says_until_when():
    t = pcs.reasons({**ROW, "off_until": -1}, _st(), NOW)[0]["text"]
    assert t == "빼 둠 — 다시 켤 때까지"
    until = int(NOW) + 3600
    assert pcs.reasons({**ROW, "off_until": until}, _st(), NOW)[0]["text"] == "빼 둠 — " + time.strftime("%H:%M", time.localtime(until)) + " 까지"
    far = int(NOW) + 3 * 86400
    assert pcs.reasons({**ROW, "off_until": far}, _st(), NOW)[0]["text"] == "빼 둠 — " + time.strftime("%m-%d %H:%M", time.localtime(far)) + " 까지"


def test_taken_out_leaves_busy_out():
    assert set(pcs.TAKEN_OUT) <= set(pcs.REASONS) and "busy" not in pcs.TAKEN_OUT


def test_a_pc_left_with_nothing_to_take_does_not_take():
    """무거운 실행만 받는 PC 가 무거운 시험을 안 받게 되면 받는 것이 없다. 세션까지 받는 PC 는 그대로 받는다."""
    run = {**ROW, "jobs": "run", "session_slots": 0, "slots": 0}
    assert pcs.reasons(run, _st(), NOW) == [{"code": "noheavy", "text": "무거운 시험을 안 받게 해 뒀다"}]
    assert codes({**run, "slots": 1}, _st()) == [] == codes({**ROW, "slots": 0}, _st())
    assert codes(run, _st(load15_core=9.0)) == ["noheavy", "busy"] and codes(run, _st("conn")) == ["down"] and codes(run, None) == ["unseen"]
    b = pcs.board([run, {**ROW, "name": "s", "slots": 0}], {"lap": _st(), "s": _st()}, NOW)
    assert [(p["takes"], p["free"]) for p in b] == [(False, 0), (True, 0)]
    assert pcs.list_lines(b, NOW)[0].startswith("PC 2대 — 일을 받는 PC 1 ·")
    assert pcs.list_lines(b, NOW)[1] == "lap  안 받는다 — 무거운 시험을 안 받게 해 뒀다  무거운 실행만"
    assert not pcs.alerting({**b[0], "on_mode": "always"}) and "noheavy" not in pcs.TAKEN_OUT       # 도는 시험은 끝까지 돈다


def test_board_free_and_busy_seam():
    rows = [ROW, {**ROW, "name": "pc-a", "slots": 2, "jobs": "run", "session_slots": 0}]
    b = pcs.board(rows, {"lap": _st(), "pc-a": _st("conn")}, NOW, busy={"lap": 1})
    assert [(x["name"], x["takes"], x["free"], x["busy"], x["reach"]) for x in b] == [("lap", True, 0, 1, True), ("pc-a", False, 0, 0, False)]
    assert pcs.board(rows, {}, NOW)[0]["reasons"][0]["code"] == "unseen"
    assert b[0]["slots"] == 3 and b[0]["kind"] == "ok" and b[1]["kind"] == "conn" and b[0]["sample"]["nproc"] == 20
    unseen = pcs.board(rows, {}, NOW)[0]
    assert (unseen["kind"], unseen["err"], unseen["last_ok_at"], unseen["sample"], unseen["free"]) == (None, "", None, None, 0)


def test_board_carries_tick_time():
    """K1 — 항목마다 그 PC 를 마지막으로 부른 시각(`at`, 표본 상태의 벽시계). 닿지 않은 PC 도 언제 쟀는지 말한다."""
    rows = [ROW, {**ROW, "name": "pc-a"}, {**ROW, "name": "pc-b"}]
    down = {"kind": "conn", "err": "x", "at": NOW - 5, "last_ok_at": None, "sample": None}
    b = pcs.board(rows, {"lap": _st(), "pc-a": down}, NOW)
    assert [x["at"] for x in b] == [NOW, NOW - 5, None]


def test_board_free_never_negative():
    assert pcs.board([ROW], {"lap": _st()}, NOW, busy={"lap": 9})[0]["free"] == 0


def test_local_sample_takes_load_mem_psi_from_boxstat():
    agent = {"ok": True, "version": 1, "at": NOW, "nproc": 1, "load": [9, 9, 9], "mem": {"total": 1, "avail": 1},
             "psi": {"cpu": None, "memory": None}, "home": None, "mains": None, "addrs": [], "accepting": True, "python": "3.14.4"}
    view = {"at": NOW, "cores": 24, "load": (2.4, 4.8, 12.0), "mem": {"total": 1000, "free": 600},
            "psi": {"cpu": 5.0, "memory": 1.0, "io": 0.0}, "psi60": {"cpu": 4.0, "memory": 2.0}}
    s = pcs.local_sample(view, agent)
    assert (s["nproc"], s["load5_core"], s["mem_avail_pct"], s["psi_cpu10"], s["psi_mem60"]) == (24, 0.2, 60.0, 5.0, 2.0)
    assert pcs.local_sample({**view, "at": None}, agent)["nproc"] == 1


def test_local_sample_keeps_agent_values_boxstat_could_not_read():
    agent = {"ok": True, "version": 1, "at": NOW, "nproc": 4, "load": [1, 2, 4], "mem": {"total": 100, "avail": 30},
             "psi": {"cpu": {"avg10": 1.0, "avg60": 2.0}, "memory": {"avg10": 3.0, "avg60": 4.0}}, "home": None,
             "mains": None, "addrs": [], "accepting": True, "python": "3.14.4"}
    view = {"at": NOW, "cores": None, "load": None, "mem": None, "psi": None, "psi60": None}
    assert pcs.local_sample(view, agent) == pcs.normalize(agent)


def test_non_numeric_psi_is_unread_not_a_crash():
    st = {"ok": True, "version": pcagent.AGENT_VERSION, "nproc": 4, "load": [1, 1, 1], "mem": {"total": 100, "avail": 50},
          "psi": {"cpu": {"avg10": "x", "avg60": None}, "memory": {"avg10": 1.0, "avg60": "20.5"}}}
    s = pcs.normalize(st)
    assert (s["psi_cpu10"], s["psi_cpu60"], s["psi_mem10"], s["psi_mem60"]) == (None, None, 1.0, None)
    assert pcs.overloaded({"load15_core": "9", "psi_mem60": float("nan"), "mem_avail_pct": True}) is False
    b = pcs.board([ROW], {"lap": {**_st(), "sample": {**_sample(), "psi_mem60": "bad"}}}, NOW)
    assert b[0]["takes"] is True


def test_version_three_is_taken_out_but_four_still_takes_work():
    assert pcagent.AGENT_VERSION == 13 and pcs.AGENT_MIN == 4     # 5 는 `perf`, 6 은 `copy-*` 동사, 7 은 `link` 동사, 8 은 submit 의 `line`, 9 는 `link` 의 `feed=`, 10 은 `errand=`, 12 는 `net-max` — 일 경로는 4 와 같다
    assert pcs.LINE_AGENT_MIN == 8
    assert codes(ROW, _st(version=6)) == []                      # 판 6 PC 는 옛 방식 일을 그대로 받는다
    assert codes(ROW, _st(version=3)) == ["agent"] and codes(ROW, _st(version=2)) == ["agent"] and codes(ROW, _st()) == []
    assert codes(ROW, _st(version=4)) == []                      # 판 4 PC 는 복사 전에도 일을 받는다


# ── 트래픽 한도(이슈 #20768) ───────────────────────────────────────────────────

GB = 1 << 30
CAPPED = {**ROW, "net_cap_gb": 20, "net_hour_gb": 5, "net_over": "hold"}


def _traffic(day, hour, **over):
    return {**_st(**over), "traffic": {"day": int(day * GB), "hour": int(hour * GB), "since": None, "at": NOW}}


def test_a_pc_over_its_traffic_cap_does_not_take():
    assert pcs.reasons(CAPPED, _traffic(21.3, 0.8), NOW) == [{"code": "cap_day", "text": "오늘 트래픽 한도를 넘었다 — 21.3 / 20 GB"}]
    assert pcs.reasons(CAPPED, _traffic(10, 10.4), NOW) == [{"code": "cap_hour", "text": "1시간 트래픽 한도를 넘었다 — 10.4 / 5 GB"}]
    assert codes(CAPPED, _traffic(21, 6, accepting=False, load15_core=9)) == ["closed", "cap_day", "cap_hour", "busy"]
    assert codes(CAPPED, _traffic(19, 4)) == []


def test_traffic_cap_is_silent_when_only_alerting_unmeasured_or_unlimited():
    assert codes({**CAPPED, "net_over": "alert"}, _traffic(99, 99)) == []
    assert codes(CAPPED, _st()) == [] and codes(CAPPED, {**_st(), "traffic": None}) == []
    assert codes({**CAPPED, "net_cap_gb": 0, "net_hour_gb": 0}, _traffic(99, 99)) == []
    assert codes(ROW, _traffic(99, 99)) == []


def test_over_the_cap_does_not_take_a_running_test_out():
    """도는 시험을 취소하고 옮기면 처음부터 다시 받아 전체 양이 오히려 는다(설계 「도는 일」)."""
    assert {"cap_day", "cap_hour"} <= set(pcs.REASONS) and not {"cap_day", "cap_hour"} & set(pcs.TAKEN_OUT)


def test_board_carries_the_traffic():
    st = _traffic(21, 0)
    got = pcs.board([CAPPED], {"lap": st}, NOW)[0]
    assert got["traffic"] == st["traffic"] and not got["takes"]
    assert pcs.board([CAPPED], {}, NOW)[0]["traffic"] is None


# ── 이름이 안 풀리는 것과 PC 가 답이 없는 것(이슈 #20797) ──

WAY = {"host": "lap.local", "addr": "192.0.2.7", "at": NOW - 60, "since": NOW - 30, "other": False}
NO_NAME = "ssh: Could not resolve hostname lap.local: Name or service not known"


@pytest.mark.parametrize("st,word,text", [
    ({"kind": "resolve", "err": NO_NAME}, "이름 안 풀림", "이름이 안 풀린다(lap.local)"),
    ({"kind": "resolve", "err": NO_NAME, "way": {**WAY, "addr": ""}}, "이름 안 풀림", "이름이 안 풀린다(lap.local)"),
    ({"kind": "timeout", "err": "", "way": WAY}, "이름 안 풀림", "이름이 안 풀리고(lap.local) 마지막 주소 192.0.2.7 도 답이 없다"),
    ({"kind": "resolve", "err": "Host key verification failed.", "way": {**WAY, "other": True}}, "이름 안 풀림",
     "이름이 안 풀린다(lap.local) · 마지막 주소 192.0.2.7 에는 다른 기기가 있다"),
    ({"kind": "conn", "err": "ssh: connect to host 192.0.2.7 port 22: No route to host", "way": None}, "답 없음", "PC 가 답이 없다")])
def test_a_lost_name_and_a_dead_pc_say_different_things(st, word, text):
    st = {"at": NOW, "last_ok_at": None, "sample": None, **st}
    got = pcs.reasons(ROW, st, NOW)
    assert [(r["code"], r["word"], r["text"]) for r in got] == [("down", word, text)]
    p = pcs.board([ROW], {"lap": st}, NOW)[0]
    assert pcs.list_lines([p], NOW)[1].startswith(f"lap  안 받는다 — {text}") and pcs.way_text(p) == ""


def test_a_pc_reached_by_its_last_address_takes_work_and_says_so():
    p = pcs.board([ROW], {"lap": {**_st(), "way": WAY}}, NOW)[0]
    assert p["takes"] and "이름(lap.local)이 안 풀려 마지막 주소 192.0.2.7 로 간다" in pcs.list_lines([p], NOW)[1]


def test_another_machine_on_the_last_address_is_a_lost_name(key, monkeypatch):
    """이름으로 갔는데 호스트 키가 다르면 사람이 볼 일이고, 마지막 주소로 간 것이면 이름의 일이다."""
    bad = (255, b"", "Host key verification failed.")
    assert pcs.call("user@pc-a.example", ["stat"], runner=Runner(bad), key=key).kind == "hostkey"
    seen = []
    monkeypatch.setattr(pcs.pcaddr, "mark_other", lambda t: seen.append(t) or True)
    assert pcs.call("user@pc-a.example", ["stat"], runner=Runner(bad), key=key).kind == "resolve" and seen == ["user@pc-a.example"]
    assert pcs.call("user@pc-a.example", ["stat"], runner=Runner(bad), key=key, via="u@h").kind == "hostkey" and len(seen) == 1
