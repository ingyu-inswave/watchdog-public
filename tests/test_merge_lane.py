"""머지 큐 줄 판 단계(이슈 #2413 판 3) — 장비 이름·겹침·단계 그림·「다시 돌리기 전에」.

저장소 키는 시험 안 가짜 키만 쓴다(`merge_lane.py` 는 저장소 키 리터럴 그물 안이다).
"""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402,F401

import config  # noqa: E402
import merge_lane  # noqa: E402


def test_hosts_of_names_by_role(monkeypatch):
    monkeypatch.setattr(merge_lane.statusline_merge, "host_label", lambda n: "hp")
    monkeypatch.setattr(merge_lane.statusline_merge, "remote_host_names", lambda k: ["lg"])
    monkeypatch.setattr(config, "dash_machine_names", lambda: {"local": "타워", "remote": "lg타워"})
    monkeypatch.setattr(config, "MERGE_REPOS", {"a": {"remote": {"client": "x"}, "gate": ["bin/esq-test"]},
                                                "b": {"gate": ["scripts/claude-home-test"]},
                                                "c": {"gate": ["bin/claude-test"]}})
    assert merge_lane.hosts_of("a") == {"short": "lg", "long": "lg타워", "fallback": "원격이 안 되면 hp 로컬 한 번",
                                        "laptop": ""}
    b = merge_lane.hosts_of("b")
    assert b["long"] == "hp(타워)" and b["short"] == "hp" and b["fallback"] == ""
    assert b["laptop"] == "lt(노트북)", "노트북 이름은 대시보드 기본"
    assert merge_lane.hosts_of("c")["laptop"] == ""
    monkeypatch.setattr(merge_lane.statusline_merge, "remote_host_names", lambda k: [])
    assert merge_lane.hosts_of("a")["short"] == "hp" and merge_lane.hosts_of("a")["fallback"] == ""
    config.MERGE_REPOS["b"]["home"] = "w1"                       # 집이 다른 PC 면 거기서 돈다
    assert merge_lane.hosts_of("b")["short"] == merge_lane.hosts_of("b")["long"] == "w1"

    def boom(k):
        raise OSError("x")
    monkeypatch.setattr(merge_lane.statusline_merge, "remote_host_names", boom)
    assert merge_lane.hosts_of("a") == {"short": "", "long": "", "fallback": "", "laptop": ""}


# ── 판 3 Task 4: 겹침·장비·머지 게이트·배치 게이트·push/머지 뒤·다시 돌리기 전에 ─────────────

def _t(hm, day="2026-12-04"):
    return f"{day}T{hm}:00"


def test_overlaps_boundaries():
    now = dt.datetime(2026, 12, 4, 10, 20)
    bar = {"start": _t("10:00"), "end": _t("10:10")}
    assert merge_lane.overlaps(bar, [{"start": _t("10:10"), "finish": _t("10:30")}], None, now) is False, "닿기만"
    assert merge_lane.overlaps(bar, [{"start": _t("10:05"), "finish": _t("10:30")}], None, now) is True
    assert merge_lane.overlaps(bar, [{"start": _t("10:05"), "finish": ""}], _t("10:05"), now) is True
    assert merge_lane.overlaps(bar, [{"start": _t("10:05"), "finish": ""}], _t("09:00"), now) is False
    assert merge_lane.overlaps({"start": _t("10:00"), "end": ""}, [{"start": _t("10:05"), "finish": _t("10:30")}],
                               None, now) is False
    assert merge_lane.overlaps(bar, [], None, now) is False


HOSTS = {"short": "hp", "long": "hp(이 머신)", "fallback": "", "laptop": ""}
NOW4 = dt.datetime(2026, 12, 4, 15, 0)


def _band(**over):
    b = {"rid": 9, "current": {"name": "pytest", "elapsed_sec": 50, "normal_sec": 100}, "elapsed_sec": 120,
         "normal": {"sec": 389.0}, "late_sec": None, "stages": [], "lanes": []}
    b.update(over)
    return b


def test_machine_step_load_states():
    h = merge_lane.machine_html("x", HOSTS, None, None, NOW4)
    assert "도는 게이트가 없어 재지 않는다" in h and "hp(이 머신)" in h and "<b>장비</b>" in h
    fresh = {"at": NOW4.timestamp() - 10, "running": [{"rid": 9, "host": "hp", "load_pct": 8, "gate_pct": 4}]}
    h = merge_lane.machine_html("x", HOSTS, _band(), fresh, NOW4)
    assert "게이트 빠르기 pytest 보통 안(50초 / 1분 40초) · 1분 부하 8% · 게이트 몫 4%" in h
    assert '<span class="num">hp(이 머신)</span>' in h
    stale = dict(fresh, at=NOW4.timestamp() - 61)
    assert "게이트 빠르기 pytest 보통 안(50초 / 1분 40초) · 부하 값 없음" in merge_lane.machine_html(
        "x", HOSTS, _band(), stale, NOW4)
    other = dict(fresh, running=[dict(fresh["running"][0], rid=10)])
    assert "부하 값 없음" in merge_lane.machine_html("x", HOSTS, _band(), other, NOW4)
    assert "부하 값 없음" in merge_lane.machine_html("x", HOSTS, _band(), None, NOW4)
    nogate = dict(fresh, running=[dict(fresh["running"][0], gate_pct=None)])
    assert "1분 부하 8% · 게이트 몫 재는 중" in merge_lane.machine_html("x", HOSTS, _band(), nogate, NOW4)
    h = merge_lane.machine_html("x", HOSTS, _band(), fresh, NOW4, pace="pytest 보통보다 13% 느림")
    assert "게이트 빠르기 pytest 보통보다 13% 느림 · 1분 부하 8%" in h
    lg = dict(fresh, running=[dict(fresh["running"][0], host="lg")])
    assert '<span class="num">lg</span>' in merge_lane.machine_html("x", HOSTS, _band(), lg, NOW4)
    full = dict(HOSTS, laptop="lt(노트북)", fallback="원격이 안 되면 hp 로컬 한 번")
    assert "hp(이 머신) + lt(노트북) · 원격이 안 되면 hp 로컬 한 번" in merge_lane.machine_html(
        "x", full, None, None, NOW4)


def test_gate_step_budget_stages_and_bars(monkeypatch):
    monkeypatch.setattr(merge_lane.merge_worker, "repo_gate_budget", lambda k: 3390)
    normal = {"sec": 389.0, "seed": False, "stages": {"준비": 4.0, "pytest": 100.0, "올리기": 3.0},
              "recent": [{"id": 1, "start": _t("10:00"), "end": _t("10:10"), "sec": 600.0},
                         {"id": 2, "start": _t("11:00"), "end": _t("11:05"), "sec": 300.0}]}
    ans = {"gate": {"name": "배치 게이트", "runs": [{"start": _t("10:05"), "finish": _t("10:30"), "ok": True}],
                    "running_since": None, "next": ""}}
    h = merge_lane.gate_html("x", {"gate": ["bin/esq-test"]}, normal, None, HOSTS, ans, NOW4,
                             normal_text="보통 6분 29초")
    assert "시한 56분 30초" in h and "bin/esq-test · hp(이 머신) · 시한 56분 30초" in h
    stl = h[h.index('<ul class="mq-stl">'):]
    assert "pytest" in stl and "1분 40초" in stl
    assert h.count('<i class="ov"') == 1 and h.count('<i class=""') == 1
    assert 'title="큐 1 · 12-04 10:00 · 10분 · 배치 게이트와 겹침"' in h
    assert "height:90.9%" in h
    assert "주황 막대는 배치 게이트와 겹친 게이트다: 큐 1." in h
    assert 'class="mq-bars-n"' in h and "보통 6분 29초</b>" in h
    assert "<b>머지 게이트</b>" in h and '<span class="num">보통 6분 29초</span>' in h
    h = merge_lane.gate_html("x", {"gate": ["bin/esq-test"]}, dict(normal, recent=[]), None, HOSTS, None, NOW4)
    assert "최근 머지 기록이 없다" in h
    h = merge_lane.gate_html("x", {"gate": ["bin/esq-test"]}, dict(normal, stages=None), None, HOSTS, None, NOW4)
    assert "단계 보통 기록 없음" in h
    run = _band(stages=[{"name": "pytest", "state": "run", "elapsed_sec": 113, "normal_sec": 100, "lane": False}],
                lanes=[{"name": "laptop-run", "state": "done", "took_sec": 140, "normal_sec": None, "lane": True}],
                elapsed_sec=273)
    h = merge_lane.gate_html("x", {"gate": ["bin/esq-test"]}, normal, run, HOSTS, None, NOW4,
                             normal_text="보통 6분 29초", pace="pytest 보통보다 13% 느림")
    assert '<span class="num">4분 33초째 / 보통 6분 29초</span>' in h
    assert "pytest — 도는 중" in h and '<span class="mq-slow">13% 느림</span>' in h
    assert "laptop-run(같이)" in h and "2분 20초" in h
    # 같이 도는 레인은 빠르기 표지를 안 단다 — 도는 단계(current) 하나 몫(점검기 실측: 레인에도 「n% 느림」이 붙었다)
    both = dict(run, lanes=[{"name": "laptop-run", "state": "run", "elapsed_sec": 42, "normal_sec": 140, "lane": True}])
    h = merge_lane.gate_html("x", {"gate": ["bin/esq-test"]}, normal, both, HOSTS, None, NOW4,
                             normal_text="보통 6분 29초", pace="pytest 보통보다 13% 느림")
    assert h.count('class="mq-slow"') == 1 and "laptop-run(같이) — 도는 중" in h


def _gate_ans(**over):
    runs = [{"start": f"2026-11-{20 + i:02d}T17:20:02", "finish": f"2026-11-{20 + i:02d}T18:00:00", "ok": True,
             "failed_lanes": []} for i in range(8)]
    runs.append({"start": "2026-12-04T11:20:02", "finish": "2026-12-04T12:00:36", "ok": True, "failed_lanes": []})
    g = {"name": "배치 게이트", "runs": runs, "running_since": None, "next": "2026-12-05T17:20:00",
         "last": {"start": "2026-12-04T11:20:02", "finish": "2026-12-04T12:00:36", "sec": 2434, "status": "pass",
                  "lanes": [{"key": "node-tools", "sec": 309, "status": "pass", "ref": True, "lock": False,
                             "neighbor": False},
                            {"key": "gradle-full-rest", "sec": 1240, "status": "pass", "ref": False, "lock": True,
                             "neighbor": False},
                            {"key": "it-vendor", "sec": 636, "status": "pass", "ref": False, "lock": False,
                             "neighbor": True}]}}
    g.update(over)
    return {"gate": g}


def test_batch_step_lanes_notes_and_strip():
    now = dt.datetime(2026, 12, 5, 9, 0)
    h = merge_lane.batch_html(_gate_ans(), now)
    assert "<b>배치 게이트 — push 전 시험</b>" in h
    assert '<span class="num">12-04(금) 11:20 통과 · 40분 34초</span>' in h
    assert h.index("gradle-full-rest") < h.index("it-vendor") < h.index("node-tools"), "초 내림"
    assert "gradle-full-rest — 머지 게이트와 겹쳐 머지 락을 못 잡음" in h
    assert "it-vendor — 머지 워커와 같은 때 돎" in h and "node-tools(참고)" in h
    strip = h[h.index('<div class="mq-runs">'):]
    assert strip.count('<span class="k-') == 8
    assert "다음 17:20" in h
    runs = _gate_ans()["gate"]["runs"]
    bad = runs[:-1] + [dict(runs[-1], ok=False, failed_lanes=["it-vendor"])]
    h = merge_lane.batch_html(_gate_ans(runs=bad), now)
    assert "k-fail" in h and "12-04(금) 11:20 실패 — it-vendor" in h
    h = merge_lane.batch_html(_gate_ans(runs=runs[:-1] + [dict(runs[-1], ok=None)]), now)
    assert ">remove<" in h and "판정 못 함" in h
    h = merge_lane.batch_html(_gate_ans(running_since="2026-12-05T06:20:00"), now)
    assert "06:20부터 도는 중" in h
    assert "다음 회차 없음" in merge_lane.batch_html(_gate_ans(next=""), now)
    assert merge_lane.batch_html(None, now) == "" and merge_lane.batch_html({"push": {}}, now) == ""
    # gate.last 가 마지막 회차와 다른 회차면 레인 목록·겹침 메모·초를 붙이지 않는다(리뷰 Minor 1)
    other = _gate_ans()
    other["gate"]["last"] = dict(other["gate"]["last"], start="2026-12-03T17:20:02")
    h = merge_lane.batch_html(other, now)
    assert "12-04(금) 11:20 통과<" in h and "40분 34초" not in h
    assert "머지 락을 못 잡음" not in h and "node-tools" not in h


def test_out_step_next_push_and_hooks():
    h = merge_lane.out_html("x", "batch", 3, "2026-12-07T07:00:00", [], NOW4)
    assert "<b>push</b>" in h and "다음 12-07(월) 07:00" in h and "push 대기 3" in h
    assert "스케줄 없음" in merge_lane.out_html("x", "batch", None, "", [], NOW4)
    assert "push 대기 세는 중" in merge_lane.out_html("x", "batch", None, "", [], NOW4)
    assert "push 대기 확인 못 함" in merge_lane.out_html("x", "batch", None, "", [], NOW4, "fetch 실패")
    hooks = [{"name": "공개 발행", "at": "2026-12-04T14:04:18", "ok": True}, {"name": "x", "at": None, "ok": None}]
    h = merge_lane.out_html("x", "direct", 0, "", hooks, NOW4)
    assert "<b>머지 뒤</b>" in h and "공개 발행" in h and "14:04 통과" in h and "아직 안 돎" in h
    assert merge_lane.out_html("x", "direct", 0, "", [], NOW4) == ""


def test_before_retry_parts():
    def text(h):
        return h[h.index('<p class="meta">') + len('<p class="meta">'):h.index("</p></div></li>")]
    band = {"rid": 7, "expect_end_hm": "15:06", "late_sec": None}
    h = merge_lane.before_html("EdgeSquare", halted=True, band=band, host="lg", pace="", merged_id=None,
                               in_base=False)
    assert text(h) == ("EdgeSquare 줄은 지금 정지 — 재시도해도 정지가 풀린 뒤(15:06쯤) 차례에 든다 · lg 에서 큐 7 가 "
                       "도는 중 — 보통 빠르기 · 같은 브랜치의 머지 기록 없음 — 빈 머지 커밋 걱정 없음")
    assert "<b>다시 돌리기 전에</b>" in h
    h = merge_lane.before_html("EdgeSquare", halted=True, band=dict(band, late_sec=60), host="lg", pace="",
                               merged_id=None)
    assert "풀린 뒤 차례에 든다" in text(h) and "— 보통보다 1분 늦음" in text(h)
    h = merge_lane.before_html("EdgeSquare", halted=False, band=band, host="lg", pace="pytest 보통보다 13% 느림",
                               merged_id=None)
    assert "— pytest 보통보다 13% 느림" in text(h)
    h = merge_lane.before_html("EdgeSquare", halted=False, band=None, host="", pace="", merged_id=12)
    assert text(h) == "같은 브랜치의 머지 기록 있음(큐 12) — 빈 머지 커밋 걱정"


def test_before_retry_says_no_worry_only_when_measured():
    """이슈 #20754 — 등록한 커밋이 이미 기준 브랜치에 있는데 「걱정 없음」이라고 말했다."""
    def said(**k):
        return merge_lane.before_html("x", halted=False, band=None, host="", pace="", merged_id=None, base="main", **k)
    assert "걱정 없음" in said(in_base=False)
    for k, want in (({"in_base": None}, "main 에 이미 들었는지 못 쟀다"),
                    ({"in_base": False, "tail": True}, "등록한 커밋은 이미 main 에 있다 — 재시도하면 그 뒤에 붙은 커밋만 들어간다"),
                    ({"in_base": True}, "브랜치의 내용이 이미 main 에 있다 — 빈 머지 커밋 걱정")):
        assert want in said(**k) and "걱정 없음" not in said(**k)


def test_hosts_of_pcrun_gate_names_the_pc(monkeypatch):
    import pcs
    monkeypatch.setattr(merge_lane.statusline_merge, "host_label", lambda n: "hp")
    monkeypatch.setattr(config, "dash_machine_names", lambda: {})
    monkeypatch.setattr(config, "MERGE_REPOS", {"a": {"remote": {"client": "bin/pc-run", "args": []},
                                                       "gate": ["bin/claude-test"]}})
    pcs.write_state(config.PCS_STATE_PATH, [{"name": "tw", "ssh": "local"}, {"name": "pc-b", "ssh": "u@h"}], 1)
    h = merge_lane.hosts_of("a")
    assert h["short"] == "pc-b" and h["fallback"] == "원격이 안 되면 hp 로컬 한 번"


def test_batch_step_says_the_wait_and_who_holds_the_pc():
    """기다림은 `running_since` 가 없어도 선다 — push 회차가 띄운 게이트에는 그 값이 없다(이슈 #20631)."""
    now = dt.datetime(2026, 12, 5, 9, 0)
    w = {"pc": "lg", "mins": 3, "holders": [{"issue_id": 20621, "repo": "watchdog", "kind": "claude-test"},
                                          {"issue_id": 20621, "repo": "watchdog", "kind": "precheck"},
                                          {"issue_id": None, "repo": "edge", "kind": "esq-test"}]}
    for since in (None, "2026-12-05T06:20:00"):
        ans = _gate_ans(running_since=since)
        h = merge_lane.batch_html(ans, now, w)
        assert '<span class="num">lg 자리 기다리는 중 · 3분</span>' in h and "k-run" in h
        assert '지금 lg 를 쓰는 실행: <a href="/issues/20621">#20621</a>, edge esq-test</p>' in h
        assert "쓰는 실행" not in merge_lane.batch_html(ans, now, dict(w, holders=[]))
        assert "기다리는 중" not in merge_lane.batch_html(ans, now)
    assert merge_lane.batch_html({"push": {}}, now, w) == ""


def test_batch_step_says_the_line_words():
    """줄이 켜지면 단계 값은 줄 표 배치 칸과 같은 글이다(이슈 #2669) — 한 PC 를 말할 수 없어 쓰는 실행 줄은 없다."""
    now = dt.datetime(2026, 12, 5, 9, 0)
    for since in (None, "2026-12-05T06:20:00"):
        h = merge_lane.batch_html(_gate_ans(running_since=since), now, said="줄 3·4번째")
        assert '<span class="num">줄 3·4번째</span>' in h and "k-run" in h and "쓰는 실행" not in h
    h = merge_lane.batch_html(_gate_ans(), now, said="못 읽음")
    assert '<span class="num">못 읽음</span>' in h and "k-run" not in h
