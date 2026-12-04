"""오늘 화면 내용 보강(이슈 #558 후속) — 카드 여섯 장.

라이브 시안을 본 사용자 판정이 "뭔가 더 보여야 할 것 같다" 였다. PC 는 1180px
부터만 두 칸인데 오른쪽 «관제» 칸에 카드가 둘뿐이라 아래 삼분의 일이 비었다.
여섯 장 전부 **관제소가 이미 들고 있는 값**이다 — 새 수집기도, 새 외부 연동도
없다.

**렌더 함수가 아니라 라우트를 지나가며 잰다**(`LiveConsole`) — 렌더를 직접
부르는 그물은 `do_GET` 의 분기를 한 줄도 안 지나서, 라우트가 인자를 빠뜨려도
초록이다.

**조용한 날과 실패한 날을 함께 잰다.** 실측(2026-09-14)의 정상 상태는 점검 5종
모두 정상 · 안 읽은 메일 0 · 위임 큐 0 · 노트북 슬롯 0 이다. 그 모양만 재면
빈 카드가 '고장' 처럼 보이는지 '일부러 비었는지' 를 그물이 못 가른다.
"""
import datetime as dt
import os
import re
import sys

import pytest

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다
import merge_queue  # noqa: E402
import recent  # noqa: E402
import today as today_mod  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402
from helpers import LiveConsole, fake_infra, mark_catalog_registered  # noqa: E402


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    # conftest 의 `_isolate_tracker_db` 가 이미 임시로 돌려 놓지만, 이 파일이
    # 무엇을 쓰는지 제 몸에서 말한다(test_today.py·test_recent.py 와 같은 관례).
    monkeypatch.setenv("WATCHDOG_TRACKER_DB", str(tmp_path / "t.db"))
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    c = tracker.connect()
    yield c
    c.close()


def _ago(hours):
    return (dt.datetime.now() - dt.timedelta(hours=hours)).strftime(
        "%Y-%m-%dT%H:%M:%S")


def _today_at(sec):
    """오늘 00:00:<sec>. **같은 달력일**에 행을 박아야 하는 그물이 쓴다 —
    `_ago` 는 굴러가는 시각이라 자정 근처에 행이 두 날로 갈라지고, 그러면
    그물이 잡느냐가 스위트를 돌린 시각에 매인다(머지 게이트는 밤에도 돈다 —
    conftest `_daytime_notify_clock` 이 같은 사고를 적는다)."""
    return dt.datetime.combine(dt.date.today(), dt.time(0, 0, sec)).strftime(
        "%Y-%m-%dT%H:%M:%S")


def _event(conn, kind, at, issue_id=None, detail=""):
    """`at` 을 골라 박는 이벤트 — **오래된 것부터** 박아라(`tracker.events` 의
    상한이 `id DESC` 라 라이브에선 id 순서가 곧 시각 순서다, test_recent.py)."""
    conn.execute("INSERT INTO session_event(at,kind,issue_id,bg_id,detail)"
                 " VALUES(?,?,?,'',?)", (at, kind, issue_id, detail))
    conn.commit()


def _merge(conn, issue_id, branch, at, state="merged", repo="edge"):
    conn.execute(
        "INSERT INTO merge_request(issue_id,repo,branch,base,green,state,"
        "detail,created,updated) VALUES(?,?,?,'develop','초록',?,'',?,?)",
        (issue_id, repo, branch, state, at, at))
    conn.commit()


def _snap(checks=(), hosts=(), age=0):
    """감시 스냅샷 한 장. 모양은 라이브 실측 그대로 — `ts` 는 초 단위 epoch."""
    import time
    return {"ts": time.time() - age, "checks": list(checks),
            "hosts": list(hosts)}


def _check(name, ok=True, severity="high", detail=""):
    return {"name": name, "ok": ok, "severity": severity,
            "detail": detail or f"{name} 정상", "recoveries": []}


def _host(label="사무실타워", addr="192.0.2.8", reachable=True,
          disk_pct=9, slots=()):
    return {"label": label, "role": "개발 본체", "addr": addr,
            "reachable": reachable, "disk_pct": disk_pct, "slots": list(slots)}


def _slot(slot=1, port=8181, alive=True, hung=False, worktree="/x/wt/feature"):
    return {"slot": slot, "port": port, "alive": alive, "hung": hung,
            "worktree": worktree}


def _at(html, mark, start=0):
    """`mark` 의 위치. **없으면 단언으로 떨어진다.**

    `str.index` 는 없을 때 ValueError 를 던져, 변이가 표식을 지우면 그물이
    단언에 닿기 전에 크래시로 빨개진다. 변이 판정은 AssertionError 만 잡은
    것으로 치므로(#568) 그런 그물은 아무것도 안 잡은 것으로 세어진다."""
    assert mark in html[start:], mark
    return html.index(mark, start)


# 실측 정상 상태(2026-09-14): 점검 5종 · 타워 3슬롯 · 노트북 0슬롯.
LIVE_CHECKS = (_check("ntfy", severity="urgent", detail="ntfy 정상"),
               _check("wg_tunnel", severity="urgent", detail="WG 정상"),
               _check("edgesquare_dev", detail="EdgeSquare 개발 정상"),
               _check("disk", detail="디스크 여유"),
               _check("backup_state", detail="백업 정상"))
LIVE_HOSTS = (_host(slots=(_slot(1, 8181), _slot(2, 8182), _slot(11, 8191))),
              _host("노트북", "192.0.2.9", disk_pct=30, slots=()))


# ── A. 점검 낱낱 + 호스트 디스크 ──────────────────────────────────────────

def test_every_check_is_named_even_when_healthy():
    """접어도 **어느 점검이 돌았는지**는 남아야 한다 — 이름이 사라지면 카드가
    "다섯 개 중 다섯 개" 라는 숫자만 남고 무엇이 돌았는지는 못 말한다."""
    html = today_mod.checks_card(_snap(LIVE_CHECKS, LIVE_HOSTS))
    for c in LIVE_CHECKS:
        assert c["name"] in html, c["name"]


def test_healthy_checks_fold_but_a_failure_never_does():
    """정상 다섯이 각각 이름·사유·배지를 단 행이면 멀쩡한 날에도 285px 다.
    정상은 한 줄로 접고 **틀어진 것만 펼친다** — 접힌 쪽에 실패를 숨기면
    그건 이 판이 내내 싸운 '조용한 실패' 다."""
    snap = _snap((_check("wg_tunnel", ok=False, severity="urgent",
                         detail="WG 서버 inactive"),
                  _check("ntfy", detail="ntfy 정상"),
                  _check("disk", detail="디스크 여유")), LIVE_HOSTS)
    html = today_mod.checks_card(snap)
    # 실패는 클릭 없이 보인다 — 이름도 사유도 그대로.
    assert "wg_tunnel" in html and "WG 서버 inactive" in html
    assert 'class="row bad"' in html
    # 정상은 이름만 남고 사유는 접힌다(높이를 먹던 자리).
    assert "ntfy" in html and "ntfy 정상" not in html
    assert "disk" in html and "디스크 여유" not in html
    # 펼쳐진 행은 실패 하나뿐이다. `row-main` 으로 센다 — `<div class="row`
    # 는 `rows`·`row-main`·`row-detail` 까지 걸려 수를 부풀린다(재 보고 고쳤다).
    assert html.count('class="row-main"') == 1


def test_check_count_comes_from_the_data_not_a_literal():
    """점검은 다섯이다 — 어딘가의 산문이 여섯이라 적어도 그건 틀린 값이다.
    수를 박으면 점검이 늘거나 줄 때 화면이 조용히 거짓말한다."""
    three = today_mod.checks_card(_snap(LIVE_CHECKS[:3], LIVE_HOSTS))
    five = today_mod.checks_card(_snap(LIVE_CHECKS, LIVE_HOSTS))
    # 맨숫자로 재면 안 된다 — 호스트 주소·포트·디스크 비율 같은 다른 숫자에 3 도 5 도 섞여서
    # 그 단언은 카드가 수를 아예 안 내도 통과한다(재 보고 고쳤다).
    assert "3종" in three and "5종" in five
    assert LIVE_CHECKS[4]["name"] not in three


def test_failing_check_is_marked_and_its_severity_reads():
    """색만으로 상태를 말하지 않는다(ui.py 머리말) — 실패는 글자로도 선다.
    긴급과 그 아래를 **낱말**로 가른다: 둘이 같은 문장이면 스냅샷이 가진
    severity 가 화면에서 통째로 사라진다."""
    urgent = today_mod.checks_card(_snap(
        (_check("wg_tunnel", ok=False, severity="urgent",
                detail="WG 서버 inactive"),), LIVE_HOSTS))
    high = today_mod.checks_card(_snap(
        (_check("disk", ok=False, severity="high", detail="디스크 임계 초과"),),
        LIVE_HOSTS))
    assert "긴급" in urgent and "긴급" not in high
    assert "실패" in urgent and "실패" in high
    assert 'class="row bad"' in urgent and 'class="row bad"' in high


def test_all_green_reads_at_a_glance_without_interaction():
    """정상이 기본 상태다 — 그때 카드가 사라지면 이 판이 고치려는 '빈 화면'
    이 그대로 남는다. 다만 다섯 줄을 세우지는 않는다: 판정은 알약 한 칸으로
    **접히지 않은 채** 읽히고, 펼쳐진 행은 없다."""
    html = today_mod.checks_card(_snap(LIVE_CHECKS, LIVE_HOSTS))
    assert "5종 모두 정상" in html
    assert html.count('class="row-main"') == 0
    assert "<details" not in html          # 눌러야 보이는 것이 아니다


def test_host_disk_and_unreachable_host_both_show():
    html = today_mod.checks_card(_snap(
        LIVE_CHECKS, (_host(disk_pct=9),
                      _host("노트북", "192.0.2.9", reachable=False,
                            disk_pct=None))))
    assert "사무실타워" in html and "9%" in html
    assert "노트북" in html and "도달 불가" in html


def test_disk_figures_survive_the_healthy_fold():
    """접기는 점검 사유를 줄이는 일이지 디스크 수치를 버리는 일이 아니다 —
    멀쩡한 날에 정확히 보고 싶은 두 수가 그것이다."""
    html = today_mod.checks_card(_snap(LIVE_CHECKS, LIVE_HOSTS))
    assert "9%" in html and "30%" in html


def test_stale_snapshot_card_uses_the_same_threshold_as_the_tile():
    """낡은 값은 '정상'이 아니라 '모름'이다 — 띠와 카드가 **같은 파일**을 보고
    다른 말을 하면 이 판이 내건 계약을 스스로 깬다(`_tile_checks` I1)."""
    fresh = today_mod.checks_card(_snap(LIVE_CHECKS, LIVE_HOSTS, age=10))
    stale = today_mod.checks_card(_snap(
        LIVE_CHECKS, LIVE_HOSTS, age=today_mod._SNAP_STALE_SEC + 60))
    assert "낡" not in fresh
    assert "낡" in stale


def _card_head(html):
    """카드 머리(제목과 알약)만 떼어 온다 — 본문 행의 낱말이 섞이면 알약을 못 잰다."""
    i = _at(html, 'class="card-head"')
    return html[i:html.index("</div>", i)]


def test_stale_checks_header_says_it_does_not_know():
    """보강 리뷰 I1 실측: 스냅샷이 `_SNAP_STALE_SEC + 3600` 초 낡고 점검 다섯이 다
    정상이면, 띠는 `모름 · 1시간 전` 인데 이 카드 머리 알약은 `5종 모두 정상` 이었다.
    낡음 줄 바로 옆에서 카드가 제 말을 뒤집은 것이다.

    낡으면 머리는 모른다고 말한다. 마지막으로 본 실패는 그대로 펼친다 —
    낡았다고 실패를 접으면 그건 또 다른 조용한 실패다."""
    old = today_mod._SNAP_STALE_SEC + 3600
    green = today_mod.checks_card(_snap(LIVE_CHECKS, LIVE_HOSTS, age=old))
    assert "모두 정상" not in green
    assert "모름" in _card_head(green)
    red = today_mod.checks_card(_snap(
        (_check("wg_tunnel", ok=False, severity="urgent",
                detail="WG 서버 inactive"),) + LIVE_CHECKS[2:],
        LIVE_HOSTS, age=old))
    assert "모름" in _card_head(red)
    assert 'class="row bad"' in red and "WG 서버 inactive" in red
    # ts 가 아예 없는 스냅샷도 낡은 것이다(`snapshot_checks` 의 나이 None).
    no_ts = {"checks": list(LIVE_CHECKS), "hosts": list(LIVE_HOSTS)}
    assert "모름" in _card_head(today_mod.checks_card(no_ts))


def test_checks_card_is_silent_without_a_snapshot():
    """스냅샷이 없으면 띠의 점검 칸이 이미 '모름'을 말한다 — 빈 카드를 하나
    더 세우면 소음이다."""
    assert today_mod.checks_card(None) == ""
    assert today_mod.checks_card({}) == ""


def test_snapshot_cards_fold_a_malformed_snapshot():
    """스냅샷은 다른 프로세스(`watch.py`)가 쓰는 파일이라 모양이 어긋날 수
    있다. 두 카드가 그걸 제 자리에서 안 접으면 첫 화면이 통째로 죽는다 —
    이 판이 카드를 늘리며 새로 연 도달면이다."""
    for bad in ({"checks": "엉망", "hosts": "엉망"},
                {"checks": [1, 2], "hosts": [3]},
                {"checks": [{}], "hosts": [{}]}):
        assert isinstance(today_mod.checks_card(bad), str)
        assert isinstance(today_mod.slots_card(bad), str)


def test_stale_healthy_fold_speaks_in_the_past():
    """낡은 스냅샷의 접힌 정상 줄은 과거 기준으로 말한다(사용자 판정, #568).
    슬롯 카드가 이미 `마지막 수집엔 … 없었다` 로 말하는데 점검 카드만 `정상 —`
    이면, 낡음 줄 바로 아래에서 지금 정상이라는 말로 읽힌다. 싱싱할 때 낱말은
    그대로다."""
    names = " · ".join(c["name"] for c in LIVE_CHECKS)
    fresh = today_mod.checks_card(_snap(LIVE_CHECKS, LIVE_HOSTS, age=10))
    stale = today_mod.checks_card(_snap(
        LIVE_CHECKS, LIVE_HOSTS, age=today_mod._SNAP_STALE_SEC + 3600))
    assert f"정상 — {names}" in fresh and "마지막 수집엔" not in fresh
    assert f"마지막 수집엔 정상 — {names}" in stale


def test_future_snapshot_ts_is_not_fresh():
    """`ts` 가 지금보다 뒤인 스냅샷(시계 역행)은 낡은 것이다 — 나이가 음수라
    문턱 비교(`age > 문턱`)만 거치면 싱싱한 쪽으로 떨어진다. 슬롯 카드는
    `_snap_age` 로, 띠와 점검 카드는 `snapshot_checks` 로 나이를 받으니 세
    자리를 다 잰다 — 한 곳이 나이를 따로 셈하면 그 자리만 초록이 된다."""
    import time
    snap = {"ts": time.time() + 3600, "checks": list(LIVE_CHECKS),
            "hosts": [_host(slots=(_slot(11, 8191),))]}
    slots = today_mod.slots_card(snap)
    assert "응답(낡음)" in slots and 'class="pill ok"' not in slots
    assert "낡음 —" in slots
    assert "모름" in _card_head(today_mod.checks_card(snap))
    tile = today_mod._tile_checks(snap)
    assert "모름" in tile and "모두 정상" not in tile


# ── B. 구동 중 슬롯 ───────────────────────────────────────────────────────

def test_slot_card_lists_running_slots_per_host():
    html = today_mod.slots_card(_snap(LIVE_CHECKS, LIVE_HOSTS))
    assert "사무실타워" in html
    for port in ("8181", "8182", "8191"):
        assert port in html, port
    assert "feature" in html                    # 워크트리 이름


def test_hung_slot_is_visually_distinct():
    """포트 무응답(hung)은 초록 옆에 같은 얼굴로 서면 안 된다."""
    html = today_mod.slots_card(_snap(
        LIVE_CHECKS, (_host(slots=(_slot(1, 8181),
                                   _slot(2, 8182, alive=False, hung=True))),)))
    assert 'class="row bad"' in html
    assert "멈춤" in html


def test_slot_card_says_so_when_nothing_runs():
    """노트북은 실측에서 슬롯 0이다 — 빈 칸이 '고장' 으로 읽히면 안 된다."""
    html = today_mod.slots_card(_snap(LIVE_CHECKS, (_host(slots=()),)))
    assert html and "없다" in html


def test_slot_card_carries_no_kill_links():
    """종료는 hard op 라 확인 화면을 거친다 — 첫 화면에 둘 것이 아니다
    (`console._slot_line` 을 그대로 쓰지 않은 이유)."""
    html = today_mod.slots_card(_snap(LIVE_CHECKS, LIVE_HOSTS))
    assert "slot-down" not in html and "/confirm" not in html


def test_slot_card_is_silent_without_hosts():
    assert today_mod.slots_card(None) == ""
    assert today_mod.slots_card(_snap(LIVE_CHECKS, ())) == ""


def _stale_para(html):
    """`낡음 —` 으로 시작하는 문단 하나."""
    i = _at(html, "낡음 —")
    return html[html.rindex("<p", 0, i):html.index("</p>", i)]


def test_stale_slot_card_does_not_stand_a_dead_jvm_in_green():
    """보강 리뷰 I1 의 입력 그대로다. 스냅샷이 `_SNAP_STALE_SEC + 3600` 초 낡았고
    타워 슬롯 11 이 응답 중이었다. 종전 카드는 나이를 아예 안 읽어서, 감시
    타이머가 죽은 날 한 시간 전에 죽었을지 모를 JVM 을 초록 `응답` 으로 세웠다.
    같은 화면의 띠는 `모름` 이라 말하는데.

    마지막으로 본 슬롯은 남기되 초록은 없다. 낡음 줄은 점검 카드와 **같은 문장**
    이다 — 두 카드가 같은 스냅샷을 보므로 말이 갈리면 안 된다."""
    old = today_mod._SNAP_STALE_SEC + 3600
    hosts = (_host(slots=(_slot(11, 8191),)),)
    for snap in (_snap(LIVE_CHECKS, hosts, age=old),
                 {"checks": list(LIVE_CHECKS), "hosts": list(hosts)}):
        html = today_mod.slots_card(snap)
        assert "8191" in html
        assert 'class="pill ok"' not in html
        assert "응답(낡음)" in html
        assert _stale_para(html) == _stale_para(today_mod.checks_card(snap))
    assert "1시간 전" in today_mod.slots_card(_snap(LIVE_CHECKS, hosts, age=old))


def test_stale_snapshot_never_says_there_are_no_slots():
    """낡은 스냅샷에 슬롯이 없었다는 것은 지금 없다는 뜻이 아니다. 한 시간 전
    기록으로 '없다' 를 단언하면 초록 `응답` 과 방향만 다른 같은 거짓말이다."""
    html = today_mod.slots_card(_snap(LIVE_CHECKS, (_host(slots=()),),
                                      age=today_mod._SNAP_STALE_SEC + 3600))
    assert "없다" not in html
    assert "낡음" in html and "없었다" in html


def test_unreachable_host_is_not_reported_as_no_slots():
    """수집기는 도달 불가 머신에 `slots: []` 를 싣는다(`collectors.collect_infra`).
    종전 카드는 그걸 슬롯 0 으로 세어, 타워가 끊긴 날 "구동 중인 슬롯이 없다" 고
    말했다. 같은 화면 점검 카드 꼬리는 "사무실타워 도달 불가" 라 말하는데
    (보강 리뷰 I2). 못 물어본 머신은 '없다'가 아니다 — push 카드의 `확인 못 함`
    과 같은 계약이다.

    노트북만 닿고 슬롯이 없는 날과, 타워 하나뿐인 날을 둘 다 잰다."""
    tower_down = _host(reachable=False, disk_pct=None, slots=())
    laptop_idle = _host("노트북", "192.0.2.9", disk_pct=30, slots=())
    for hosts in ((tower_down, laptop_idle), (tower_down,)):
        html = today_mod.slots_card(_snap(LIVE_CHECKS, hosts))
        who = [h["label"] for h in hosts]
        assert "없다" not in html, who
        assert "확인 못 함" in html, who
        # 표식은 그 머신 소제목 **아래** 선다 — 어느 대를 못 물어봤는지가 답의 절반이다.
        assert _at(html, "사무실타워") < _at(html, "확인 못 함"), who
    # 닿은 머신의 슬롯은 도달 불가 머신 옆에서도 그대로 선다.
    html = today_mod.slots_card(_snap(LIVE_CHECKS, (
        tower_down, _host("노트북", "192.0.2.9", slots=(_slot(3, 8183),)))))
    assert "확인 못 함" in html and "8183" in html


def test_stale_and_unreachable_both_show():
    """낡음과 도달 불가는 '모름' 의 서로 다른 이유다. 한쪽이 다른 쪽을 덮으면
    사람이 볼 곳을 잘못 짚는다(감시 타이머인지, 그 머신인지)."""
    html = today_mod.slots_card(_snap(
        LIVE_CHECKS, (_host(reachable=False, disk_pct=None, slots=()),),
        age=today_mod._SNAP_STALE_SEC + 3600))
    assert "낡음" in html and "확인 못 함" in html
    assert "없다" not in html and "없었다" not in html


# 슬롯을 확인하지 못한 머신의 행 — 도달 불가 행과 같은 모양에 이름만 다르다.
UNREAD_ROW = ('<div class="row-name">읽지 못함</div>'
              '<div class="row-detail">어떤 슬롯이 도는지 모른다</div>'
              '</div><span class="pill idle">확인 못 함</span>')


def _hosts_snap(hosts, age=0):
    """`hosts` 를 모양 그대로 싣는 스냅샷 — `_snap` 은 `list(hosts)` 를 거친다."""
    snap = _snap(LIVE_CHECKS, (), age=age)
    snap["hosts"] = hosts
    return snap


def test_malformed_host_is_shown_unreadable_not_dropped():
    """dict 가 아닌 머신 항목은 **빼지 않고** `?` 의 「읽지 못함」 으로 선다(#568).
    `_check_items` 와 같은 규칙이다. 종전엔 `_snap_list` 가 조용히 빼서, 노트북만
    남은 스냅샷이 점검 꼬리엔 멀쩡한 디스크 수치만, 슬롯 카드엔 「구동 중인
    슬롯이 없다」 를 세웠다 — 읽지 못한 머신에서 슬롯이 돌고 있었을지 모르는데.

    그 항목뿐인 스냅샷도 잰다 — 종전 슬롯 카드는 아예 말이 없었다."""
    laptop = _host("노트북", "192.0.2.9", disk_pct=30, slots=())
    snap = _hosts_snap([1, laptop])
    tail = today_mod.checks_card(snap)
    assert "? 읽지 못함 · 노트북 디스크 30%" in tail
    for hosts in ([1, laptop], ["엉망"]):
        html = today_mod.slots_card(_hosts_snap(hosts))
        assert "없다" not in html, hosts
        k = _at(html, '<p class="meta daysep">?</p>')
        assert UNREAD_ROW in html[k:], hosts
    # 목록이 아닌 `hosts` 는 머신이 없는 스냅샷과 같다 — 말이 없고 「없다」 도 없다.
    assert today_mod.slots_card(_hosts_snap("엉망")) == ""


def test_unreadable_slots_are_not_reported_as_no_slots():
    """닿은 머신의 `slots` 를 읽지 못하면 그 머신은 「없다」 가 아니라 「읽지
    못함」 이다(#568). 종전엔 dict 가 아닌 원소를 조용히 빼서 `slots: [1]` 이
    「구동 중인 슬롯이 없다」 가 됐고, 목록이 아닌 `slots` 도 같았다.

    읽은 슬롯은 그대로 서고 「읽지 못함」 은 그 **뒤**, 같은 머신 소제목 아래다.
    `slots` 키가 아예 없는 머신은 슬롯 0 이다(수집기가 싣지 않은 것은 없는 것).
    낡은 스냅샷에서도 「없었다」 로 바뀌지 않는다."""
    for bad in ([1], "엉망", None, {"slot": 11}):
        tower = _host()
        tower["slots"] = bad
        html = today_mod.slots_card(_hosts_snap([tower]))
        assert "없다" not in html, bad
        assert _at(html, "사무실타워") < _at(html, UNREAD_ROW), bad
    tower = _host()
    tower["slots"] = [_slot(11, 8191), 1]
    html = today_mod.slots_card(_hosts_snap([tower]))
    assert _at(html, "사무실타워") < _at(html, "슬롯 11:8191") < _at(html, UNREAD_ROW)
    assert "없다" not in html
    stale = today_mod.slots_card(_hosts_snap(
        [dict(_host(), slots=[1])], age=today_mod._SNAP_STALE_SEC + 3600))
    assert "낡음 —" in stale and UNREAD_ROW in stale
    assert "없다" not in stale and "없었다" not in stale
    bare = _host()
    del bare["slots"]
    assert "구동 중인 슬롯이 없다." in today_mod.slots_card(_hosts_snap([bare]))


def test_hung_slot_in_a_stale_snapshot_stands_under_the_stale_line():
    """낡은 스냅샷의 멈춘 슬롯은 **마지막으로 본 모양 그대로** 선다(`_slot_row`
    머리말) — 낡았다고 실패를 접으면 조용한 실패다. 대신 낡음 줄 **아래**
    서야 한다. 줄이 행 뒤로 가면 `멈춤` 이 지금의 판정처럼 먼저 읽힌다.
    같은 스냅샷의 응답하던 슬롯은 초록이 아니라 `응답(낡음)` 이다."""
    hosts = (_host(slots=(_slot(1, 8181),
                          _slot(2, 8182, alive=False, hung=True))),)
    html = today_mod.slots_card(_snap(LIVE_CHECKS, hosts,
                                      age=today_mod._SNAP_STALE_SEC + 3600))
    k = _at(html, "슬롯 2:8182")
    # 멈춘 슬롯의 행이 bad 이고 그 행이 멈춤을 든다.
    assert (html.rfind('<div class="row bad">', 0, k)
            > html.rfind('<div class="row">', 0, k))
    assert "멈춤(JVM 생존)" in html[k:] and "멈춤" not in html[:k]
    assert _at(html, _stale_para(html)) < _at(html, "슬롯 1:8181") < k
    assert "응답(낡음)" in html and 'class="pill ok"' not in html
    # 싱싱하면 같은 모양에 낡음 줄만 없다 — 위 단언이 낡음 갈래를 잰다는 증거.
    fresh = today_mod.slots_card(_snap(LIVE_CHECKS, hosts))
    assert "낡음" not in fresh and "멈춤(JVM 생존)" in fresh


# ── 낡음 문턱은 띠와 두 카드가 한 값으로 쓴다 ─────────────────────────────

def test_stale_boundary_is_one_value_for_the_tile_and_both_cards(monkeypatch):
    """문턱 정각(`_SNAP_STALE_SEC`)은 싱싱하고 1초 뒤는 낡았다. 띠의 점검 칸과 두
    카드가 **같은 초에서** 갈라져야 한다(보강 리뷰 I1). 한 곳만 `>=` 로 갈리면
    그 1초 동안 같은 화면이 두 말을 한다.

    문턱 값 자체는 `test_today.py` 가 타이머 파일에 묶어 둔다. 여기서 재는 것은
    문턱에 닿았을 때 세 자리가 같은 쪽으로 떨어지느냐다.

    시계를 정수 초로 멈춘다. 굴러가는 시각이면 스냅샷을 짓고 그리는 사이에 초가
    넘어가 문턱이 흔들리고, 소수 시각이면 `now - (now - 600)` 이 599.99… 로
    떨어져 `int()` 가 한 칸 내린다."""
    import types
    now = 1_800_000_000
    monkeypatch.setattr(today_mod, "time",
                        types.SimpleNamespace(time=lambda: now))
    edge = today_mod._SNAP_STALE_SEC

    def views(age):
        snap = {"ts": now - age, "checks": list(LIVE_CHECKS),
                "hosts": [_host(slots=(_slot(11, 8191),))]}
        return (today_mod._tile_checks(snap), today_mod.checks_card(snap),
                today_mod.slots_card(snap))

    tile, checks, slots = views(edge)
    assert "모두 정상" in tile and "모름" not in tile
    assert "낡음" not in checks and "5종 모두 정상" in _card_head(checks)
    assert "낡음" not in slots and 'class="pill ok"' in slots

    tile, checks, slots = views(edge + 1)
    assert "모름" in tile and "모두 정상" not in tile
    assert "낡음" in checks and "모름" in _card_head(checks)
    assert "낡음" in slots and 'class="pill ok"' not in slots


# ── C. 배치 잡 ────────────────────────────────────────────────────────────

def _job(conn, key, name, ok=None, at="09:00", enabled=True):
    jid = tracker.batch_job_create(conn, key, key, name)
    tracker.batch_sched_add(conn, jid, "*", at)
    if not enabled:
        tracker.batch_set_enabled(conn, jid, False)
    if ok is not None:
        tracker.batch_mark_run(conn, jid, None, "slot", ok, detail="결과")
    return jid


def test_batch_last_runs_keeps_only_the_latest_row_per_job(conn):
    jid = _job(conn, "wr", "주간보고")
    tracker.batch_mark_run(conn, jid, None, "s1", True, detail="첫 회")
    tracker.batch_mark_run(conn, jid, None, "s2", False, detail="마지막 회")
    got = tracker.batch_last_runs(conn)
    assert set(got) == {jid}
    assert got[jid]["ok"] == 0 and got[jid]["detail"] == "마지막 회"


def test_batch_last_runs_is_one_query_regardless_of_job_count(conn):
    """잡마다 `batch_runs` 를 도는 것(라이브 14잡 = 14질의)을 막는 그물.
    이 단언이 없으면 '한 번에 모은다'는 계약이 조용히 되돌려진다."""
    for i in range(6):
        _job(conn, f"j{i}", f"잡{i}", ok=(i % 2 == 0))
    seen = []
    conn.set_trace_callback(seen.append)
    try:
        tracker.batch_last_runs(conn)
    finally:
        conn.set_trace_callback(None)
    assert len([s for s in seen if "batch_run" in s]) == 1, seen


def test_batch_card_counts_enabled_and_failed_last_run(conn):
    mark_catalog_registered(conn)
    _job(conn, "wr", "주간보고", ok=True)
    _job(conn, "push", "EdgeSquare 배치 push", ok=False)
    _job(conn, "old", "꺼진 잡", ok=True, enabled=False)
    html = today_mod.batch_card(conn)
    assert "2/3" in html                         # 켜짐 2, 전체 3
    assert "EdgeSquare 배치 push" in html         # 마지막 실행이 실패한 잡
    assert 'href="/batch"' in html


def test_batch_card_names_what_runs_next(conn):
    mark_catalog_registered(conn)
    _job(conn, "wr", "주간보고", at="23:50")
    html = today_mod.batch_card(conn)
    assert "23:50" in html and "주간보고" in html


def test_batch_card_does_not_write(conn):
    """**`batch.render_page` 를 부르면 안 된다** — 그 함수는 렌더 도중
    `ensure_catalog_seed`·`ensure_catalog_jobs` 로 표를 **쓴다**. 첫 화면이
    조회만으로 잡을 심으면, 화면을 연 것만으로 배치 카탈로그가 자란다.

    **여기서는 `mark_catalog_registered` 를 부르면 안 된다.** 그 표식이 곧
    `ensure_catalog_jobs` 를 무동작으로 만드는 스위치라, 걸어 두면 카드가
    그 함수를 실제로 불러도 표가 안 변해 이 그물이 통과한다 — 변이를 심어
    보고서야 드러났다(다른 배치 테스트는 잡 수를 세므로 그 표식이 맞다).
    등록 안 된 DB 라야 '심으면 표가 자란다' 가 참이 된다."""
    _job(conn, "wr", "주간보고", ok=True)
    before = [dict(r) for r in conn.execute("SELECT * FROM batch_job")]
    today_mod.batch_card(conn)
    after = [dict(r) for r in conn.execute("SELECT * FROM batch_job")]
    assert before == after
    assert len(after) == 1


def test_batch_card_is_silent_without_jobs(conn):
    assert today_mod.batch_card(conn) == ""


# ── D. push 대기(fragment) ────────────────────────────────────────────────

def test_home_does_not_probe_push_synchronously(conn, monkeypatch):
    """캐시 미적중이면 `push_pending` 은 `git fetch origin`(상한 60초)을 친다.
    첫 화면이 그걸 동기로 타면 화면 한 장이 1분을 문다 — 그래서 fragment 다.

    **던지는 대역으로 재지 않고 부른 흔적을 센다.** 카드마다 `except Exception`
    으로 제 실패를 접으므로, 대역이 던진 예외는 그 카드의 alert 한 장이 되고
    화면은 초록으로 뜬다 — 호출이 일어나도 테스트가 모른다."""
    calls = []
    monkeypatch.setattr(merge_queue, "push_pending",
                        lambda *a, **kw: calls.append(("push_pending", a)))
    monkeypatch.setattr(merge_queue, "push_pending_cached",
                        lambda *a, **kw: calls.append(("cached", a)) or (0, ""))
    html = today_mod.render_today_page("TOK")
    assert calls == []
    assert 'data-frag="/fragment/today-push"' in html


def test_push_fragment_lists_pending_per_repo(monkeypatch):
    monkeypatch.setattr(merge_queue, "push_repos", lambda: ["edge", "claude"])
    monkeypatch.setattr(merge_queue, "push_pending_cached",
                        lambda repo: ({"edge": 35, "claude": 107}[repo], ""))
    html = today_mod.render_push_fragment()
    assert "35" in html and "107" in html
    assert "EdgeSquare" in html and "claude-home" in html
    assert 'href="/merge"' in html


def test_push_fragment_is_empty_when_nothing_pending(monkeypatch):
    """FRAG_JS 의 계약 — 빈 응답은 카드를 **지운다**. 밀 것이 없는 날
    "0건" 카드가 서 있으면 그게 이 판이 없애려는 소음이다."""
    monkeypatch.setattr(merge_queue, "push_repos", lambda: ["edge", "claude"])
    monkeypatch.setattr(merge_queue, "push_pending_cached",
                        lambda repo: (0, ""))
    assert today_mod.render_push_fragment() == ""


def test_push_fragment_confesses_a_failed_probe(monkeypatch):
    """못 물어본 것은 '없다'가 아니다 — fetch 가 죽은 날 카드가 조용히
    사라지면 밀 커밋이 쌓인 사실이 첫 화면에서 통째로 증발한다."""
    monkeypatch.setattr(merge_queue, "push_repos", lambda: ["edge"])
    monkeypatch.setattr(merge_queue, "push_pending_cached",
                        lambda repo: (None, "fetch 실패: 원격 무응답"))
    html = today_mod.render_push_fragment()
    assert html and "확인 못 함" in html


def test_push_fragment_survives_a_dead_repo_registry(monkeypatch):
    monkeypatch.setattr(merge_queue, "push_repos", lambda: [])
    assert today_mod.render_push_fragment() == ""


def test_live_push_fragment_route_serves_the_card(monkeypatch):
    """라우트를 지나가며 잰다 — 등록을 잊으면 404 다."""
    monkeypatch.setattr(merge_queue, "push_repos", lambda: ["edge"])
    monkeypatch.setattr(merge_queue, "push_pending_cached",
                        lambda repo: (35, ""))
    with LiveConsole() as c:
        code, body = c.get("/fragment/today-push")
    assert code == 200 and "35" in body


def test_live_push_fragment_route_returns_empty_when_quiet(monkeypatch):
    monkeypatch.setattr(merge_queue, "push_repos", lambda: ["edge"])
    monkeypatch.setattr(merge_queue, "push_pending_cached",
                        lambda repo: (0, ""))
    with LiveConsole() as c:
        code, body = c.get("/fragment/today-push")
    assert code == 200 and body.strip() == ""


# ── E. 최근 처리 — 이슈 하나가 한 줄 ─────────────────────────────────────

def test_recent_card_shows_five_distinct_issues(conn):
    for i in range(7):
        iid = tracker.create(conn, f"일감 {i}", size="M")
        _event(conn, "close", _ago(7 - i), iid)
    html = today_mod.recent_card(conn)
    assert html.count('<div class="row"') == 5
    assert "일감 6" in html and "일감 0" not in html
    assert 'href="/recent"' in html


def test_recent_card_folds_activities_into_one_line_per_issue(conn):
    """라이브에서 다섯 줄을 이슈 **둘**이 먹었다(#555 두 줄 · #550 세 줄) —
    닫힘·머지·리포트가 각각 제 행이라 그랬다. 이제 이슈 하나가 한 줄이라
    다섯 줄이면 서로 다른 이슈 다섯이 보인다."""
    ids = [tracker.create(conn, f"일감 {i}", size="M") for i in range(7)]
    for i, iid in enumerate(ids):           # 오래된 것부터(append-only 전제)
        _event(conn, "close", _ago(7 - i), iid)
        _event(conn, "report", _ago(7 - i - 0.5), iid)
    html = today_mod.recent_card(conn)
    assert html.count('<div class="row"') == 5      # 행 14 인데 줄은 다섯
    for i in (6, 5, 4, 3, 2):
        assert f"일감 {i}" in html, i
    assert "일감 1" not in html and "일감 0" not in html


def test_fold_gathers_every_activity_of_one_issue(conn):
    """묶음은 그 이슈의 갈래를 다 들고, 순서는 **가장 최근 활동** 순이다."""
    a = tracker.create(conn, "세 갈래", size="M")
    b = tracker.create(conn, "한 갈래", size="M")
    _event(conn, "close", _ago(5), a)
    _event(conn, "report", _ago(4), a)
    _event(conn, "close", _ago(2), b)
    _merge(conn, a, "feature/x", _ago(3))
    folded = recent.fold_by_issue(recent._rows(conn, recent.since_iso(7), 500))
    assert [g["issue_id"] for g in folded] == [b, a]
    by = {g["issue_id"]: g for g in folded}
    # 선언 순(닫힘·리포트·머지)으로 고정한다 — 줄마다 같은 자리에 같은 낱말이
    # 서야 다섯 줄이 눈으로 비교된다.
    assert by[a]["kinds"] == ["close", "report", "merge"]
    assert by[b]["kinds"] == ["close"]


def test_folded_line_shows_which_activities_happened(conn):
    a = tracker.create(conn, "세 갈래", size="M")
    _event(conn, "close", _ago(5), a)
    _event(conn, "report", _ago(4), a)
    _merge(conn, a, "feature/x", _ago(3))
    html = today_mod.recent_card(conn)
    assert html.count('<div class="row"') == 1      # 한 줄로 접혔다
    # **줄 안에서** 찾는다 — 카드 꼬리 문장("닫힘·리포트·머지를 묶었다")이 같은
    # 낱말을 들고 있어, 카드 통째로 재면 줄의 표식을 지워도 통과한다.
    i = _at(html, '<div class="rows">')
    line = html[i:_at(html, '<p class="meta">', i)]
    for word in ("닫힘", "리포트", "머지"):
        assert word in line, word


def test_rows_without_an_issue_are_not_folded_together(conn):
    """`issue_id` 가 None 인 행을 한 키로 묶으면 서로 무관한 N 건이 조용히 한
    줄이 된다 — 오늘 화면 「최근 끝남」이 빈 `bg_id` 로 낸 적 있는 사고다
    (`render_sessions_fragment` 재리뷰 Imp 3)."""
    _event(conn, "close", _ago(5), None)
    _event(conn, "close", _ago(4), None)
    _event(conn, "report", _ago(3), None)
    folded = recent.fold_by_issue(recent._rows(conn, recent.since_iso(7), 500))
    assert len(folded) == 3


def test_overflow_marker_counts_issues_not_rows(conn):
    """넘침 표식은 이제 **이슈** 기준이다. 행으로 세면 한 이슈가 여섯 행을 낸
    날 '더 있다'가 거짓이 된다 — 다섯 줄 안에 그 이슈가 이미 다 들어 있다."""
    a = tracker.create(conn, "혼자 여섯 번", size="M")
    for h in (9, 8, 7):
        _event(conn, "close", _ago(h), a)
        _event(conn, "report", _ago(h - 0.5), a)
    html = today_mod.recent_card(conn)
    assert "이슈 1" in html                  # 행 6 · 이슈 1
    assert "1+" not in html                  # 더 있는 척하지 않는다


def test_overflow_marker_says_more_issues(conn):
    for i in range(7):
        iid = tracker.create(conn, f"일감 {i}", size="M")
        _event(conn, "close", _ago(7 - i), iid)
    assert "이슈 5+" in today_mod.recent_card(conn)


def test_recent_card_reuses_the_recent_module_rules(conn):
    """삭제된 이슈엔 앵커를 안 건다 — `/recent` 와 **같은 규칙**이라야 한다
    (같은 사실을 두 벌로 적으면 갈리는 날 어느 쪽이 참인지 모른다)."""
    _event(conn, "close", _ago(1), 4242)        # 없는 이슈
    html = today_mod.recent_card(conn)
    assert 'href="/issues/4242"' not in html
    assert "4242(삭제됨)" in html


def test_recent_card_escapes_titles_and_details(conn):
    """접힌 줄의 이슈 제목과 사유는 사람이 적은 글자다 — escape 가 방어선이다.
    `folded_row_html` 은 `/recent` 의 행 부품을 나눠 쓰지만 제 자리에서 사유를
    다시 조립하므로, 한쪽 그물로 다른 쪽을 대신 못 잰다."""
    iid = tracker.create(conn, "<script>x</script> & 제목", size="M")
    _event(conn, "close", _ago(1), iid, detail="<b>굵게</b> & 사유")
    html = today_mod.recent_card(conn)
    assert "<script>" not in html and "<b>" not in html
    assert "&lt;script&gt;x&lt;/script&gt; &amp; 제목" in html
    assert "&lt;b&gt;굵게&lt;/b&gt; &amp; 사유" in html


def test_recent_card_counts_merges_too(conn):
    iid = tracker.create(conn, "머지된 일", size="M")
    _merge(conn, iid, "feature/x", _ago(2))
    html = today_mod.recent_card(conn)
    assert "feature/x" in html


def test_recent_card_empty_day_looks_deliberate(conn):
    html = today_mod.recent_card(conn)
    assert html and "없다" in html


# ── F. 일별 처리 막대 ─────────────────────────────────────────────────────

def test_closed_daily_buckets_seven_days_including_empty_ones(conn):
    iid = tracker.create(conn, "일감", size="M")
    # `_ago(1)` 이면 00~01시에 돌 때 어제 칸으로 떨어져 "오늘 1건" 이 깨진다.
    _event(conn, "close", _today_at(1), iid)
    got = tracker.closed_daily(conn, days=7)
    assert len(got) == 7
    assert [d for d, _n in got] == sorted(d for d, _n in got)   # 오래된 것부터
    assert got[-1][1] == 1                                      # 오늘 1건
    assert sum(n for _d, n in got[:-1]) == 0                    # 나머지는 0


def test_both_cards_read_the_same_events_and_differ_only_in_unit(conn):
    """막대와 「최근 처리」는 **같은 사건 정의**를 읽고 단위만 다르다.

    정의 하나: `session_event.kind IN ('close','report')` + `merge_request.
    state='merged'`. 막대는 그 **행**을 세고, 카드는 그 행을 **이슈**로 묶는다.

    카드를 이슈 단위로 접은 뒤(사용자 판정) 두 수가 갈라졌다 — 그래서 "둘이
    같은 수" 를 재던 종전 단언은 더 이상 참이 아니다. 대신 **갈라져도 되는
    것과 안 되는 것**을 가른다: 세는 대상(정의)은 하나여야 하고, 접기는
    표현 단위만 바꿔야 한다. 정의가 갈리면 같은 화면 한 장이 서로 다른
    '처리' 를 말하고, 접기가 대상까지 바꾸면 막대가 조용히 낮아진다."""
    a = tracker.create(conn, "세 번 일어난 일", size="M")
    b = tracker.create(conn, "한 번 일어난 일", size="M")
    # **한 달력일 안에** 박는다. 굴러가는 시각으로 박으면 자정 근처에 한
    # 이슈의 행이 두 날로 갈라져, "막대가 이슈를 센다" 변이가 새벽 세 시엔
    # 통과한다 — 돌리는 시각이 그물을 정하면 그물이 아니다(재 보고 고쳤다).
    _event(conn, "close", _today_at(1), a)
    _event(conn, "report", _today_at(2), a)
    _event(conn, "launch", _today_at(3), a)     # 시작은 처리가 아니다
    _event(conn, "reopen", _today_at(4), a)     # 되돌림도 아니다
    _event(conn, "close", _today_at(5), b)
    _merge(conn, a, "feature/y", _today_at(6))
    _merge(conn, a, "feature/z", _today_at(7), state="failed")   # 착지 안 함
    rows = recent._rows(conn, recent.since_iso(7), 500)
    folded = recent.fold_by_issue(rows)
    days = tracker.closed_daily(conn, days=7)
    # ① 정의는 하나 — 막대 합이 곧 처리 행 수다(시작·되돌림·실패 머지는 밖).
    assert sum(n for _d, n in days) == len(rows) == 4
    # ② 접기는 **단위만** 바꾼다 — 행 4 가 이슈 2 가 되고, 그 둘이 전부다.
    assert len(folded) == 2
    assert {g["issue_id"] for g in folded} == {a, b}
    # ③ 접힌 줄이 제 이슈의 갈래를 하나도 안 흘린다(합치면 다시 행 4).
    by = {g["issue_id"]: g["kinds"] for g in folded}
    assert set(by[a]) == {"close", "report", "merge"} and set(by[b]) == {"close"}


def test_the_two_cards_say_which_unit_they_count(conn):
    """5 와 53 이 같은 종류의 수로 읽히면 안 된다 — 접기 뒤 둘은 다른 단위다."""
    a = tracker.create(conn, "일감", size="M")
    _event(conn, "close", _ago(5), a)
    _event(conn, "report", _ago(4), a)
    card = today_mod.recent_card(conn)
    bars = today_mod.closed_bars_card(conn)
    assert "이슈 1" in card                      # 알약이 단위를 말한다
    assert "처리 행을 센다" in bars              # 막대는 행이라고 실토한다


def test_closed_daily_window_does_not_reach_past_the_bars(conn):
    """창 밖(8일 전)은 세지 않는다 — 막대가 일곱 칸인데 여덟째 날을 어딘가에
    더하면 '오늘 몇 건' 이 틀린다."""
    iid = tracker.create(conn, "일감", size="M")
    _event(conn, "close", _ago(24 * 9), iid)
    assert sum(n for _d, n in tracker.closed_daily(conn, days=7)) == 0


def test_bars_card_draws_one_bar_per_day(conn):
    iid = tracker.create(conn, "일감", size="M")
    _event(conn, "close", _ago(1), iid)
    html = today_mod.closed_bars_card(conn)
    bars = html[_at(html, 'class="cbars"'):_at(html, 'class="xlab"')]
    assert bars.count("<span") == 7


def test_bars_card_on_a_zero_day_says_so(conn):
    """오늘이 0 인 날에도 창에 처리가 있으면 막대 자리는 서고, 0 은 알약(「오늘
    0건」)이 말한다 — 축 세 칸은 날짜로 통일됐다(같은 종류로 읽히게).

    **창 전체가 0 이면 카드를 안 그린다**(#760 G1-27) — 바로 위 「최근 처리」가 같은
    없음을 이미 말하고, 막대 없는 판(~107px)은 자리만 먹었다."""
    assert today_mod.closed_bars_card(conn) == ""
    iid = tracker.create(conn, "일감", size="M")
    _event(conn, "close", _ago(24 * 3), iid)
    html = today_mod.closed_bars_card(conn)
    assert "오늘 0건" in _card_head(html)
    assert "전부 0" not in _xlab(html)


def test_bars_card_pill_counts_the_last_bucket_only(conn):
    """알약 「오늘 N건」은 **마지막 칸(오늘)** 이다. 어제와 오늘에 서로 다른 수를
    박아야 그물이 된다 — 한 날에만 박으면 칸을 잘못 짚어도 0 과 창 합이 같은
    수로 겹칠 수 있다. 달력일에 박는다(`_today_at` 과 같은 이유)."""
    iid = tracker.create(conn, "일감", size="M")
    yday = dt.date.today() - dt.timedelta(days=1)
    for sec in (1, 2, 3):                                 # 어제 3건
        _event(conn, "close", dt.datetime.combine(
            yday, dt.time(12, 0, sec)).strftime("%Y-%m-%dT%H:%M:%S"), iid)
    for sec in (1, 2):                                    # 오늘 2건
        _event(conn, "close", _today_at(sec), iid)
    head = _card_head(today_mod.closed_bars_card(conn))
    assert "오늘 2건" in head, head


# ── 막대 부품을 ui 로 올린다 ──────────────────────────────────────────────

def test_promoted_bar_chart_keeps_its_behaviour():
    assert ui.bar_heights([1, 2, 4]) == [25.0, 50.0, 100.0]
    assert ui.bar_heights([0, 0]) == [0, 0]
    assert ui.bar_heights([-5, "x", 10]) == [0, 0, 100.0]
    out = ui.bar_chart([{"label": "월", "n": 1}, {"label": "화", "n": 3}],
                       "n", lambda v: f"{int(v)}건")
    # 막대만 센다 — `.xlab` 도 span 셋을 들고 있어 통짜로 세면 그물이 거짓말한다.
    bars = out[_at(out, 'class="cbars"'):_at(out, 'class="xlab"')]
    assert bars.count("<span") == 2
    assert "화 최대 3건" in out
    assert ui.bar_chart([], "n", str) == ui.empty("데이터가 없다")


# ── 배치: 두 칸이 무엇을 들고 어떤 순서로 서는가 ──────────────────────────

def _cols(html):
    """`.cols2` 안 왼쪽·오른쪽 칼럼 본문."""
    i = _at(html, '<div class="cols2">')
    j = _at(html, "<nav>", i)
    block = html[i:j]
    k = _at(block, '<div class="col">', 1 + _at(block, '<div class="col">'))
    return block[:k], block[k:]


def test_both_columns_gain_their_cards(conn):
    mark_catalog_registered(conn)
    _job(conn, "wr", "주간보고", ok=True)
    iid = tracker.create(conn, "끝난 일", size="M")
    _event(conn, "close", _ago(1), iid)
    html = today_mod.render_today_page("TOK", snap=_snap(LIVE_CHECKS,
                                                         LIVE_HOSTS))
    left, right = _cols(html)
    assert "최근 처리" in left and "일별 처리" in left
    for title in ("배치 잡", "점검", "구동 중 슬롯"):
        assert title in right, title
    assert 'data-frag="/fragment/today-push"' in right


def _assert_in_order(html, marks):
    """표식이 **모두 있고** 첫 등장 위치가 순서대로 커지는지 잰다.

    있는 것만 걸러 목록을 만들면 그 목록은 늘 기대 순서라 위치를 한 번도 안
    잰다 — 종전 순서 그물이 그렇게 공허했다(#568 리뷰)."""
    missing = [m for m in marks if m not in html]
    assert not missing, missing
    pos = [html.index(m) for m in marks]
    assert all(a < b for a, b in zip(pos, pos[1:])), list(zip(marks, pos))


def test_time_sensitive_cards_come_first_in_the_right_column(conn, monkeypatch):
    """오른쪽은 «기계가 움직이는 것» 칸이다. 지금 고장났을 수 있는 것(점검 →
    구동 중 슬롯 → 최신 develop 슬롯)이 위, 오늘 밀 것(push 대기)이 그다음,
    나중 몫(배치 잡)이 맨 아래다(`render_today_page` 의 `right` 주석).

    최신 develop 슬롯은 나중 몫이 아니다 — 슬롯 카드와 붙어 선다
    (`test_the_two_slot_cards_sit_next_to_each_other`)."""
    mark_catalog_registered(conn)
    _job(conn, "wr", "주간보고", ok=True)
    _live_latest_slot(monkeypatch)
    html = today_mod.render_today_page("TOK", snap=_snap(LIVE_CHECKS,
                                                         LIVE_HOSTS))
    _left, right = _cols(html)
    _assert_in_order(right, ("관제", "점검", "구동 중 슬롯", "최신 develop 슬롯",
                             "push 대기", "배치 잡"))


def _screen_paths():
    """콘솔 화면 목록 — 내비·서브탭·드로어가 세우는 경로 전부(ui 가 SOT)."""
    return ({p for p, _l, _i in ui.NAV}
            | {p for items in ui.SUBNAV.values() for p, *_ in items}
            | {p for items in ui.DRAWER_EXTRA.values() for p, *_ in items})


def test_home_is_still_not_a_list_of_screens(conn, monkeypatch):
    """ESQD-141 — 첫 화면은 화면 목록을 들지 않는다. 카드를 늘리는 것과
    내비 메뉴를 하나 더 만드는 것은 다른 일이다.

    **카드마다 제 주제의 상세 화면 하나로만 나간다.** 종전 그물은 칸 전체의
    한 마디 경로를 집합으로 세어 8 이하인지 봤는데, 실측 3 이라 카드 하나가
    화면 링크 다섯을 더 달아도 초록이었고 `?` 가 붙은 링크는 아예 못 셌다.
    그래서 카드 단위로 자르고, 링크의 경로 부분이 화면 목록에 있는지로 센다.
    이슈 상세(`/issues/7`)는 화면이 아니라 그 카드의 항목이라 세지 않는다.

    **카드 단위 규칙만으로는 칸 전체가 안 묶인다**(#568 리뷰). 링크 하나씩 든
    「바로가기」 카드 여섯 장을 새로 세우면 카드마다 1 이라 초록이다. 그래서 칸
    전체의 화면 경로 수에 옛 그물의 상한 8 을 다시 건다(실측 4: 이슈·최근 처리·
    인프라·배치). 칸 전체 수가 링크 든 카드 수를 넘지 않는다는 단언은 카드 규칙과
    머리 조각 0 에서 따라 나오는 합산 대조다 — 카드를 자르는 정규식이 표식을 놓쳐
    카드가 덜 잘리면 거기서 드러난다.

    **첫 카드 앞 조각도 잰다.** 카드 단위로만 세면 칸 머리(`.cols2` 여는 태그와
    첫 카드 사이)에 붙인 링크는 어느 카드에도 안 속해 한 번도 안 세어진다.

    링크를 다는 카드가 **실제로 그려진 입력**으로 잰다 — 빈 카드에서 재면
    카드당 0 이라 아무것도 안 지킨다."""
    mark_catalog_registered(conn)
    _job(conn, "wr", "주간보고", ok=False)
    tracker.create(conn, "오늘 몫", today_on=tracker.today_str(), size="M")
    tracker.create(conn, "위임 몫", owner="claude", size="M")
    tracker.create(conn, "밀린 것", size="M")
    iid = tracker.create(conn, "끝난 일", size="M")
    _event(conn, "close", _ago(1), iid)
    _live_latest_slot(monkeypatch)
    html = today_mod.render_today_page("TOK", snap=_snap(LIVE_CHECKS,
                                                         LIVE_HOSTS))
    i = _at(html, '<div class="cols2">')
    body = html[i:_at(html, "<nav>", i)]
    screens = _screen_paths()

    def hits(chunk):
        return {re.split(r"[?#]", h)[0]
                for h in re.findall(r'href="([^"]+)"', chunk)} & screens

    head, *cards = re.split(r'(?=<div class="card[ "])', body)
    assert not hits(head), (sorted(hits(head)), head[:160])
    linked = 0
    for card in cards:
        hit = sorted(hits(card))
        assert len(hit) <= 1, (hit, card[:160])
        linked += bool(hit)
    # 할 일·위임 큐·최근 처리·점검·배치 잡 — 다섯 카드가 화면 링크를 든다.
    assert linked >= 5, linked
    seen = sorted(hits(body))
    assert len(seen) <= linked, (seen, linked)
    assert len(seen) <= 8, seen


def test_live_home_route_carries_the_new_cards(conn, monkeypatch):
    """라우트를 지나가며(LiveConsole) — 렌더를 직접 부르면 `do_GET` 이 인자를
    빠뜨려도 초록이다.

    스냅샷도 라우트가 넣어 주는지 잰다(보강 리뷰 I3). 종전 단언
    `console._load_snapshot is not None` 은 함수 객체라 늘 참이었고, `/` 라우트에서
    `snap=_load_snapshot(), ` 을 지워도 154건이 전부 초록이었다. 그래서 스냅샷에
    **이 테스트만 쓰는 이름** 둘(실패한 점검, 머신)을 심고 응답 본문에서 찾는다.
    흔한 이름이면 다른 카드가 같은 글자를 들고 있어도 통과한다."""
    mark_catalog_registered(conn)
    _job(conn, "wr", "주간보고", ok=True)
    iid = tracker.create(conn, "끝난 일", size="M")
    _event(conn, "close", _ago(1), iid)
    import console
    check, host = "경로검증_점검_i558", "경로검증-머신-i558"
    # 요청 시각에 짓는 싱싱한 스냅샷이다 — 평상시 경로를 잰다(낡음 갈래는 위
    # 카드 테스트들의 몫이다). 이 머신의 라이브 스냅샷에는 기대지 않는다.
    monkeypatch.setattr(console, "_load_snapshot", lambda: _snap(
        (_check(check, ok=False, detail="라우트가 넘긴 스냅샷"),),
        (_host(host, slots=(_slot(11, 8191),)),)))
    with LiveConsole() as c:
        code, body = c.get("/today")
    assert code == 200
    for title in ("배치 잡", "최근 처리", "일별 처리"):
        assert title in body, title
    assert 'data-frag="/fragment/today-push"' in body
    assert check in body and host in body


def test_live_home_survives_an_empty_snapshot(monkeypatch, conn):
    """감시가 아직 한 번도 안 돈 머신(점검 0·호스트 0)에서도 첫 화면은 뜨고,
    두 카드는 **말없이 빠진다** — 빈 상자가 서면 그게 고장으로 읽힌다."""
    import console
    monkeypatch.setattr(console, "_load_snapshot",
                        lambda: {"ts": 0, "checks": [], "hosts": []})
    with LiveConsole() as c:
        code, body = c.get("/today")
    assert code == 200 and "할 일 한 줄" in body
    assert "구동 중 슬롯" not in body


def test_live_home_does_not_stand_a_malformed_checks_list_in_green(
        conn, monkeypatch):
    """스냅샷 `checks` 의 모양이 어긋나도 `/` 는 뜨고, 그 점검을 정상으로 그리지
    않는다(#568 리뷰). 종전 `snapshot_checks` 는 항목마다 `c.get` 을 불러, dict
    가 아닌 항목 하나가 띠를 거쳐 `/` 를 통째로 '오늘 화면 조회 실패' 한 장으로
    만들었다. 점검 카드는 그 항목을 조용히 빼서 남은 정상으로 초록을 세웠다.

    **라우트를 지나가며 잰다** — `test_snapshot_cards_fold_a_malformed_snapshot`
    은 카드 함수만 불러 띠(`_tile_checks`)를 한 줄도 안 지났고, 죽은 것은 띠였다.

    세 모양을 잰다: 목록이 아닌 `checks`(모름), 정상 사이에 낀 dict 아닌 항목
    (이름 `?` 의 실패), 전부 dict 아닌 항목(전부 실패)."""
    fake_infra(monkeypatch)   # 현황 제공자 대역 — 관제소 레인엔 개인 home 이 없다
    import console
    import time
    good = _check("ntfy")
    cases = (
        ({"checks": "엉망"}, "모름"),
        ({"checks": [good, 1, "엉망"]}, "2/3 실패"),
        ({"checks": [1, 2]}, "2/2 실패"),
    )
    with LiveConsole() as c:
        for shape, word in cases:
            snap = dict(shape, ts=time.time(), hosts=list(LIVE_HOSTS))
            monkeypatch.setattr(console, "_load_snapshot", lambda s=snap: s)
            code, body = c.get("/today")
            assert code == 200, shape
            assert "오늘 화면 조회 실패" not in body, shape
            assert "모두 정상" not in body, shape
            assert word in body, shape


def test_live_home_reads_an_infinite_snapshot_ts_as_stale(conn, monkeypatch):
    """`ts` 가 무한대인 스냅샷에서도 `/` 는 뜨고, 그 스냅샷을 낡은 것으로 읽는다
    (#568 리뷰). `json.load` 는 `Infinity`·`1e400` 을 inf 로 받아들이고, 종전
    `snapshot_checks` 는 `int(inf)` 의 OverflowError 를 안 접어 `/` 가 통째로
    '오늘 화면 조회 실패' 한 장이 됐다.

    스냅샷은 **실제 경로처럼 `json.loads` 로 짓는다** — 파이썬 리터럴로 inf 를
    넣으면 파일에서 그 값이 올 수 있는지를 안 잰다."""
    import console
    import json
    _live_latest_slot(monkeypatch)
    with LiveConsole() as c:
        for raw in ("Infinity", "1e400", "-Infinity"):
            snap = json.loads('{"ts": %s}' % raw)
            snap.update(checks=list(LIVE_CHECKS),
                        hosts=[_host(slots=(_slot(11, 8191),))])
            monkeypatch.setattr(console, "_load_snapshot", lambda s=snap: s)
            code, body = c.get("/today")
            assert code == 200, raw
            assert "오늘 화면 조회 실패" not in body, raw
            assert "모두 정상" not in body, raw
            assert "응답(낡음)" in body and "낡음 —" in body, raw


def test_live_home_does_not_drop_unreadable_hosts_or_slots(conn, monkeypatch):
    """머신 항목이나 슬롯 목록을 읽지 못해도 `/` 는 뜨고, 그 머신을 빼서 남은
    것으로 「없다」 나 멀쩡한 꼬리를 세우지 않는다(#568). 카드 함수만 부르는
    그물(`test_malformed_host_is_shown_unreadable_not_dropped`)은 라우트가 넘기는
    스냅샷을 한 줄도 안 지난다.

    두 모양을 잰다: dict 가 아닌 머신 항목(종전: 슬롯 카드가 말없이 빠지고
    점검 꼬리에서 증발), 닿은 머신의 `slots: [1]`(종전: 「구동 중인 슬롯이
    없다」)."""
    import console
    import time
    _live_latest_slot(monkeypatch)
    tower = _host()
    tower["slots"] = [1]
    cases = (([1], "? 읽지 못함"), ([tower], "사무실타워 디스크 9%"))
    with LiveConsole() as c:
        for hosts, tail in cases:
            snap = {"ts": time.time(), "checks": list(LIVE_CHECKS),
                    "hosts": hosts}
            monkeypatch.setattr(console, "_load_snapshot", lambda s=snap: s)
            code, body = c.get("/today")
            assert code == 200, hosts
            assert "오늘 화면 조회 실패" not in body, hosts
            assert "구동 중인 슬롯이 없다" not in body, hosts
            assert UNREAD_ROW in body, hosts
            assert tail in body, hosts


# ── 배치 2: 슬롯 두 장은 붙고, 왼쪽 칸 머리는 안 밀리고, 축은 한 종류 ──────

def _live_latest_slot(monkeypatch):
    """홈 오른쪽 열에 「최신 develop 슬롯」 카드를 세운다. 실제 카드는 프로젝트 플러그인(edgesquare)이 조각 자리
    `home.tile` 에 꽂는다 — 이 그물들이 재는 것은 그 카드의 내용이 아니라 이 화면이 조각 카드를 **어디에**
    세우는가다. 그래서 같은 꼴(카드 머리 하나·제목·배지·메타 한 줄)의 대역 조각을 자리에 꽂는다(4단계 판 A —
    관제소 레인엔 그 플러그인이 없고, 다른 플러그인 모듈을 import 하지 않는다). 실제 카드의 글자는 그
    플러그인의 `test_latest_slot.py` 가 잰다."""
    import plugin_registry
    card = ('<div class="card"><div class="card-head">'
            f'<span class="card-title">{ui.icon("build")} 최신 develop 슬롯</span>'
            f'{ui.pill("ok", "최신")}</div><p class="meta">굽는 커밋 abc1234</p></div>')
    monkeypatch.setitem(plugin_registry.FRAGMENTS, "home.tile", [("fake_slot", lambda host="": card)])


def test_the_two_slot_cards_sit_next_to_each_other(conn, monkeypatch):
    """같은 주제인데 카드 둘이 칸의 양 끝에 떨어져 있었다 — 사이에 push·배치가
    끼어 있었다.

    **합치지 않고 붙인다.** 자료가 다르고(`snap["hosts"][].slots[]` 대
    edgesquare 의 `latest_slot.collect_latest_slot()`) **신선도 시계가 따로 돈다**:
    앞은 `snapshot.json`(감시 타이머 5분, `_SNAP_STALE_SEC`), 뒤는
    `latest-slot-status.json`(조정 루프 3분, `LATEST_SLOT_STALE_SEC`). 한쪽이
    낡고 한쪽이 싱싱한 상태가 실재하므로, 한 카드로 합치면 낡은 절반이 싱싱한
    머리 아래 선다 — 이 판이 내내 싸운 '낡은 초록' 을 새로 만드는 꼴이다."""
    _live_latest_slot(monkeypatch)
    html = today_mod.render_today_page("TOK", snap=_snap(LIVE_CHECKS,
                                                         LIVE_HOSTS))
    _left, right = _cols(html)
    i, j = _at(right, "구동 중 슬롯"), _at(right, "최신 develop 슬롯")
    assert i < j
    between = right[i:j]
    for other in ("push 대기", "배치 잡", "점검", "관제"):
        assert other not in between, other
    # 합치지 않았다는 증거 — 카드 머리가 둘이고 각자 제 배지를 든다.
    assert between.count('class="card-head"') == 1


def test_todo_stays_on_the_phones_first_screen(conn):
    """폰(390×844)에서 `.cols2` 는 한 칸으로 접히므로 **왼쪽 칸이 곧 첫
    화면**이다. 이 판이 애초에 고친 것이 「오늘 할 일」이 y=1562 로 1.9 화면
    아래 있던 것이라, 왼쪽 칸 **맨 앞**에 카드를 하나라도 끼우면 그 수리가
    조용히 풀린다. 카드를 위로 올리는 편집이 이 성질을 밟지 못하게 못 박는다."""
    tracker.create(conn, "오늘 몫", today_on=tracker.today_str(), size="M")
    tracker.create(conn, "위임 몫", owner="claude", size="M")
    iid = tracker.create(conn, "끝난 일", size="M")
    _event(conn, "close", _ago(1), iid)
    html = today_mod.render_today_page("TOK")
    left, _right = _cols(html)
    head = _at(left, "오늘 다룰 이슈")
    for later in ("위임 큐", "최근 처리", "일별 처리", "일정", "메일"):
        assert head < _at(left, later), later


def test_the_new_cards_moved_above_the_async_fragments(conn):
    """새 카드 둘이 0건인 메일 카드 밑에 깔려 있었다. 위로 올리되 **순서의
    근거는 취향이 아니라 레이아웃 밀림**이다 — 일정·메일은 fragment 라
    나중에 도착하면서 높이가 바뀌고, 그 아래 있는 카드는 그때 밀린다.
    fragment 를 맨 아래로 보내면 밀릴 것이 없다."""
    iid = tracker.create(conn, "끝난 일", size="M")
    _event(conn, "close", _ago(1), iid)
    left, _right = _cols(today_mod.render_today_page("TOK"))
    for card in ("최근 처리", "일별 처리"):
        assert _at(left, card) < _at(left, "일정"), card
        assert _at(left, card) < _at(left, "메일"), card


def test_briefing_line_sits_under_the_todo_head(conn):
    """main(#559)의 브리핑 한 줄이 두 칸 구조에 들어온 자리다(2026-09-15 main 통합).

    main 은 이 줄을 화면 위쪽(옛 notify·decisions 카드 다음)에 뒀는데, 그 두
    카드는 이 판이 지웠다. 두 칸 위에 두면 폰에서 「오늘 할 일」을 카드 한 장만큼
    밀고, 일정·메일 fragment 밑에 두면 도착하는 카드에 밀린다. 그래서 할 일과
    위임 큐 아래, 지나간 일(최근 처리) 위다 — 그 순서를 여기서 못 박는다."""
    tracker.create(conn, "오늘 몫", today_on=tracker.today_str(), size="M")
    tracker.create(conn, "위임 몫", owner="claude", size="M")
    iid = tracker.create(conn, "끝난 일", size="M")
    _event(conn, "close", _ago(1), iid)
    day = tracker.today_str()
    slot = today_mod.briefing_paths.slot_dir(day, "open")
    os.makedirs(slot)
    with open(os.path.join(slot, "report.html"), "w", encoding="utf-8") as f:
        f.write("<h1>x</h1>")
    left, right = _cols(today_mod.render_today_page("TOK"))
    link = f'href="/briefing/{day}/open"'
    assert link in left and link not in right
    _assert_in_order(left, ("오늘 다룰 이슈", "위임 큐", link, "최근 처리"))


# ── 배치 2-④: 축 라벨이 한 종류로 읽힌다 ─────────────────────────────────

def _xlab(html):
    i = _at(html, 'class="xlab"')
    return html[i:html.index("</div>", i)]


def test_bar_axis_labels_are_all_the_same_kind(conn):
    """`.xlab` 세 칸이 '9/8' · '9/8 최대 103건' · '9/14' 였다 — 날짜 둘과 최대값
    주석 하나라, 같은 종류 셋인 줄 읽히는데 아니다. 셋 다 날짜로 맞춘다."""
    iid = tracker.create(conn, "일감", size="M")
    _event(conn, "close", _ago(1), iid)
    lab = _xlab(today_mod.closed_bars_card(conn))
    cells = re.findall(r"<span>([^<]*)</span>", lab)
    assert len(cells) == 3
    for c in cells:
        assert re.fullmatch(r"\d{1,2}/\d{1,2}", c), c


def test_the_peak_moves_into_prose_not_the_axis(conn):
    """최대값은 버리는 게 아니라 **문장으로** 옮긴다 — 축에 있으면 종류가
    섞이고, 없애면 '어느 날이 많았나' 를 잃는다."""
    iid = tracker.create(conn, "일감", size="M")
    _event(conn, "close", _ago(1), iid)
    html = today_mod.closed_bars_card(conn)
    assert "가장 많은 날" in html
    assert "최대" not in _xlab(html)


def test_the_shared_bar_chart_default_is_unchanged():
    """`ui.bar_chart` 는 `/ai/usage` 도 쓴다(호출 둘). 기본값을 건드리면 그
    화면의 축이 조용히 바뀐다 — 일별 처리는 인자로 달리 요청할 뿐이다."""
    b = [{"label": "월", "n": 1}, {"label": "화", "n": 3}]
    fmt = (lambda v: f"{int(v)}건")
    assert ui.bar_chart(b, "n", fmt) == ui.bar_chart(b, "n", fmt, mid="peak")
    assert "화 최대 3건" in ui.bar_chart(b, "n", fmt)          # 종전 그대로
    assert "최대" not in ui.bar_chart(b, "n", fmt, mid="label")


# ── 판정 ③: 정체 없는 처리는 줄을 차지하지 않는다 ─────────────────────────

def test_issueless_burst_does_not_push_real_work_off_the_card(conn):
    """라이브(2026-09-14, 읽기 전용 실측): 7일 창 304행 중 이슈 없는 행 3건(1%)
    — 셋 다 같은 초(`19:47:58`)에 찍힌 `bg_id=''`·`detail=''` 묶음이라 제목을
    달 정체가 아예 없다. 그 셋이 최신 다섯 안에 떨어지자, 이슈로 접힌 카드에서
    진짜 일을 밀어내고 "(이슈 없음)" 세 줄이 됐다 — 접기 전보다 정보가 적었다.

    그래서 **그 셋을 가장 최신 행으로** 박는다. 줄은 서로 다른 이슈 다섯이고,
    그 셋은 꼬리 한 줄의 수로 남는다. 막대는 여전히 그 셋을 센다."""
    ids = [tracker.create(conn, f"일감 {n}", size="M") for n in range(1, 7)]
    for n, iid in enumerate(ids, start=1):          # 오래된 것부터
        _event(conn, "close", _today_at(n), iid)
    for kind in ("close", "close", "report"):        # 가장 최신 · 같은 초
        _event(conn, kind, _today_at(30), None)
    html = today_mod.recent_card(conn)
    i = _at(html, '<div class="rows">')
    lines = html[i:_at(html, '<p class="meta">', i)]
    assert lines.count('<div class="row"') == 5
    for n in (6, 5, 4, 3, 2):
        assert f"일감 {n}" in lines, n
    assert "일감 1" not in lines
    assert "(이슈 없음)" not in html
    assert "이슈 없는 처리 3건" in html
    assert "이슈 5+" in html
    # 막대는 그 셋을 그대로 센다 — 카드 꼬리 수가 두 카드를 맞춰 준다.
    assert tracker.closed_daily(conn, days=7)[-1][1] == 6 + 3


def test_issueless_only_window_is_not_called_empty(conn):
    """이슈 없는 처리만 있는 창을 "처리된 것이 없다" 고 말하면 거짓이다 —
    같은 화면의 막대는 그날 2건을 그린다."""
    _event(conn, "close", _today_at(1), None)
    _event(conn, "report", _today_at(2), None)
    html = today_mod.recent_card(conn)
    assert "처리된 것이 없다" not in html
    assert "이슈 없는 처리 2건" in html
    assert "(이슈 없음)" not in html


def test_issueless_tail_count_is_a_floor_when_the_window_hits_the_cap(
        conn, monkeypatch):
    """꼬리 수는 상한(`MAX_N`)에서 잘린 행에서 센다. 창이 상한에 닿으면 옛 행을
    못 읽었으니 그 수는 하한이다 — 정확한 수처럼 적으면 알약의 `이슈 5` 가 하던
    거짓말을 꼬리가 되풀이한다(라이브 7일 창이 상한의 77%, #568 리뷰).

    상한을 4 로 내리고 이슈 없는 행 셋을 **옛 쪽**에 박는다. 읽힌 네 행에는
    그중 하나만 들므로 카드가 볼 수 있는 수는 1 이고, 실제는 3 이다."""
    monkeypatch.setattr(recent, "MAX_N", 4)
    for sec in (1, 2, 3):                                 # 이슈 없는 행 — 옛 쪽
        _event(conn, "close", _today_at(sec), None)
    for sec in (10, 11, 12):                              # 이슈 셋 — 최신
        _event(conn, "close", _today_at(sec), tracker.create(conn, f"일감 {sec}", size="M"))
    html = today_mod.recent_card(conn)
    assert "이슈 없는 처리 1+건" in html
    assert "이슈 없는 처리 1건" not in html


def test_capped_issueless_only_window_does_not_say_the_window_has_no_issues(
        conn, monkeypatch):
    """상한에 닿은 창에서 읽힌 행이 전부 이슈 없는 행이어도, 더 옛 행에 이슈가
    있었을 수 있다. 창 전체를 두고 "이슈에 묶인 처리는 없다" 고 하면 거짓이라
    읽은 범위(`MAX_N` 건)를 대야 한다.

    상한을 4 로 내리고 이슈 둘을 **옛 쪽**, 이슈 없는 행 넷을 최신 쪽에 박는다."""
    monkeypatch.setattr(recent, "MAX_N", 4)
    for sec in (1, 2):                                    # 이슈 둘 — 옛 쪽
        _event(conn, "close", _today_at(sec), tracker.create(conn, f"일감 {sec}", size="M"))
    for sec in (10, 11, 12, 13):                          # 이슈 없는 행 — 최신
        _event(conn, "close", _today_at(sec), None)
    html = today_mod.recent_card(conn)
    assert "안에 이슈에 묶인 처리는 없다.</p>" not in html
    assert "최근 4건 안에 이슈에 묶인 처리는 없다 — " in html


def test_recent_page_still_lists_issueless_rows(conn):
    """홈 카드가 이슈 없는 행을 줄에서 뺀 것은 **그 카드의 표현** 결정이다.
    `/recent` 는 전체 장부라 한 행도 빼면 안 된다 — 라우트를 지나가며 잰다."""
    for kind in ("close", "close", "report"):
        _event(conn, kind, _today_at(30), None)
    with LiveConsole() as c:
        code, body = c.get("/recent")
    assert code == 200
    assert body.count("(이슈 없음)") == 3
