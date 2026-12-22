"""업데이트 화면의 팀 갈래 몫(`update_team`, 이슈 #20574) — 화면을 안 띄우고 글과 판정만 잰다. 장면마다의 머리·단추·표는
`tests/test_update_page.py` 의 `SCENES` 가 화면째로 잰다. 여기는 그 표에 없는 갈래다: 막힌 채 받을 수 없는 까닭마다의 둘째 줄, 시각을 날짜까지
적을 때, 서버가 준 칸이 비었을 때, 「업데이트 기준」 묶음."""
import re

import pytest

import update_team

NOW = "2026-12-21T08:54:00+09:00"
A, B = "a1" * 20, "b2" * 20


def _v(cur=95, latest=97, link="ok", server="ok", take="ok", **kw):
    team = {"commit": A, "own": 97, "known_at": "2026-12-21T07:53:00+09:00", "server": server,
            "server_error": "팀 서버가 제때 답하지 않았다" if server == "down" else "", "take": take,
            "take_error": "공개 저장소가 제때 답하지 않았다" if take == "down" else "", "public_commit": B if take == "mismatch" else "", **kw}
    st = {"branch": "public", "channel": "team", "team": team, "team_url": "https://team.example/wd/",
          "current": {"number": cur, "published": "2026-12-18"}, "latest": {"number": latest, "at": "2026-12-21T08:53:00+09:00"},
          "settings": {"auto_check": True, "check_every": 30}}
    base = update_team.case(st)
    return {"st": st, "now": NOW, "hist": {"repo_url": "https://github.com/o/wd"}, "case": update_team.case(st, link), "base": base,
            "go": base in update_team.TAKEABLE, "cmd": "", "why": "", "took": "", "stopped": False}


def _p(v):
    return [x for x in update_team.head(v, "발행 2개가 들어온다", "마지막으로 들어온 것 #1")["p"] if x]


def test_case_only_speaks_for_the_team_channel():
    v = _v()
    assert v["case"] == "new"
    assert update_team.case({**v["st"], "channel": "public"}) == "" and update_team.case({**v["st"], "current": None}) == ""


@pytest.mark.parametrize("n,obj,to,top", [(95, "r95 를", "r95 로", "r95 는"), (97, "r97 을", "r97 로", "r97 은"), (100, "r100 을", "r100 으로", "r100 은")])
def test_josa_follows_how_the_number_is_read(n, obj, to, top):
    assert (update_team.rel(n, "을", "를"), update_team.rel(n, "으로", "로"), update_team.rel(n, "은", "는")) == (obj, to, top)


def test_known_time_carries_the_date_when_it_is_not_today():
    assert update_team.head(_v(latest=95, server="down", take=""), "", "")["h"] == "팀 서버에 닿지 못했다 — 07:53 까지는 팀 버전과 같았다(r95)"
    old = _v(latest=95, server="down", take="", known_at="2026-12-19T07:53:00+09:00")
    assert "— 12-19 07:53 까지는" in update_team.head(old, "", "")["h"]
    assert update_team.rows(old)[0][3] == ("", "12-19 07:53 에는 팀과 같음")


@pytest.mark.parametrize("kw,first,tell", [
    (dict(server="down", take="down"), "팀 버전 r97 로 올려야 맞는데 팀 서버와 공개 저장소에 모두 닿지 못했다. 닿으면", False),
    (dict(take="down", take_error="공개 클론 자리를 모른다"), "팀 버전 r97 로 올려야 맞는데 공개 클론 자리를 모른다. 받을 수 있게 되면", False),
    (dict(take="missing", latest=101), "팀 버전 r101 로 올려야 맞는데 공개 저장소에 그 발행이 없다. 관제소가 대신", True),
    (dict(take="mismatch"), "팀 버전 r97 로 올려야 맞는데 공개 저장소의 r97 이 팀 서버가 알려 준 커밋과 다르다. 관제소가 대신", True),
    (dict(latest=None, take="", server="none"), "올릴 팀 버전을 아직 모른다.", True),
    (dict(latest=95, take=""), "이 관제소는 이미 팀 버전 r95 이상이다.", False)])
def test_blocked_second_line_says_why_it_cannot_go_up(kw, first, tell):
    v = _v(link="blocked", **kw)
    h = update_team.head(v, "", "")
    assert h["h"].startswith("팀 이슈 맞추기가 멈췄다") and h["k"] == "bad" and "go" not in h["acts"]
    assert h["p"][0].startswith(first) and ("tell" in h["acts"]) == bool(h["tell"]) == tell
    assert any("그때까지 팀 이슈만 멈추고 이 관제소 안의 일은 그대로 된다" in x for x in h["p"])


def test_both_down_reasons_are_named_when_they_differ():
    assert _p(_v(server="down", take="down"))[1].startswith("까닭: 팀 서버가 제때 답하지 않았다 · 공개 저장소가 제때 답하지 않았다 · 확인 시도")


def test_press_line_follows_the_button():
    """「누르면 …」은 단추가 설 때만 말한다 — 다른 배포가 돌면 기다리라는 말이 선다."""
    v = _v()
    assert _p(v)[0] == update_team.PRESS and _p({**v, "took": "지난번에는 7초 걸렸다"})[0].endswith("않는다 · 지난번에는 7초 걸렸다")
    assert _p({**v, "go": False, "held": True})[0].startswith("다른 배포가 돌고 있다")
    assert not any("누르면" in x for x in _p({**v, "go": False}))


def test_old_server_without_a_commit_does_not_claim_one():
    v = _v(server="down", commit="")
    assert "버전은 07:53 에 알려 준 것을 쓰고" in _p(v)[1] and "커밋" not in _p(v)[1]
    assert "견주지 않는다" in update_team.confirm_how(v)
    assert update_team.confirm_how(_v(latest=None, server="none", take="")).startswith("팀 서버에 팀 버전을 묻고")


def test_history_note_and_reach():
    assert update_team.hidden_note(_v()) == "" and update_team.known_until(_v()).startswith("팀 버전 r97 까지의")
    v = _v(take="mismatch", public_commit=A)
    assert update_team.hidden_note(v) == "r97 의 커밋이 전에 받은 것과 달라 설치 전 발행의 기록은 보이지 않는다"
    assert update_team.known_until(v).startswith("이 관제소 r95 까지의")


def test_basis_group():
    v = _v()
    v["st"]["team_url"] = "https://team.example/<x>"
    h = update_team.basis_html(v)
    assert "team.example/&lt;x&gt; 의 팀 서버가 정한다" in h and 'data-up-copy="watchdog team leave"' in h
    assert not re.search(r"<details[^>]* open", h)                                       # 바꾸는 법은 접혀 있다(결정 5)
    cut = update_team.basis_html(_v(server="token", take=""))
    assert "연결이 끊겨 지금은 팀 버전을 묻지 못한다" in cut and re.search(r"<details[^>]* open", cut)
    alone = update_team.basis_html({**v, "st": {**v["st"], "channel": "public"}, "case": "", "base": ""})
    assert "혼자 쓴다" in alone and "team leave" not in alone


def test_leave_command_names_the_instance(monkeypatch):
    """이름 있는 벌에서 맨 `watchdog` 을 건네면 기본 벌이 팀에서 떨어진다."""
    monkeypatch.setattr(update_team.config, "INSTANCE", "lab")
    h = update_team.basis_html(_v())
    assert 'data-up-copy="watchdog-lab team leave"' in h and ">watchdog-lab team leave</code>" in h and "watchdog team leave" not in h
