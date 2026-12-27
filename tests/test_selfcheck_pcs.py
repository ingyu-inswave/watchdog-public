"""핵심 자체 점검의 PC 둘(`pc_up`·`pc_busy`, 이슈 #20228 판 2) — `pcs.json` 을 읽어 연속 두 번 같은 관찰 뒤에만 알린다."""
import json

import pytest

import config
import pcs
import selfcheck
from helpers import capture_notes, notices_to_phone

NOW = 2_000_000
HOT = {"load15_core": 3.0, "psi_mem60": 0.0, "mem_avail_pct": 50.0}


@pytest.fixture(autouse=True)
def _no_rules_measure(monkeypatch):
    """`run` 이 규칙 재기(이슈 #20293)를 실제로 돌려 알림을 더하지 않게 한다 — 규칙 알림은 `test_selfcheck_rules.py` 가 잰다."""
    monkeypatch.setattr(selfcheck, "_rules_data", lambda: None)
    monkeypatch.setattr(selfcheck, "_handoff_ids", lambda today: None)


def _pc(name, *, on_mode="always", reach=True, codes=(), sample=None):
    return {"name": name, "on_mode": on_mode, "reach": reach, "kind": "ok" if reach else "conn", "err": "",
            "reasons": [{"code": c, "text": f"{c} 글"} for c in codes],
            "sample": sample if sample is not None else ({"load15_core": 0.2, "psi_mem60": 0.0, "mem_avail_pct": 50.0} if reach else None)}


def _write(pcs_rows, ts=NOW):
    with open(config.PCS_STATE_PATH, "w", encoding="utf-8") as f:
        json.dump({"ts": ts, "pcs": pcs_rows}, f)


def _run(monkeypatch, now):
    monkeypatch.setattr(selfcheck, "gather", lambda now: [])
    selfcheck.run(now)


def _names(rows, now=NOW):
    return [r["name"] for r in selfcheck.pc_results({"ts": now, "pcs": rows}, now)]


def test_down_pc_rings_after_two_rounds_then_recovers(monkeypatch):
    sent = capture_notes(monkeypatch)
    notices_to_phone()
    _write([_pc("pc-a", reach=False, codes=("down",))], NOW)
    _run(monkeypatch, NOW)
    assert sent == []                                              # 첫 관찰은 울리지 않는다
    _write([_pc("pc-a", reach=False, codes=("down",))], NOW + 300)
    _run(monkeypatch, NOW + 300)
    assert [(n["title"], n["prio"]) for n in sent] == [("이상 · PC pc-a 닿지 않음", 4)]
    assert sent[0]["url"] == f"{config.OPS_SVC_BASE}/infra/pc" and sent[0]["body"] == "down 글\n→ 인프라"
    for t in (600, 900):
        _write([_pc("pc-a")], NOW + t)
        _run(monkeypatch, NOW + t)
    assert sent[-1]["title"] == "기록 · PC pc-a 다시 닿음" and len(sent) == 2


def test_single_blip_between_oks_never_rings(monkeypatch):
    sent = capture_notes(monkeypatch)
    notices_to_phone()
    for t, reach in ((0, True), (300, False), (600, True), (900, False), (1200, True)):
        _write([_pc("pc-a", reach=reach, codes=() if reach else ("down",))], NOW + t)
        _run(monkeypatch, NOW + t)
    assert sent == []


def test_busy_rings_info_after_two_rounds_with_numbers(monkeypatch):
    sent = capture_notes(monkeypatch)
    notices_to_phone()
    hot = {"load15_core": 2.1, "psi_mem60": 3.0, "mem_avail_pct": 41.0}
    for t in (0, 300):
        _write([_pc("pc-a", sample=hot, codes=("busy",))], NOW + t)
        _run(monkeypatch, NOW + t)
    assert [(n["title"], n["prio"]) for n in sent] == [("이상 · PC pc-a 과부하", 3)]
    assert sent[0]["body"] == "pc-a 15분 부하 2.10/코어 · 메모리 기다림 3% · 쓸 수 있는 메모리 41%\n→ 인프라"


def test_sometimes_pc_never_rings_up(monkeypatch):
    sent = capture_notes(monkeypatch)
    for t in (0, 300, 600):
        _write([_pc("lap", on_mode="sometimes", reach=False, codes=("down",))], NOW + t)
        _run(monkeypatch, NOW + t)
    assert sent == []
    assert _names([_pc("lap", on_mode="sometimes", reach=False, codes=("down",))]) == []


def test_off_pc_counts_neither_up_nor_busy_and_other_taken_out_still_counts_up():
    assert _names([_pc("a", sample=HOT)]) == ["pc_up:a", "pc_setup:a", "pc_busy:a"]
    assert _names([_pc("a", sample=HOT, codes=("off",))]) == []                # 빼 두면 pc_up 도 안 센다
    assert _names([_pc("a", reach=False, codes=("off", "down"))]) == []        # 빼 두고 끄는 일은 안 울린다
    for code in ("power", "net", "closed"):                                    # 안 받는 PC 는 pc_busy 만 안 센다
        assert _names([_pc("a", sample=HOT, codes=(code,))]) == ["pc_up:a", "pc_setup:a"], code
    assert _names([_pc("a", sample=HOT, codes=("busy",))]) == ["pc_up:a", "pc_setup:a", "pc_busy:a"]
    busy = [r for r in selfcheck.pc_results({"ts": NOW, "pcs": [_pc("a", sample=HOT)]}, NOW) if r["name"] == "pc_busy:a"][0]
    assert busy["ok"] is False and busy["severity"] == "info"


def test_recovery_rings_even_when_the_pc_comes_back_closed(monkeypatch):
    sent = capture_notes(monkeypatch)
    notices_to_phone()
    for t in (0, 300):
        _write([_pc("pc-a", reach=False, codes=("down",))], NOW + t)
        _run(monkeypatch, NOW + t)
    assert [n["title"] for n in sent] == ["이상 · PC pc-a 닿지 않음"]
    for t in (600, 900):                                                       # 닿지만 PC 에서 닫아 둔 채
        _write([_pc("pc-a", codes=("closed",))], NOW + t)
        _run(monkeypatch, NOW + t)
    assert [n["title"] for n in sent] == ["이상 · PC pc-a 닿지 않음", "기록 · PC pc-a 다시 닿음"]


def test_unreachable_or_unmeasured_pc_has_no_busy_and_unseen_has_no_up():
    assert _names([_pc("a", reach=False, codes=("down",))]) == ["pc_up:a"]
    assert _names([_pc("a", reach=False, codes=("unseen",))]) == []
    assert _names([_pc("a", reach=True, sample={"load15_core": None})]) == ["pc_up:a", "pc_setup:a", "pc_busy:a"]


def test_setup_is_its_own_alert_and_up_stays_green():
    rows = [_pc("a", reach=False, codes=("auth",))]
    got = {r["name"]: r for r in selfcheck.pc_results({"ts": NOW, "pcs": rows}, NOW)}
    assert set(got) == {"pc_up:a", "pc_setup:a"}
    assert got["pc_up:a"]["ok"] is True and got["pc_setup:a"]["ok"] is False
    assert got["pc_setup:a"]["say"] == {"fail": "PC a 손볼 것", "ok": "PC a 손볼 것 풀림"}
    assert got["pc_setup:a"]["detail"] == "auth 글"


def test_setup_alert_title_is_words(monkeypatch):
    sent = capture_notes(monkeypatch)
    notices_to_phone()
    for t in (0, 300):
        _write([_pc("pc-a", reach=False, codes=("agent",))], NOW + t)
        _run(monkeypatch, NOW + t)
    assert [n["title"] for n in sent] == ["이상 · PC pc-a 손볼 것"]
    assert all(":" not in n["title"] for n in sent)


def test_missing_or_garbled_state_file_is_silent(monkeypatch, capsys):
    capture_notes(monkeypatch)
    _run(monkeypatch, NOW)                                         # 파일 없음
    with open(config.PCS_STATE_PATH, "w", encoding="utf-8") as f:
        f.write("[1, 2]")
    _run(monkeypatch, NOW + 300)
    with open(config.PCS_STATE_PATH, "w", encoding="utf-8") as f:
        json.dump({"ts": NOW, "pcs": "x"}, f)
    _run(monkeypatch, NOW + 600)
    assert capsys.readouterr().err == ""
    assert selfcheck.pc_round({}, NOW, None) == []


def test_stale_state_file_changes_nothing(monkeypatch):
    capture_notes(monkeypatch)
    _write([_pc("pc-a", reach=False, codes=("down",))], NOW - pcs.STATE_FRESH_S - 1)
    _run(monkeypatch, NOW)
    with open(config.SELFCHECK_STATE_PATH, encoding="utf-8") as f:
        assert json.load(f) == {}


def test_pc_rows_stay_out_of_the_check_snapshot(monkeypatch):
    capture_notes(monkeypatch)
    _write([_pc("pc-a")], NOW)
    _run(monkeypatch, NOW)
    assert selfcheck.latest()["checks"] == []


def test_removed_pc_state_is_forgotten(monkeypatch):
    capture_notes(monkeypatch)
    for t in (0, 300):
        _write([_pc("pc-a", reach=False, codes=("down",))], NOW + t)
        _run(monkeypatch, NOW + t)
    _write([], NOW + 600)
    _run(monkeypatch, NOW + 600)
    with open(config.SELFCHECK_STATE_PATH, encoding="utf-8") as f:
        st = json.load(f)
    assert "pc_up:pc-a" not in st and "pc_up:pc-a" not in st.get("_streak", {})


def test_taken_out_gap_does_not_join_two_separate_observations():
    st = {}
    down = _pc("a", reach=False, codes=("down",))
    selfcheck.pc_round(st, NOW, {"ts": NOW, "pcs": [down]})
    selfcheck.pc_round(st, NOW + 300, {"ts": NOW + 300, "pcs": [_pc("a", reach=False, codes=("off", "down"))]})
    assert "pc_up:a" not in st["_streak"]
    selfcheck.pc_round(st, NOW + 600, {"ts": NOW + 600, "pcs": [down]})
    assert "pc_up:a" not in st                                     # 떨어진 두 관찰은 아직 한 번이다


def test_pc_failure_does_not_stop_the_core_round(monkeypatch, capsys):
    capture_notes(monkeypatch)

    def boom(st, now, data):
        raise RuntimeError("x")
    monkeypatch.setattr(selfcheck, "pc_round", boom)
    _run(monkeypatch, NOW)
    assert "PC 점검 실패" in capsys.readouterr().err
    assert selfcheck.latest()["ts"] == NOW


def test_a_session_pc_with_a_full_disk_rings_at_the_console_disk_limit():
    """세션이 도는 작업자의 디스크(이슈 #20676) — 시험만 돌리는 PC, 관제소 PC, 디스크를 못 잰 표본은 안 센다."""
    def pc(name, used, **kw):
        return {**_pc(name, sample={"load15_core": 0.1, "home_size": 100 << 30, "home_free": (100 - used) << 30}), "jobs": "session", "ssh": "u@h", **kw}
    rows = [pc("a", 86), pc("b", 85), pc("c", 99, jobs="run"), pc("d", 99, ssh="local"), {**_pc("e"), "jobs": "session", "ssh": "u@h"}]
    got = {r["name"]: r for r in selfcheck.pc_results({"ts": NOW, "pcs": rows}, NOW) if r["name"].startswith("pc_disk:")}
    assert {k: r["ok"] for k, r in got.items()} == {"pc_disk:a": False, "pc_disk:b": True}
    assert got["pc_disk:a"]["detail"] == "a 홈 디스크 86% · 남은 14GB"
