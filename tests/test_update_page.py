"""업데이트 화면 `/update`(이슈 #20310 작업 나) — `update_page` 와 `POST /update/check`.

갈래마다의 머리 상태 한 줄·버전 표·업데이트 기록(시안 #20253 판 4 판단 1~57·69~80): (A) 배포 전 있음·최신·자동 배포 중, (B) 새 버전·확인 못 함
(최신 발행 줄에만 「확인 못 함」, 판단 42)·기록 없는 발행(판단 28)·팀 막힘, 버전 모름. 「명령 복사」는 판단 8(들어올 것이 있고 업데이트가
돌지 않는다)일 때만. 화면을 열면 저장값이 10분 안이면 망에 닿지 않고, 「업데이트 확인」은 (B)에서만 `check_now` 를 부른다.
읽기 재료는 `updateinfo` 를 갈아 끼워 정하고, 망·git 에 닿는 자리는 넘어지게 둔다. 상태 폴더·배포 자리는 임시 자리다.

「지금 업데이트」(이슈 #20311): 단추는 판단 8 자리이고 실행 전 검사가 빈 글일 때만 선다(검사는 `box["why"]` 로 갈아 끼운다). 진행·실패·
성공 꼬리는 임시 상태 폴더에 진짜 실행 기록(`updaterun.new_run`·`update`)을 써서 잰다. 확인 창 = hard op 확인 폼(판단 59).
저절로 깔기 한 줄(`autoupdate.line`)과 「설치 기록」(`updaterun.history`)은 이슈 #20877 이다."""
import datetime
import json
import re
import urllib.parse

import time

import pytest

import autoupdate
import config
import console
import deploymark
import settings_page
import ui
import update_page
import updateinfo
import updaterun
from helpers import LiveConsole

TOKEN = "update-page-token"


@pytest.fixture(autouse=True)
def _iso(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "wdhome"))
    monkeypatch.setenv("WATCHDOG_SITE", str(tmp_path / "site.toml"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    dst = tmp_path / "deploy"
    dst.mkdir()
    monkeypatch.setattr(config, "DEPLOY_DIR", str(dst))
    monkeypatch.setattr(update_page, "_deploying", lambda: False)
    deploymark.reset_for_tests()
    yield dst
    deploymark.reset_for_tests()


def _boom(*a, **k):
    raise AssertionError("닿으면 안 되는 자리에서 git·fetch 를 불렀다")


SET = {"auto_check": True, "check_every": 30}


def _author_st(merges=2, over=False, pending_mark=False):
    return {"branch": "author", "team": False, "team_url": "", "deploy_dir": "/d",
            "current": {"sha": "a" * 40, "short": "aaaaaaaa", "at": "2026-12-11T13:26:00+09:00", "dirty": False,
                        "pending_mark": pending_mark, "bad_copy": False},
            "latest": {"sha": "b" * 40, "short": "bbbbbbbb"},
            "pending": {"merges": merges, "issues": [20305, 20304, 20299, 20298][:max(merges, 0)] if merges else [],
                        "over": over, "err": False},
            "publish": {"latest": 82, "date": "2026-12-09"}, "newer": bool(merges), "settings": SET}


def _m(q, sha, pan, state, at="2026-12-11T13:40:00"):
    return {"q": q, "sha": sha, "pan": pan, "at": at, "state": state}


def _line(issue, state, merges, title=None):
    return {"issue": issue, "title": title or f"이슈 {issue} 제목", "state": state, "at": merges[0]["at"], "team": False,
            "merges": merges, "pans": sorted({m["pan"] for m in merges if m["pan"]}), "more": len(merges) - 1}


def _author_hist(with_pre=True):
    groups = []
    if with_pre:
        groups.append({"key": "pre", "day": "", "rel": None, "rows": [
            _line(20305, "pre", [_m(30, "c3c3c3c3", 1, "pre")]),
            _line(20253, "partial", [_m(29, "e06cc740", 3, "pre"), _m(20, "f458c5b2", 1, "in", "2026-12-10T09:00:00")],
                  title="관제소 설계 9건 <b>")]})
    groups.append({"key": "2026-12-10", "day": "2026-12-10", "rel": 82, "rows": [
        _line(20144, "in", [_m(19, "d1d1d1d1", 0, "in", "2026-12-10T08:00:00")])]})
    return {"measured": True, "groups": groups}


@pytest.fixture
def author(monkeypatch):
    """(A) 재료를 갈아 끼운다 — `set(**kw)` 로 상태를 바꾼다."""
    box = {"st": _author_st(), "hist": _author_hist(), "why": "", "pin": ""}
    monkeypatch.setattr(update_page, "_precheck", lambda: box["why"])
    monkeypatch.setattr(update_page, "_pinned", lambda: box["pin"])
    monkeypatch.setattr(updateinfo, "cached_or_check", lambda *a, **k: None)
    monkeypatch.setattr(updateinfo, "status", lambda conn=None: box["st"])
    monkeypatch.setattr(updateinfo, "history_author", lambda conn, limit=None: box["hist"])
    monkeypatch.setattr(updateinfo, "commit_at", lambda path, ref: "2026-12-11T14:20:00+09:00")
    monkeypatch.setattr(updateinfo, "repo_path", lambda: "/srv/wd repo")
    monkeypatch.setattr(update_page, "_publish_split",
                        lambda st, hist: {"rel": 82, "date": "2026-12-09", "split": ({"d1d1d1d1", "f458c5b2"}, {"c3c3c3c3", "e06cc740"})})
    monkeypatch.setattr(updateinfo, "_git", _boom)
    monkeypatch.setattr(updateinfo, "_fetch", _boom)
    return box


def _verdict(html):
    m = re.search(r'<script type="application/json" data-up-verdict>(.*?)</script>', html, re.S)
    return json.loads(m.group(1))


def _h1(html):
    return re.search(r'<div class="up-st [^"]*" role="status" aria-live="polite">.*?<h1>(.*?)</h1>(.*?)</div></div>', html, re.S)


def _confirm(html):
    m = re.search(r'<template data-up-confirm data-label="지금 업데이트">(.*?)</template>', html, re.S)
    assert m, "확인 창 틀이 없다"
    return m.group(1)


def _primaries(html):
    """채운 주 단추 — 데스크톱 머리(`.up-acts`)와 폰 본문(`.up-phact`) 것을 따로 센다(한 폭에 하나씩 보인다). 틀 속 것은 뺀다."""
    body = re.sub(r"<template.*?</template>", "", html, flags=re.S)
    acts = re.search(r'<div class="up-acts" data-pc>(.*?)</div>', body, re.S)
    ph = re.search(r'<div class="up-phact">(.*?)</div>', body, re.S)
    return ((acts.group(1).count("up-pri") if acts else 0), (ph.group(1).count("up-pri") if ph else 0))


def _table(html):
    return re.search(r'<table class="up-vt">.*?</table>', html, re.S).group(0)


# ── (A) 작성자 관제소 ───────────────────────────────────────────────────

def test_author_pending_head_versions_and_history(author):
    html = update_page.render_page(TOKEN)
    h = _h1(html)
    assert h.group(1) == "배포 전 2건 — 머지됐고 이 관제소에는 아직 없다"            # 수는 /merge 알약과 같은 author_pending["merges"]
    assert "들어올 것 #20305 #20304 · 마지막으로 들어온 것 #20253 · 12-10 09:00 머지" in h.group(2)
    assert "버전 main aaaaaaaa · 배포 12-11 13:26" in h.group(2)
    t = _table(html)
    assert "main aaaaaaaa" in t and "배포 전 2건" in t and "bbbbbbbb" in t and "12-11 14:20 머지" in t
    assert "뒤 머지 이슈 2건 — 다음 발행에" in t                                    # 공개 발행 축은 흐린 글(판단 38)
    # 「지금 업데이트」 자리(판단 8) — 실행 전 검사가 빈 글이면 주 단추. 명령은 확인 창의 접힌 「명령 보기」에 있다(경로는 따옴표로)
    assert 'data-up-go data-pact="up-go"' in html and 'data-pact="up-copy"' not in html
    assert "cd &#x27;/srv/wd repo&#x27; &amp;&amp; bin/deploy-console" in _confirm(html)
    # 기록: 배포 전 묶음이 먼저, 섞인 이슈는 「일부 들어옴」 하나(판단 39) + 줄 꼬리 반대편 표지
    assert html.index('data-up-g="pre"') < html.index('data-up-g="d2026-12-10"')
    assert "판 1 들어옴" in html and "관제소 설계 9건 &lt;b&gt;" in html and "관제소 설계 9건 <b>" not in html
    v = _verdict(html)
    assert v["i"]["20253"][0] == "part" and v["i"]["20253"][1] == "판 1 들어옴 · 판 3 배포 전"
    assert v["i"]["20253"][2] == "공개 발행: 판 1 은 r82 까지 실렸다 · 판 3 은 아직 — 다음 발행에 실린다"
    assert v["s"]["e06cc740"][:3] == [20253, 3, "out"] and "일부 들어옴" in v["p"]["part"]
    # 작성자 관제소의 줄은 이 관제소의 이슈로 간다(판단 45)
    assert 'href="/issues/20144"' in html and "data-up-sheet><" not in html


def test_author_up_to_date_has_no_command(author):
    author["st"] = _author_st(merges=0)
    author["hist"] = _author_hist(with_pre=False)
    html = update_page.render_page(TOKEN)
    assert _h1(html).group(1) == "최신 — main 의 마지막 머지까지 들어와 있다"
    assert 'data-pact="up-copy"' not in html and "bin/deploy-console" not in html          # 판단 8 — 들어올 것이 없다
    assert 'data-pact="up-copy"' not in html and "업데이트 확인" in html


def test_author_over_window_and_auto_deploy_hides_command(author, monkeypatch):
    author["st"] = _author_st(merges=30, over=True)
    assert _h1(update_page.render_page(TOKEN)).group(1) == "배포 전 30건 넘음 — 머지됐고 이 관제소에는 아직 없다"
    monkeypatch.setattr(update_page, "_deploying", lambda: True)
    html = update_page.render_page(TOKEN)
    assert _h1(html).group(1) == "머지 뒤 자동 배포 중"                          # 판단 35 — 진행 중이 먼저 선다
    assert 'data-pact="up-copy"' not in html                                               # 판단 8 — 업데이트가 도는 동안은 없다


def test_author_half_deploy_mark_is_failure_and_keeps_command(author):
    author["st"] = _author_st(merges=0, pending_mark=True)
    html = update_page.render_page(TOKEN)
    assert _h1(html).group(1).startswith("설치가 중간에 멈췄다")                  # 판단 51
    assert "bin/deploy-console" in html                                           # 판단 8 — 미완 표식이면 선다


# ── (B) 공개 설치 ───────────────────────────────────────────────────────

def _public_st(cur=80, latest=82, error="", ok_at="2026-12-11T14:00:00+09:00", team=False, team_url=""):
    return {"branch": "public", "team": team, "team_url": team_url, "deploy_dir": "/d",
            "current": {"number": cur, "published": "2026-12-08", "source": "7d5e56cd", "compat": 1},
            "latest": {"number": latest, "at": "2026-12-11T14:22:00+09:00", "ok_at": ok_at, "error": error},
            "pending": None, "publish": None, "newer": latest is not None and latest > cur, "settings": SET}


def _rel(n, cur, merges=None, notes=True, view=""):
    return {"rel": n, "published": f"2026-12-0{n % 9 + 1}", "source": f"{n:08x}", "installed": n <= cur, "current": n == cur,
            "notes": notes, "merges": merges if notes else None, "view_url": view}


def _pm(issue, sha8, pan=1, title="", team=False):
    return {"issue": issue, "pan": pan, "sha8": sha8, "at": "2026-12-09T04:00:00", "q": 1, "title": title or f"이슈 {issue}",
            "team": team}


@pytest.fixture
def public(monkeypatch):
    box = {"st": _public_st(), "hist": None, "why": "", "pin": ""}
    monkeypatch.setattr(update_page, "_precheck", lambda: box["why"])
    monkeypatch.setattr(update_page, "_pinned", lambda: box["pin"])
    box["hist"] = {"repo_url": "", "current": 80, "latest": 82, "groups": [
        _rel(82, 80, [_pm(20203, "aaaa0001", 2, team=True)]),
        _rel(81, 80, [_pm(2310, "bbbb0002", 1)]),
        _rel(80, 80, [_pm(20203, "cccc0003", 1, team=True)])]}
    monkeypatch.setattr(updateinfo, "cached_or_check", lambda *a, **k: None)
    monkeypatch.setattr(updateinfo, "status", lambda conn=None: box["st"])
    monkeypatch.setattr(updateinfo, "history_public", lambda conn=None: box["hist"])
    monkeypatch.setattr(updateinfo, "install_src", lambda: "/srv/pub-clone")
    monkeypatch.setattr(updateinfo, "_git", _boom)
    monkeypatch.setattr(updateinfo, "_fetch", _boom)
    return box


def test_public_newer_version(public):
    html = update_page.render_page(TOKEN)
    h = _h1(html)
    assert h.group(1) == "새 버전 r82 있음 — 이 관제소는 r80"
    assert "발행 2개 · 이슈 2건이 들어온다" in h.group(2) and "확인 12-11 14:22" in h.group(2)
    assert "당기면 다시 확인" in h.group(2)                                     # 폰 꼬리(판단 25)
    assert 'data-up-go data-pact="up-go"' in html and 'data-pact="up-copy"' not in html
    c = _confirm(html)
    assert "<h3 class=\"up-cft\">r82 로 업데이트</h3>" in c and "발행 2개 · 이슈 2건" in c
    assert "공개 저장소에서 r82 를 받아 이 머신에 설치한다" in c
    assert "cd /srv/pub-clone &amp;&amp; git pull --ff-only &amp;&amp; bin/install --update" in c
    t = _table(html)
    assert "발행 2개 뒤" in t and "r82" in t
    assert "지금 도는 버전" in html and "설치 전" in html
    v = _verdict(html)
    assert v["i"]["20203"][0] == "part" and v["i"]["20203"][2] == "실린 발행: r80(판 1) · r82(판 2)"
    # 팀 연결이 없으면 팀 번호대 줄도 행선지가 없다 — 누름이 시트(판단 45)
    assert 'data-i="20203"' in html and "data-up-sheet><" in html and "팀 서버에서 열기" not in html


def test_public_team_range_rows_open_on_team_server(public):
    public["st"] = _public_st(team=True, team_url="https://team.example/")
    html = update_page.render_page(TOKEN)
    assert 'href="https://team.example/issues/20203" target="_blank"' in html and "팀 서버에서 열기" in html
    assert re.search(r'data-i="2310"[^>]*><button type="button" class="up-row', html)       # 팀 번호대 밖은 시트


def test_public_check_error_marks_only_latest_line(public):
    public["st"] = _public_st(cur=82, latest=82, error="공개 저장소에 닿지 못했다 — timeout", ok_at="2026-12-10T21:05:00+09:00")
    html = update_page.render_page(TOKEN)
    h = _h1(html)
    assert h.group(1) == "최신 버전 확인 못 함 — 공개 저장소에 닿지 못했다"
    assert "까닭: 공개 저장소에 닿지 못했다 — timeout" in h.group(2)
    assert "마지막으로 안 최신 r82(12-10 21:05 확인) · 이 관제소 r82" in h.group(2)   # 마지막으로 안 최신을 그대로 둔다(판단 42)
    rows = re.findall(r"<tr>.*?</tr>", _table(html), re.S)
    here = next(r for r in rows if "이 관제소" in r)
    latest = next(r for r in rows if "최신 발행" in r)
    assert "도는 버전" in here and "확인 못 함" not in here
    assert "확인 못 함" in latest and "cloud_off" in latest
    assert 'data-pact="up-copy"' not in html                                               # 들어올 것이 없다
    assert html.count('data-up-check>') == 2                                     # 폰 본문에도 「업데이트 확인」(판단 25)


def test_public_release_without_notes(public):
    public["st"] = _public_st(cur=82, latest=82)
    public["hist"] = {"repo_url": "https://github.com/o/wd", "current": 82, "latest": 82, "groups": [
        _rel(82, 82, notes=False, view="https://github.com/o/wd/tree/r82"),
        _rel(81, 82, notes=False, view="https://github.com/o/wd/tree/r81")]}
    html = update_page.render_page(TOKEN)
    assert _h1(html).group(1) == "최신 — r82"
    assert html.count("이 발행에는 업데이트 기록이 실리지 않았다") == 2             # 판단 28
    assert 'href="https://github.com/o/wd/tree/r82"' in html and "공개 저장소에서 보기" in html
    assert "공개 발행마다 묶음" in html
    assert "이 관제소의 발행에는 업데이트 기록이 실리지 않아 찾을 수 없다" in html    # 거르기 빈 글(판단 28)


def test_public_team_blocked_says_what_fixes_it(public, monkeypatch):
    public["st"] = _public_st(cur=79, latest=82, team=True, team_url="https://team.example")
    monkeypatch.setattr(update_page, "_team_state", lambda conn: {"state": "blocked", "server": "1.82", "since": "2026-12-11T10:00:00"})
    html = update_page.render_page(TOKEN)
    h = _h1(html)
    assert h.group(1) == "팀 연결이 멈췄다 — 팀 서버가 이 관제소 버전을 받지 않는다"
    assert "팀 서버 r82 · 이 관제소 r79 · 최신 발행 r82 로 올리면 맞는다" in h.group(2)   # 판단 40
    assert "막힘" in _table(html)


def test_unknown_branch(monkeypatch):
    monkeypatch.setattr(updateinfo, "_git", _boom)
    monkeypatch.setattr(updateinfo, "_fetch", _boom)
    html = update_page.render_page(TOKEN)
    assert _h1(html).group(1) == "버전 모름 — 이 관제소가 어느 버전인지 읽지 못했다"
    assert "버전 모름" in _table(html) and 'data-pact="up-copy"' not in html and "<script type=\"application/json\" data-up-verdict>" not in html


# ── 망에 닿는 때 ─────────────────────────────────────────────────────────

def _public_install(dst, n=5):
    (dst / "release.json").write_text(json.dumps({"number": n, "compat": 1, "source": "a" * 40, "published": "2026-12-10"}),
                                      encoding="utf-8")


def test_page_open_does_not_fetch_when_cache_fresh(_iso, monkeypatch):
    _public_install(_iso)
    updateinfo._write_check({"latest": 7, "notes": None, "at": updateinfo._now_iso(), "error": "", "ok_at": updateinfo._now_iso()})
    monkeypatch.setattr(updateinfo, "check_now", _boom)
    monkeypatch.setattr(updateinfo, "_fetch", _boom)
    monkeypatch.setattr(updateinfo, "_git", _boom)
    html = update_page.render_page(TOKEN)
    assert _h1(html).group(1) == "새 버전 r7 있음 — 이 관제소는 r5"


def test_page_open_checks_when_cache_stale(_iso, monkeypatch):
    _public_install(_iso)
    updateinfo._write_check({"latest": 6, "notes": None, "at": "2026-01-01T00:00:00+09:00", "error": "", "ok_at": ""})
    seen = []
    monkeypatch.setattr(updateinfo, "check_now", lambda now=None: seen.append(1) or updateinfo.read_check())
    monkeypatch.setattr(updateinfo, "_git", _boom)
    update_page.render_page(TOKEN)
    assert seen == [1]


# ── POST /update/check ──────────────────────────────────────────────────

def _post(c, token=TOKEN, accept=None):
    data = urllib.parse.urlencode({"token": token} if token else {}).encode()
    hdr = {"Content-Type": "application/x-www-form-urlencoded", **({"Accept": accept} if accept else {})}
    return c.request("POST", update_page.CHECK_PATH, hdr, data)


def test_post_check_runs_check_now_only_for_public(_iso, monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    seen = []
    monkeypatch.setattr(updateinfo, "check_now", lambda now=None: seen.append(1) or {"error": ""})
    with LiveConsole() as c:
        code, h, _b = _post(c)                                   # 버전 모름 — 다시 읽기일 뿐이다
        assert code == 303 and h["location"] == "/update?checked=1" and seen == []
        _public_install(_iso)
        code, h, b = _post(c, accept="application/json")
        assert code == 200 and json.loads(b)["ok"] is True and json.loads(b)["branch"] == "public" and seen == [1]
        for tok in ("", "nope"):
            assert _post(c, token=tok)[0] == 403
        assert seen == [1]


def test_get_update_route_renders(_iso, monkeypatch):
    monkeypatch.setattr(updateinfo, "_git", _boom)
    monkeypatch.setattr(updateinfo, "_fetch", _boom)
    with LiveConsole() as c:
        code, body = c.get("/update?checked=1")
    assert code == 200 and "<h1>버전 모름" in body and "업데이트 확인을 마쳤다" in body


def test_screen_is_in_system_group_without_hotkey():
    paths = [p for p, _l, _i in ui.SUBNAV["/infra"]]
    assert paths.index("/repos") < paths.index("/update") < paths.index("/settings")      # 저장소 뒤·설정 앞(판단 1)
    assert ui.HOTKEY_DEFAULTS["/update"] == "" and ui.GROUP["/update"] == "/infra"


@pytest.mark.parametrize("which", ["author", "public"])
def test_rows_do_not_nest_links_or_buttons(which, request):
    """누르는 줄(`a.up-row`·`button.up-row`) 안에 링크·단추를 두지 않는다 — HTML 파서가 바깥 것을 닫아 줄이 갈라진다."""
    request.getfixturevalue(which)
    html = update_page.render_page(TOKEN)
    assert html.count('class="up-rw"') >= 2
    for m in re.finditer(r'<(a|button)[^>]*class="up-row[^"]*"[^>]*>(.*?)</\1>', html, re.S):
        assert "<a " not in m.group(2) and "<button" not in m.group(2)


# ── 「지금 업데이트」(이슈 #20311) ──────────────────────────────────────

def _rec(kind="author", state="running", step=1, frm="aaaaaaaa", frm_full="a" * 40, to_full="b" * 40, issues=7,
         why="", still="", ended="", age=5):
    """임시 상태 폴더에 실행 기록 하나 — 시작은 `age` 초 전."""
    rec = updaterun.new_run(kind, frm, "bbbbbbbb", issues, frm_full=frm_full, to_full=to_full, now=time.time() - age)
    fields = {"step": step, "state": state, "why": why, "still": still}
    if state != "running":
        fields["ended"] = ended or "2026-12-11T14:00:00+09:00"          # 픽스처 배포 표(13:26) 뒤
        fields["rc"] = 0 if state == "done" else 1
    return updaterun.update(rec["id"], **fields)


def test_go_button_stands_only_when_precheck_passes(author):
    html = update_page.render_page(TOKEN)
    assert _primaries(html) == (1, 1)                                       # 폭마다 채운 주 단추 하나(판단 8)
    assert f'href="{ui.url(update_page.GO_PATH)}" data-up-go data-pact="up-go"' in html
    assert 'data-fab-pact="up-go"' in html                                      # 「이 화면」 칸(판단 25)
    c = _confirm(html)
    assert "<h3 class=\"up-cft\">main bbbbbbbb 로 업데이트</h3>" in c and "이슈 2건 · 머지 2개" in c
    assert "작업 레포 main 을 이 관제소 사본으로 옮겨 설치한다" in c
    assert "도는 이슈 세션은 끊기지 않는다" in c and "명령 보기</summary>" in c
    assert c.index('data-up-x>취소') < c.index('data-up-yes>')                    # 취소가 먼저(첫 포커스)
    # 실행 전 검사에 걸리면 단추 대신 명령(시안 B4) + 꼬리 첫 줄이 까닭
    author["why"] = "이 자리는 systemd 사용자 유닛이 없어 콘솔이 업데이트를 돌리지 못한다"
    html = update_page.render_page(TOKEN)
    assert "data-up-go" not in html.split("<script>")[0] and _primaries(html) == (0, 0)
    assert 'data-pact="up-copy"' in html and "bin/deploy-console" in html
    assert "콘솔이 업데이트를 돌리지 못한다 — 아래 명령을 터미널에서 친다" in _h1(html).group(2)


def test_confirm_form_is_the_hard_op_form(author):
    c = _confirm(update_page.render_page(TOKEN))
    assert '<form method="post" action="/op" class="up-cff" data-up-gof>' in c
    for k, val in (("name", "update-now"), ("confirm", "1"), ("token", TOKEN)):
        assert f'<input type="hidden" name="{k}" value="{val}">' in c


def test_handle_confirm_uses_update_body(author):
    code, body = console.handle_confirm("update-now", token="SRV-TOK")
    assert code == 200 and "main bbbbbbbb 로 업데이트" in body and "들어오는 것" in body and "명령 보기" in body
    assert '<input type="hidden" name="token" value="SRV-TOK">' in body and 'name="confirm" value="1"' in body
    assert f'href="{ui.url(update_page.PATH)}" autofocus>취소' in body and "정말 실행" not in body
    author["why"] = "업데이트가 이미 돌고 있다"
    _c, body = console.handle_confirm("update-now", token="SRV-TOK")
    assert "지금은 돌릴 수 없다 — 업데이트가 이미 돌고 있다" in body


def test_running_record_head_steps_and_band(author):
    rec = _rec(step=2)
    html = update_page.render_page(TOKEN)
    h = _h1(html)
    assert h.group(1) == "업데이트 중 — 2/4 설치"
    assert re.search(r'<p class="up-num" data-up-ago aria-live="off">\d+초 지남</p>', h.group(2))
    assert "다 되면 관제소가 다시 켜지고 이 화면을 새로 읽는다" in h.group(2)
    assert f'data-up-run="{rec["id"]}" data-up-step="2"' in html
    lis = re.findall(r'<li class="([a-z]*)" data-k="(\d)"', html)
    assert lis == [("done", "1"), ("now", "2"), ("", "3"), ("", "4")]
    assert 'data-up-band hidden' in html and "data-up-runk" in html
    assert "data-up-go" not in html.split("<script>")[0] and 'data-pact="up-copy"' not in html and _primaries(html) == (0, 0)
    updaterun.update(rec["id"], step=3)
    html = update_page.render_page(TOKEN)
    assert _h1(html).group(1) == "업데이트 중 — 3/4 다시 켜기"
    assert re.search(r'<div class="up-band" role="status" data-up-band>.*?관제소가 다시 켜지는 중 — 연결을 기다린다</div>', html)


def test_running_record_with_lock_is_not_auto_deploy(author, monkeypatch):
    monkeypatch.setattr(update_page, "_deploying", lambda: True)
    _rec(step=1, age=600)                                     # 오래됐어도 락이 잡혀 있으면 도는 중이다
    assert _h1(update_page.render_page(TOKEN)).group(1) == "업데이트 중 — 1/4 받기"


def test_failed_same_and_partial(author):
    _rec(state="failed", step=2, still="same", why="deploy-console: 헬스 게이트 실패")
    html = update_page.render_page(TOKEN)
    h = _h1(html)
    assert h.group(1) == "업데이트 실패 — 설치 단계에서 멈췄다"
    assert "까닭: deploy-console: 헬스 게이트 실패" in h.group(2)
    assert "도는 버전은 main aaaaaaaa 그대로다 · 다시 시도는 받기부터 다시 돈다" in h.group(2)
    assert "다시 시도" in html and "실행 로그 보기" in html and _primaries(html) == (1, 1)
    assert 'data-fab-pact="up-log"' in html
    lis = re.findall(r'<li class="([a-z]*)" data-k="(\d)"', html)
    assert lis == [("done", "1"), ("bad", "2"), ("", "3"), ("", "4")]
    assert "<template data-up-logt" in html


def test_failed_partial_and_empty_why(author):
    _rec(state="failed", step=4, still="partial", why="")
    h = _h1(update_page.render_page(TOKEN))
    assert h.group(1) == "업데이트 실패 — 확인 단계에서 멈췄다"
    assert "까닭은 실행 로그에 있다" in h.group(2)
    assert "설치가 중간에 멈췄다 — 사본 일부가 바뀌었을 수 있다. 다시 시도하면 처음부터 맞춘다" in h.group(2)


def test_auto_run_that_lost_the_deploy_lock_has_no_fail_head(author):
    rec = _rec(state="failed", step=1, still="same", why="다른 배포가 돌고 있다")
    updaterun.update(rec["id"], cause=updaterun.LOCK)                      # 사람이 누른 것 — 까닭을 보인다
    assert _h1(update_page.render_page(TOKEN)).group(1) == "업데이트 실패 — 받기 단계에서 멈췄다"
    updaterun.update(rec["id"], by=updaterun.AUTO)                         # 저절로 띄운 것 — 실패가 아니다(이슈 #20877)
    assert not _h1(update_page.render_page(TOKEN)).group(1).startswith("업데이트 실패")


def test_failed_hidden_after_a_later_deploy(author):
    _rec(state="failed", step=2, still="same", ended="2026-12-11T10:00:00+09:00")     # 배포 표(13:26)가 더 뒤
    assert _h1(update_page.render_page(TOKEN)).group(1).startswith("배포 전 2건")


def test_run_log_template_marks_stderr(author):
    rec = _rec(state="failed", step=2, still="same")
    with open(updaterun.log_path(rec["id"]), "w", encoding="utf-8") as f:
        f.write("$ bin/deploy-console\nok 줄\n! 오류 <줄>\n= rc 1\n")
    t = re.search(r"<template data-up-logt.*?</template>", update_page.render_page(TOKEN), re.S).group(0)
    assert '<pre class="up-logp" tabindex="0">$ bin/deploy-console\nok 줄\n<span class="up-le">! 오류 &lt;줄&gt;</span>\n= rc 1\n</pre>' in t
    assert "data-up-x>닫기" in t


def test_done_record_tail(author):
    author["st"] = _author_st(merges=0)
    author["st"]["current"]["sha"] = "b" * 40
    author["hist"] = _author_hist(with_pre=False)
    _rec(state="done", step=4)
    h = _h1(update_page.render_page(TOKEN))
    assert h.group(1) == "최신 — main 의 마지막 머지까지 들어와 있다"
    assert "방금 업데이트했다 · 이슈 7건 들어옴" in h.group(2)
    # 다른 버전이 들어왔으면(그 뒤 배포) 꼬리는 걷힌다
    author["st"]["current"]["sha"] = "c" * 40
    assert "방금 업데이트했다" not in _h1(update_page.render_page(TOKEN)).group(2)


def test_public_done_tail_names_received_when_confirm_target_moved(public):
    """#20428 — 확인 창은 r81 이었는데 받는 사이 r82 가 나와 r82 를 깔았다: 꼬리가 실제로 받은 버전을 적는다."""
    public["st"] = _public_st(cur=82, latest=82)
    rec = _rec(kind="public", state="done", step=4, frm="r80", frm_full=80, to_full=82, issues=None)
    updaterun.update(rec["id"], to="r82", planned="r81")
    h = _h1(update_page.render_page(TOKEN))
    assert h.group(1).startswith("최신")
    assert "방금 업데이트했다 · 받은 버전은 확인 창의 r81 보다 새 r82" in h.group(2)


def test_auto_deploy_hides_go(author, monkeypatch):
    monkeypatch.setattr(update_page, "_deploying", lambda: True)
    html = update_page.render_page(TOKEN)
    assert _h1(html).group(1) == "머지 뒤 자동 배포 중" and "data-up-go" not in html.split("<script>")[0]


def test_public_pinned_shows_unpin_command(public):
    public["why"] = "이 설치는 r80 에 고정돼 있다 — 고정을 풀려면 명령으로"
    public["pin"] = "r80"
    html = update_page.render_page(TOKEN)
    assert "data-up-go" not in html.split("<script>")[0]
    assert "cd /srv/pub-clone &amp;&amp; git checkout main &amp;&amp; git pull --ff-only &amp;&amp; bin/install --update" in html
    assert "이 설치는 r80 에 고정돼 있다 — 고정을 풀려면 아래 명령을 터미널에서 친다" in _h1(html).group(2)


def test_public_up_to_date_has_no_go(public):
    public["st"] = _public_st(cur=82, latest=82)
    html = update_page.render_page(TOKEN)
    assert _h1(html).group(1) == "최신 — r82" and "data-up-go" not in html.split("<script>")[0] and _primaries(html) == (0, 0)


def test_other_ops_confirm_unchanged():
    import ops
    ops.add({"x-upd-other": {"tier": "hard", "argv": ["true"], "back": "/infra"}})
    try:
        _c, body = console.handle_confirm("x-upd-other", token="T")
    finally:
        ops.CATALOG.pop("x-upd-other", None)
    assert "정말 실행: x-upd-other" in body and "data-up-gof" not in body


def test_run_route_json(_iso, monkeypatch):
    monkeypatch.setattr(updaterun, "_lock_held", lambda: False)
    rec = _rec(step=2)
    with LiveConsole() as c:
        code, body = c.get(updaterun.RUN_PATH)
    j = json.loads(body)
    assert code == 200 and j["run"]["id"] == rec["id"] and j["running"] is True and "log" not in j


# ── 팀 갈래의 장면(이슈 #20574) — 시안 `specs/2026-12-20-team-install-20569-mockups/update/decisions.md` 3절 ─────────

SHA_SRV, SHA_PUB = "0081f82e" + "0" * 32, "ac10e2af" + "1" * 32
KNOWN = "2026-12-21T07:53:00+09:00"
CHECKED = "2026-12-21T08:53:00+09:00"
PRESS = "누르면 관제소만 다시 켜진다 — 도는 이슈 세션은 끊기지 않는다"
KEEP = "이 관제소 r95 는 그대로 돈다"
EVERY = "30분마다 저절로 다시 묻는다"
NO_NAME = "팀 서버 이름을 찾지 못했다 — 사내망이나 VPN 연결을 본다"
NO_HUB = "github.com 이름을 찾지 못했다 — 인터넷 연결을 본다"


def _team_part(server="ok", take="", **kw):
    return {"commit": SHA_SRV, "own": 97, "known_at": KNOWN if server in ("down", "token") else CHECKED, "server": server,
            "server_error": NO_NAME if server == "down" else "", "take": take, "take_error": NO_HUB if take == "down" else "",
            "public_commit": SHA_PUB if take == "mismatch" else "", **kw}


def _team_st(cur=95, latest=97, server="ok", take="ok", **kw):
    part = _team_part(server, take, **kw)
    return {"branch": "public", "channel": "team", "team": part, "team_url": "https://team.example/wd", "deploy_dir": "/d",
            "current": {"number": cur, "published": "2026-12-18", "source": "7d5e56cd", "compat": 1},
            "latest": {"number": latest, "at": CHECKED, "ok_at": part["known_at"], "error": ""}, "pending": None, "publish": None,
            "newer": latest is not None and latest > cur and take == "ok", "settings": SET}


@pytest.fixture
def team(monkeypatch):
    """팀에 든 공개 설치 — `box["st"]`(상태)·`box["link"]`(팀 연결)·`box["why"]`(실행 전 검사)를 바꾼다."""
    box = {"st": _team_st(), "hist": None, "why": "", "link": "ok"}
    issues = {97: [20203, 2310], 96: [20203, 20204], 95: [2311]}

    def hist(conn=None):
        if box["hist"]:
            return box["hist"]
        st = box["st"]
        cur, latest, take = st["current"]["number"], st["latest"]["number"], (st["team"] or {}).get("take")
        gs = []
        for n in range(max(x for x in (cur, latest) if x is not None), 94, -1):
            known = n <= cur or take == "ok"
            g = _rel(n, cur, [_pm(i, f"{n:04d}{i:05d}"[:8]) for i in issues.get(n, [n])], notes=known)
            gs.append({**g, "ahead": latest is not None and latest < n <= cur})
        return {"repo_url": "https://github.com/o/wd", "current": cur, "latest": latest, "groups": gs}
    monkeypatch.setattr(update_page, "_precheck", lambda: box["why"])
    monkeypatch.setattr(update_page, "_team_state", lambda conn: {"state": box["link"], "server": "1.97"})
    monkeypatch.setattr(updateinfo, "cached_or_check", lambda *a, **k: None)
    monkeypatch.setattr(updateinfo, "status", lambda conn=None: box["st"])
    monkeypatch.setattr(updateinfo, "history_public", hist)
    monkeypatch.setattr(updateinfo, "install_src", lambda: "/srv/wd-team")
    monkeypatch.setattr("teamapi.url", lambda: "https://team.example/wd")
    monkeypatch.setattr(updateinfo, "_git", _boom)
    monkeypatch.setattr(updateinfo, "_fetch", _boom)
    return box


def _body(html):
    """틀(`<template>`)과 스크립트를 뺀 화면."""
    return re.sub(r"<(template|script|style)\b.*?</\1>", "", html, flags=re.S)


def _btns(html, cls):
    """그 자리(`up-acts`·`up-phact`)의 단추 이름을 차례대로 — 주 단추는 앞에 `*`."""
    m = re.search(rf'<div class="{cls}"[^>]*>(.*?)</div>', _body(html), re.S)
    out = []
    for c, inner in re.findall(r'<(?:a|button)[^>]*class="(up-btn[^"]*)"[^>]*>(.*?)</(?:a|button)>', m.group(1) if m else "", re.S):
        out.append(("*" if "up-pri" in c else "") + re.sub(r"<span.*?</span>|<[^>]+>", "", inner, flags=re.S))
    return out


def _lines(html):
    return [re.sub(r"<[^>]+>", "", x).replace(" · 당기면 다시 확인", "") for x in re.findall(r"<p[^>]*>(.*?)</p>", _h1(html).group(2), re.S)]


def _rows(html):
    return {re.sub(r"<[^>]+>", "", c[0]): [re.sub(r'<span class="msr".*?</span>|<[^>]+>', "", x) for x in c[1:]]
            for c in (re.findall(r"<td[^>]*>(.*?)</td>", r, re.S) for r in re.findall(r"<tr>.*?</tr>", _table(html), re.S)) if c}


CHECK, GO = "업데이트 확인", "*지금 업데이트"
COMES = "발행 2개 · 이슈 3건이 들어온다"
SCENES = {
    "t-same": (dict(latest=95, take="", own=95), "ok", "팀 버전과 같다 — r95",
               ["마지막으로 들어온 것 #2311 · 12-09 04:00 머지", "확인 12-21 08:53"], [CHECK], [],
               ["팀과 같음", "r95", "팀 서버도 r95 · 확인 12-21 08:53", ""]),
    "t-new": (dict(), "behind", "팀이 새 버전 r97 을 열었다 — 이 관제소는 r95",
              [PRESS, f"{COMES} · 확인 12-21 08:53"], [CHECK, GO], [GO],
              ["팀보다 발행 2개 뒤", "r97", "팀 서버도 r97 · 확인 12-21 08:53", ""]),
    "t-early": (dict(own=95, commit=""), "ok", "팀이 새 버전 r97 을 열었다 — 이 관제소는 r95",
                [PRESS, "관리자가 먼저 받아 보라고 연 버전이다. 정식 발행본이고, 팀 서버(r95)는 그다음에 올라간다",
                 f"{COMES} · 확인 12-21 08:53"], [CHECK, GO], [GO],
                ["팀보다 발행 2개 뒤", "r97", "관리자가 먼저 엶(팀 서버 r95) · 확인 12-21 08:53", ""]),
    "t-srvoff-new": (dict(server="down"), "ok", "팀 버전 r97 을 받을 수 있다 — 이 관제소는 r95",
                     [PRESS, "팀 서버에는 지금 닿지 않는다. 버전과 커밋은 07:53 에 알려 준 것을 쓰고, 파일은 공개 저장소에서 받는다",
                      f"{COMES} · 확인 시도 12-21 08:53"], [CHECK, GO], [GO],
                     ["팀보다 발행 2개 뒤", "r97", "12-21 07:53 에 마지막으로 앎", "지금은 못 물음"]),
    "t-blocked": (dict(), "blocked", "팀 이슈 맞추기가 멈췄다 — 팀 서버가 이 관제소 r95 를 받지 않는다",
                  ["팀 버전 r97 로 올리면 다시 맞는다. 그때까지 팀 이슈만 멈추고 이 관제소 안의 일은 그대로 된다", PRESS,
                   f"{COMES} · 확인 12-21 08:53"], [CHECK, GO], [GO],
                  ["팀보다 발행 2개 뒤", "r97", "팀 서버도 r97 · 확인 12-21 08:53", ""]),
    "t-blocked-off": (dict(take="down"), "blocked", "팀 이슈 맞추기가 멈췄다 — 팀 서버가 이 관제소 r95 를 받지 않는다",
                      ["팀 버전 r97 로 올려야 맞는데 공개 저장소에 닿지 못했다. 닿으면 「지금 업데이트」가 선다",
                       "그때까지 팀 이슈만 멈추고 이 관제소 안의 일은 그대로 된다", f"까닭: {NO_HUB} · 확인 시도 12-21 08:53"],
                      [CHECK], [CHECK], ["팀보다 발행 2개 뒤", "r97", "팀 서버도 r97 · 확인 12-21 08:53", "아직 못 받음"]),
    "t-srvoff": (dict(latest=95, server="down", take="", own=95), "ok", "팀 서버에 닿지 못했다 — 07:53 까지는 팀 버전과 같았다(r95)",
                 [f"이 관제소 안의 일은 그대로 된다 · {EVERY}", f"까닭: {NO_NAME} · 확인 시도 12-21 08:53"], [CHECK], [CHECK],
                 ["07:53 에는 팀과 같음", "r95", "12-21 07:53 에 마지막으로 앎", "지금은 못 물음"]),
    "t-ghoff": (dict(take="down"), "ok", "팀 버전 r97 을 아직 받을 수 없다 — 공개 저장소에 닿지 못했다",
                [f"버전은 팀 서버가 정하고 파일은 공개 저장소(github.com)에서 받는다 · {KEEP} · {EVERY}",
                 f"까닭: {NO_HUB} · 확인 시도 12-21 08:53"], [CHECK], [CHECK],
                ["팀보다 발행 2개 뒤", "r97", "팀 서버도 r97 · 확인 12-21 08:53", "아직 못 받음"]),
    "t-bothoff": (dict(server="down", take="down"), "ok",
                  "팀 버전 r97 을 아직 받을 수 없다 — 팀 서버와 공개 저장소에 모두 닿지 못했다",
                  [f"{KEEP} · {EVERY}", "까닭: 두 곳의 이름을 모두 찾지 못했다 — 이 PC 의 인터넷 연결을 본다 · 확인 시도 12-21 08:53"],
                  [CHECK], [CHECK], ["팀보다 발행 2개 뒤", "r97", "12-21 07:53 에 마지막으로 앎", "아직 못 받음"]),
    "t-mismatch": (dict(take="mismatch"), "ok", "팀 버전 r97 을 받지 않는다 — 공개 저장소의 r97 이 팀 서버가 알려 준 커밋과 다르다",
                   ["내용이 바뀌었을 수 있어 깔지 않는다. 관제소가 대신 알리지 않으니 「알릴 글 복사」로 팀 관리자에게 보낸다",
                    f"팀 서버 0081f82e · 공개 저장소 ac10e2af · {KEEP} · 확인 12-21 08:53"], [CHECK, "알릴 글 복사"],
                   ["알릴 글 복사", CHECK], ["팀보다 발행 2개 뒤", "r97", "팀 서버도 r97 · 확인 12-21 08:53", "커밋 다름"]),
    "t-missing": (dict(latest=101, take="missing"), "ok", "팀 버전 r101 을 받을 수 없다 — 공개 저장소에 그 발행이 없다",
                  ["팀 관리자가 번호를 고치거나 그 발행이 올라오면 이어진다. 관제소가 대신 알리지 않으니 「알릴 글 복사」로 팀 관리자에게 "
                   "보낸다", f"{KEEP} · 확인 12-21 08:53"], [CHECK, "알릴 글 복사"], ["알릴 글 복사", CHECK],
                  ["팀보다 뒤", "r101", "관리자가 먼저 엶(팀 서버 r97) · 확인 12-21 08:53", "발행 없음"]),
    "t-unknown": (dict(latest=None, server="none", take="", own=None, commit="", known_at=""), "ok",
                  "팀 버전을 아직 모른다 — 팀 서버가 알려 준 버전이 없다",
                  ["팀 서버가 정식 발행본으로 돌지 않으면 번호를 주지 않는다 · 며칠째 그대로면 「알릴 글 복사」로 팀 관리자에게 보낸다",
                   f"{KEEP} · {EVERY} · 확인 12-21 08:53"], [CHECK, "알릴 글 복사"], [CHECK, "알릴 글 복사"],
                  ["팀과 견줄 수 없음", "모름", "팀 서버가 안 알려 줌 · 확인 12-21 08:53", ""]),
    "t-ahead": (dict(cur=100, latest=95, take="", own=95), "ok", "팀 버전보다 앞선 버전 — 이 관제소 r100, 팀 버전 r95",
                ["지금 할 일은 없다. 버전은 낮추지 않고, 팀 버전이 r100 을 넘으면 「지금 업데이트」가 다시 선다", "확인 12-21 08:53"],
                [CHECK], [], ["팀보다 발행 5개 앞", "r95", "팀 서버도 r95 · 확인 12-21 08:53", ""]),
    "t-token": (dict(latest=95, server="token", take="", own=95), "token", "팀 연결이 끊겼다 — 업데이트와 팀 이슈 맞추기가 멈췄다",
                ["연결 토큰이 폐기됐거나 팀 서버에서 이 사람이 꺼졌다 · 이 관제소 안의 이슈와 세션은 그대로 된다",
                 "포털에서 명령을 받아 관제소를 돌리는 PC 의 터미널에 붙인 뒤 「업데이트 확인」을 누른다 · 혼자 쓰려면 아래 「업데이트 기준」"],
                [CHECK, "*포털에서 설치 명령 받기"], ["*포털에서 설치 명령 받기", CHECK],
                ["팀과 견줄 수 없음", "r95", "12-21 07:53 에 마지막으로 앎", "연결이 끊겨 못 물음"]),
}


@pytest.mark.parametrize("name", list(SCENES))
def test_team_scene(team, name, monkeypatch):
    kw, link, h, lines, acts, phone, rows = SCENES[name]
    team["st"], team["link"] = _team_st(**kw), link
    monkeypatch.setattr(update_page, "_now", lambda: "2026-12-21T08:54:00+09:00")
    html = update_page.render_page(TOKEN)
    assert _h1(html).group(1) == h
    assert _lines(html) == lines
    assert _btns(html, "up-acts") == acts and _btns(html, "up-phact") == phone
    t = _rows(html)
    assert [t["이 관제소"][2], *t["팀 버전"]] == rows
    assert "최신 발행" not in t and "팀 서버" not in t                              # 같은 값을 두 줄에 적지 않는다(결정 8)
    b = _body(html)
    assert 'class="sinkband"' not in b and 'class="stalechip' not in b             # 이 화면 위에는 팀 띠가 없다(결정 16)
    assert "팀 — " in b and ('<details class="up-chf" open>' in b) == (name == "t-token")     # 결정 5
    assert ("<template data-up-confirm" in html) == (GO in acts)


def test_team_ghoff_history_and_missing_history(team):
    team["st"] = _team_st(take="down")
    html = update_page.render_page(TOKEN)
    assert html.count("이 발행의 기록을 받지 못했다 — 공개 저장소에 닿으면 실린다") == 2       # r97·r96
    for take, latest, note in (("mismatch", 97, "r97 의 커밋이 팀 서버가 알려 준 것과 달라 설치 전 발행의 기록은 보이지 않는다"),
                               ("missing", 101, "r101 은 공개 저장소에 없어 기록도 없다")):
        team["st"] = _team_st(take=take, latest=latest)
        html = update_page.render_page(TOKEN)
        assert note in html and 'data-up-g="r97"' not in html and 'data-up-g="r95"' in html
        assert "발행 r95~r95 · 발행마다 묶음" in html
        assert "이 관제소 r95 까지의 기록만 안다 — 머지됐어도 다음 발행 전이면 여기 없다" in html


def test_team_history_overlap_ahead_and_miss(team):
    html = update_page.render_page(TOKEN)
    assert "발행 r95~r97 · 발행마다 묶음 · 두 발행에 겹친 이슈 1건은 한 번만 센다" in html
    assert "팀 버전 r97 까지의 기록만 안다 — 머지됐어도 팀이 그 발행을 열기 전이면 여기 없다" in html
    team["st"] = _team_st(cur=97, latest=95, take="")
    html = update_page.render_page(TOKEN)
    assert html.count(" · 팀은 아직 안 엶") == 2 and "이 관제소 r97 까지의 기록만 안다" in html


@pytest.mark.parametrize("commit,public,head,line", [
    ("", SHA_PUB, "공개 저장소의 r97 이 이 PC 가 전에 받은 r97 과 다르다", "팀 서버의 커밋은 모름 · 공개 저장소 ac10e2af"),
    (SHA_SRV, "", "공개 저장소의 r97 이 이 PC 가 전에 받은 r97 과 다르다", "팀 서버 0081f82e · 공개 저장소의 커밋은 읽지 못함"),
    (SHA_SRV, SHA_SRV, "공개 저장소의 r97 이 이 PC 가 전에 받은 r97 과 다르다", "팀 서버와 공개 저장소는 모두 0081f82e"),
    ("", "", "공개 저장소의 r97 이 이 PC 가 전에 받은 r97 과 다르다", "두 커밋은 모두 모름"),
])
def test_team_mismatch_never_says_equal_or_empty_commits_differ(team, commit, public, head, line):
    team["st"] = _team_st(take="mismatch", commit=commit, public_commit=public)
    html = update_page.render_page(TOKEN)
    assert _h1(html).group(1) == f"팀 버전 r97 을 받지 않는다 — {head}"
    assert _lines(html)[1].startswith(line + f" · {KEEP}")
    tell = re.search(r'data-up-copy="(관제소 팀 버전[^"]*)"', html).group(1)
    assert "팀 서버가 알려 준 커밋과 다릅니다" not in tell and "커밋은 ," not in tell and "커밋은  " not in tell


def test_team_tell_texts(team):
    def tell():
        return re.search(r'data-up-copy="(관제소[^"]*)"', update_page.render_page(TOKEN)).group(1)
    team["st"] = _team_st(take="mismatch")
    assert tell() == ("관제소 팀 버전 r97 을 받지 못합니다. 팀 서버가 알려 준 커밋은 0081f82e, 공개 저장소 r97 의 커밋은 ac10e2af 입니다. "
                      "제 관제소는 r95 이고 12-21 08:53 에 확인했습니다.")
    team["st"] = _team_st(take="missing", latest=101)
    assert tell() == ("관제소 팀 버전 r101 을 받지 못합니다. 공개 저장소에 r101 발행이 없습니다. "
                      "제 관제소는 r95 이고 12-21 08:53 에 확인했습니다.")
    team["st"] = _team_st(latest=None, server="none", take="", own=None)
    assert tell() == ("관제소가 팀 버전을 받지 못합니다. 팀 서버가 버전 번호를 주지 않습니다. "
                      "제 관제소는 r95 이고 12-21 08:53 에 확인했습니다.")


def test_team_unknown_when_server_never_answered(team):
    team["st"] = _team_st(latest=None, server="down", take="", own=None, known_at="")
    html = update_page.render_page(TOKEN)
    assert _h1(html).group(1) == "팀 버전을 아직 모른다 — 팀 서버에 아직 닿은 적이 없다"
    assert _lines(html)[0] == f"까닭: {NO_NAME}"
    team["st"] = {**_team_st(latest=None), "team": None}                       # 아직 한 번도 안 물었다
    assert _h1(update_page.render_page(TOKEN)).group(1) == "팀 버전을 아직 모른다 — 아직 묻지 않았다"


def test_team_auto_check_off_says_so(team):
    team["st"] = {**_team_st(take="down"), "settings": {"auto_check": False, "check_every": 30}}
    html = update_page.render_page(TOKEN)
    assert "저절로 확인이 꺼져 있다 — 업데이트 확인을 누른다" in _h1(html).group(2) and EVERY not in html


def test_team_local_cause_is_not_called_unreachable(team):
    """못 받는 까닭이 이 PC 에 있으면 「공개 저장소에 닿지 못했다」고 하지 않는다."""
    team["st"] = _team_st(take="down", take_error="디스크가 가득 찼다 — 자리를 비운다")
    assert _h1(update_page.render_page(TOKEN)).group(1) == "팀 버전 r97 을 아직 받을 수 없다 — 디스크가 가득 찼다"


def test_team_command_scene(team):
    """`t-cmd` — 콘솔이 못 돌리는 자리: 누르기 전 줄 대신 까닭, 단추 대신 명령 한 줄."""
    team["why"] = "이 자리는 systemd 사용자 유닛이 없어 콘솔이 업데이트를 돌리지 못한다"
    html = update_page.render_page(TOKEN)
    assert _h1(html).group(1) == "팀이 새 버전 r97 을 열었다 — 이 관제소는 r95"
    assert _lines(html) == [f"{team['why']} — 관제소를 돌리는 PC 의 터미널에서 아래 명령을 친다", f"{COMES} · 확인 12-21 08:53"]
    assert _btns(html, "up-acts") == [CHECK] and _btns(html, "up-phact") == []
    assert '<code class="up-code">cd /srv/wd-team &amp;&amp; <span class="up-nb">bin/install --update</span></code>' in html and "git pull" not in _body(html)
    assert "지금 업데이트는 터미널에서 — 관제소가 다시 켜진다" in html and "<template data-up-confirm" not in html


def test_team_confirm_says_what_is_compared(team):
    c = _confirm(update_page.render_page(TOKEN))
    assert "r97 로 업데이트" in c and "발행 2개 · 이슈 3건" in c
    assert "공개 저장소에서 r97 을 받고, 팀 서버가 알려 준 커밋과 같은지 본 뒤 이 PC 에 설치한다" in c
    assert "cd /srv/wd-team &amp;&amp; bin/install --update" in c
    team["st"] = _team_st(server="down")
    assert "팀 서버가 07:53 에 알려 준 커밋과 같은지 본 뒤" in _confirm(update_page.render_page(TOKEN)).replace("12-21 ", "")
    team["st"] = _team_st(own=95, commit="")
    assert ("공개 저장소에서 r97 을 받아 이 PC 에 설치한다. 팀 서버가 아직 r97 의 커밋을 몰라 견주지 않는다"
            in _confirm(update_page.render_page(TOKEN)))


def _team_rec(**kw):
    return _rec(**{"kind": "public", "frm": "r95", "frm_full": 95, "to_full": 97, "issues": 3, **kw})


def _named(rec, **kw):
    return updaterun.update(rec["id"], **{"to": "r97", "channel": "team", **kw})


def test_team_running_and_done(team):
    rec = _named(_team_rec(step=1))
    html = update_page.render_page(TOKEN)
    assert _h1(html).group(1) == "업데이트 중 — 1/4 받기"
    assert _lines(html)[1:] == ["이 화면을 닫아도 계속된다 · 중간에 멈출 수는 없다", "다 되면 관제소가 다시 켜지고 이 화면을 새로 읽는다"]
    assert _btns(html, "up-acts") == [] and _rows(html)["이 관제소"][2] == "업데이트 중" and _rows(html)["팀 버전"][2] == ""
    updaterun.update(rec["id"], state="done", step=4, rc=0, ended="2026-12-21T08:50:00+09:00")
    team["st"] = _team_st(cur=97, take="")
    html = update_page.render_page(TOKEN)
    assert _h1(html).group(1) == "팀 버전과 같다 — r97"
    assert _lines(html) == ["방금 업데이트했다 · 이슈 3건 들어옴", "확인 12-21 08:53"]


def test_last_took_comes_from_last_done_record(team):
    """「지난번에는 n초 걸렸다」(결정 22) — 마지막으로 **끝난** 기록이고, 실패한 기록이나 없는 기록은 말하지 않는다."""
    a = _named(_team_rec(step=4, state="done", age=7200))
    updaterun.update(a["id"], started="2026-12-15T10:00:00+09:00", ended="2026-12-15T10:00:07+09:00")
    html = update_page.render_page(TOKEN)
    assert _lines(html)[0] == f"{PRESS} · 지난번에는 7초 걸렸다" and "지난번에는 7초 걸렸다." in _confirm(html)
    updaterun.update(a["id"], ended="2026-12-15T10:02:05+09:00")
    assert "지난번에는 2분 5초 걸렸다" in _h1(update_page.render_page(TOKEN)).group(2)
    updaterun.update(a["id"], state="failed", step=1, still="same", ended="2026-12-15T10:00:07+09:00")
    assert "지난번에는" not in update_page.render_page(TOKEN)


# ── 실패 네 단계(결정 23) ────────────────────────────────────────────────

FAILS = {
    "t-fail1": (dict(step=1, still="same", why=NO_HUB), {}, "받기",
                [f"까닭: {NO_HUB}", "바뀐 것이 없다. 도는 버전은 r95 그대로다 · 다시 시도는 받기부터 다시 돈다"], "팀보다 발행 2개 뒤"),
    "t-fail2": (dict(step=2, still="partial", why="rsync: write failed: No space left on device (28)"), {}, "설치",
                ["까닭: 디스크가 가득 찼다 — 자리를 비운다", "아직 다시 켜지 않아 r95 로 돌고 있지만 파일 일부가 바뀌었을 수 있다 · "
                 "까닭을 고치고 다시 시도하면 처음부터 맞춘다"], "설치를 마치지 못함"),
    "t-fail2-same": (dict(step=2, still="same", why="아무 줄"), {}, "설치",
                     ["까닭: 아무 줄", "바뀐 것이 없다. 도는 버전은 r95 그대로다 · 다시 시도는 받기부터 다시 돈다"], "팀보다 발행 2개 뒤"),
    "t-fail3": (dict(step=3, still="partial", why="관제소가 200 으로 답하지 않는다(http://x/ → 응답 없음) — journalctl --user -u console"),
                dict(cur=97, take=""), "다시 켜기",
                ["까닭: 관제소가 90초 안에 답하지 않았다", "그 뒤에 켜져 지금은 r97 로 돈다. 설치를 끝까지 마치지 못했으니 "
                 "다시 시도하면 처음부터 맞춘다"], "설치를 마치지 못함"),
    "t-fail4": (dict(step=4, still="same", why="다시 잰 버전이 목표와 다르다"), {}, "확인",
                ["까닭: 다시 잰 버전이 목표와 다르다 — 목표 r97, 지금 r95", "도는 버전은 r95 그대로다 · 다시 시도는 받기부터 다시 돈다"],
                "팀보다 발행 2개 뒤"),
}


@pytest.mark.parametrize("name", list(FAILS))
def test_team_failures_say_what_is_left(team, name):
    kw, st, step, lines, pill = FAILS[name]
    team["st"] = _team_st(**st)
    _named(_team_rec(state="failed", **kw))
    html = update_page.render_page(TOKEN)
    assert _h1(html).group(1) == f"업데이트 실패 — {step} 단계에서 멈췄다" and _lines(html) == lines
    assert _btns(html, "up-acts") == _btns(html, "up-phact") == ["실행 로그 보기", "*다시 시도"]
    assert _rows(html)["이 관제소"][2] == pill and _rows(html)["팀 버전"][2] == ""


def test_failed_install_draws_the_version_still_running(team):
    """설치 단계에서 멈추면 사본의 번호는 이미 새것일 수 있다 — 도는 것은 출발 버전이다(decisions.md 9절)."""
    team["st"] = _team_st(cur=97, take="")
    _named(_team_rec(state="failed", step=2, still="partial", why="x"))
    html = update_page.render_page(TOKEN)
    assert _rows(html)["이 관제소"][0] == "r95" and "아직 다시 켜지 않아 r95 로 돌고 있지만" in _h1(html).group(2)
    assert re.search(r'data-up-g="r95".*?지금 도는 버전', html, re.S) and "발행 2개 · 이슈 3건" in _confirm(html)
    # 실행기가 끝을 못 적고 멈췄으면(머신이 다시 켜졌을 수 있다) 「아직 다시 켜지 않아」라고 하지 않는다
    updaterun.update(updaterun.latest()["id"], why=updaterun.DEAD_WHY)
    html = update_page.render_page(TOKEN)
    assert "아직 다시 켜지 않아" not in html and "설치가 중간에 멈췄다" in _h1(html).group(2)


def test_mismatch_failure_goes_to_the_mismatch_scene(team):
    team["st"] = _team_st(take="mismatch")
    rec = _named(_team_rec(state="failed", step=1, still="same", why="커밋 다름"), cause="mismatch")
    html = update_page.render_page(TOKEN)
    assert _h1(html).group(1).startswith("팀 버전 r97 을 받지 않는다")
    assert _lines(html)[0].startswith("업데이트를 받기 단계에서 멈췄다. 내용이 바뀌었을 수 있어 깔지 않는다")
    assert _btns(html, "up-acts") == [CHECK, "알릴 글 복사"] and "다시 시도" not in _body(html)
    team["st"] = _team_st()                                                       # 관리자가 고친 뒤 — 여느 새 버전이다
    html = update_page.render_page(TOKEN)
    head = _body(html).replace(_runs_box(html).group(0), "")                       # 「설치 기록」은 지난 실패를 남긴다(#20877)
    assert _btns(html, "up-acts") == [CHECK, GO] and "단계에서 멈췄다" not in head
    assert rec["cause"] == "mismatch"


def test_failed_retry_that_cannot_work_is_not_offered(team):
    """실패한 뒤 지금도 받을 수 없으면(실행 전 검사가 막는다) 안 될 단추도, 같은 까닭으로 멈출 명령도 세우지 않고 확인을 세운다."""
    team["st"], team["why"] = _team_st(take="down"), "팀 버전 r97 을 아직 받을 수 없다"
    _named(_team_rec(state="failed", step=1, still="same", why=NO_HUB))
    html = update_page.render_page(TOKEN)
    assert _btns(html, "up-acts") == _btns(html, "up-phact") == ["실행 로그 보기", CHECK]
    assert "bin/install --update" not in _body(html) and "<template data-up-confirm" not in html
    assert _lines(html)[-1] == ("지금은 다시 시도할 수 없다(공개 저장소에 닿지 못했다) · 고친 뒤 「업데이트 확인」을 누르면 「다시 시도」가 선다")
    # 팀 버전을 모르면 손 명령이 깔린 버전으로 다시 맞춘다 — 명령과 확인을 함께 세운다
    team["st"], team["why"] = _team_st(latest=None, server="none", take="", own=None), "팀 버전을 아직 모른다"
    html = update_page.render_page(TOKEN)
    assert _btns(html, "up-acts") == ["실행 로그 보기", CHECK] and "bin/install --update" in _body(html)
    assert _lines(html)[0] == "팀 버전을 아직 모른다. 관제소를 돌리는 PC 의 터미널에서 아래 명령을 쳐도 된다"


def test_fail_texts_reach_public_and_author(public, monkeypatch):
    public["st"] = _public_st(cur=80, latest=82)
    _rec(kind="public", state="failed", step=1, still="same", frm="r80", frm_full=80, to_full=82,
         why="fatal: unable to access 'https://github.com/o/wd/': Could not resolve host: github.com")
    html = update_page.render_page(TOKEN)
    assert _lines(html) == [f"까닭: {NO_HUB}", "바뀐 것이 없다. 도는 버전은 r80 그대로다 · 다시 시도는 받기부터 다시 돈다"]


# ── 90초 넘게 안 켜질 때(결정 24) ─────────────────────────────────────────

def _runk(html):
    return json.loads(re.search(r'<script type="application/json" data-up-runk>(.*?)</script>', html, re.S).group(1))


@pytest.mark.parametrize("which,cmd,tail", [
    ("team", "cd /srv/wd-team &amp;&amp; bin/install --update", "journalctl --user -u console 의 끝 줄을 팀 관리자에게 보낸다"),
    ("public", "cd /srv/pub-clone &amp;&amp; git pull --ff-only &amp;&amp; bin/install --update", "journalctl --user -u console 의 끝 줄을 본다"),
    ("author", "bin/deploy-console", "journalctl --user -u console 의 끝 줄을 본다")])
def test_stuck_words_are_carried_with_the_running_page(which, cmd, tail, request):
    request.getfixturevalue(which)
    (_rec(step=3) if which == "author" else _team_rec(step=3))
    k = _runk(update_page.render_page(TOKEN))["stuck"]
    assert k["after"] == 90 and k["h"] == "관제소가 아직 켜지지 않았다 — 3/4 다시 켜기"
    assert k["p"][0] == "90초 넘게 답이 없다 · 이 화면은 계속 물어보고, 켜지면 저절로 새로 읽는다"
    assert k["p"][1] == ("도는 이슈 세션은 그대로다. 관제소를 돌리는 PC 의 터미널에서 아래 명령을 치면 처음부터 다시 맞춘다")
    assert k["p"][2] == f"그래도 안 켜지면 {tail}"
    assert "터미널에서 다시 맞추기" in k["cmd"] and cmd in k["cmd"] and "명령 복사" in k["cmd"]
    assert "report_problem" in k["icon"] and k["cls"] == "up-k-bad"


# ── 업데이트 기준·다섯 줄·확인 창(혼자 쓰는 관제소도 받는다) ───────────────

def test_public_basis_and_five_rows(public):
    rows = [_pm(3000 + i, f"dddd{i:04d}") for i in range(7)]
    public["st"] = _public_st(cur=82, latest=82)
    public["hist"] = {"repo_url": "", "current": 82, "latest": 82, "groups": [_rel(82, 82, rows)]}
    html = update_page.render_page(TOKEN)
    b = _body(html)
    assert _h1(html).group(1) == "최신 — r82"
    assert "혼자 쓴다 — 공개 저장소의 최신 발행을 받는다" in b and "팀에 들려면" in b and "watchdog team leave" not in b
    assert b.count("data-up-rest") == 2 and "2건 더" in b                            # 결정 30
    assert "최신 발행" in _rows(html) and "팀 버전" not in _rows(html)


def test_author_has_no_basis_group(author):
    assert "업데이트 기준" not in _body(update_page.render_page(TOKEN))


def test_confirm_lines_for_everyone(author):
    c = _confirm(update_page.render_page(TOKEN))
    for t in ("관제소만 다시 켜진다. 화면이 잠깐 끊겼다가 저절로 새로 읽힌다.",
              "관제소가 직접 쓰던 글(팀원 요청의 답 초안, 이슈 요약)은 멈춘다",
              "실패하면 멈춘 단계와 까닭이 이 화면에 남고, 다시 시도하면 처음부터 맞춘다.", "올린 버전은 낮출 수 없다."):
        assert t in c
    assert "도는 버전은 그대로다" not in c                                           # 2·3단계에서 틀린 말이었다


def test_left_console_does_not_speak_of_the_team_server(public, monkeypatch):
    """떠난 관제소는 팀 서버에 묻지 않는다 — 멎은 팀 연결 상태를 머리와 표에 올리지 않는다."""
    public["st"] = _public_st(cur=82, latest=82, team=True, team_url="https://team.example")
    monkeypatch.setattr(update_page, "_team_state", lambda conn: {"state": "blocked", "server": "1.82"})
    monkeypatch.setattr(update_page, "_left", lambda conn: True)
    html = update_page.render_page(TOKEN)
    assert _h1(html).group(1) == "최신 — r82" and "팀 서버" not in _rows(html)


def test_newer_public_counts_by_number_past_the_history_window():
    """기록은 최근 30 발행만 든다 — 더 뒤처진 관제소에서 머리의 「발행 N개」가 표의 「N개 뒤」와 어긋나지 않고, 모자란 이슈 수는 말하지 않는다(#20574)."""
    def v(cur, latest):
        gs = [{"rel": n, "notes": True, "merges": [{"issue": n}]} for n in range(latest, max(0, latest - 30), -1)]
        return {"st": {"current": {"number": cur}}, "hist": {"groups": gs}}
    assert update_page._newer_public(v(7, 40)) == (33, None)
    assert update_page._newer_public(v(10, 40)) == (30, 30)
    assert update_page._newer_public(v(38, 40)) == (2, 2)
    assert update_page._newer_public(v(40, 40)) == (0, 0)


# ── 저절로 깔기 한 줄과 설치 기록(이슈 #20877) ────────────────────────────

def _auto_line(html):
    return re.search(r'<p class="up-auto [^"]*">.*?</p>', html, re.S)


def _runs_box(html):
    return re.search(r'<h2 class="up-h2">설치 기록</h2><div class="up-al">.*?</div></div>', html, re.S)


def _runs_rows(html):
    box = _runs_box(html)
    return [re.sub(r"<[^>]+>", "|", re.sub(r'<span class="msr[^>]*>[^<]*</span>', "", r))
            for r in re.findall(r'<div class="up-ar">(.*?)</div>', box.group(0), re.S)] if box else []


def _done_at(n, frm, to, ended, **fields):
    """끝난 실행 기록 하나 — `n` 이 클수록 새것이다."""
    now = 1_790_000_000 + n * 1000
    rec = updaterun.new_run("public", frm, to, fields.pop("issues", None), now=now)
    return updaterun.update(rec["id"], **{"state": "done", "step": 4, "ended": ended, **fields})


def _local(iso):
    return datetime.datetime.fromisoformat(iso).astimezone().strftime("%m-%d %H:%M")


def test_collect_carries_auto_line_and_runs(public, monkeypatch):
    got = ("저절로 깔기 켜짐", "03:00~05:00", "check_circle", "up-k-ok")
    monkeypatch.setattr(autoupdate, "line", lambda conn, st, now=None: got)
    monkeypatch.setattr(updaterun, "history", lambda *a, **k: [{"id": "x"}])
    v = update_page.collect(None)
    assert v["auto"] == got and v["runs"] == [{"id": "x"}]

    def boom(*a, **k):
        raise RuntimeError("못 읽음")
    monkeypatch.setattr(autoupdate, "line", boom)
    monkeypatch.setattr(updaterun, "history", boom)
    v = update_page.collect(None)
    assert v["auto"] is None and v["runs"] == []


def test_public_auto_line_off_leads_to_the_settings_group(public):
    html = update_page.render_page(TOKEN)
    line = _auto_line(html)
    assert line.group(0).startswith('<p class="up-auto up-k-wait">')
    assert "cloud_off" in line.group(0)
    assert "<b>저절로 깔기 꺼짐</b> · 설정에서 켠다" in line.group(0)
    assert 'href="/settings#sec-g-update">설정</a>' in line.group(0)
    assert html.index('data-up-head') < line.start() < html.index('<table class="up-vt">')   # 머리 아래 한 줄
    assert 'id="sec-g-update"' in settings_page.render_page(TOKEN)                           # 링크가 닿는 자리


def test_auto_line_without_a_tail_has_no_dot_and_escapes(public, monkeypatch):
    monkeypatch.setattr(autoupdate, "line",
                        lambda conn, st, now=None: ("r82 는 <01-01> 에 저절로 깐다", "", "check_circle", "up-k-ok"))
    line = _auto_line(update_page.render_page(TOKEN)).group(0)
    assert "<b>r82 는 &lt;01-01&gt; 에 저절로 깐다</b></span>" in line and " · " not in line


def test_auto_line_is_hidden_while_an_update_runs(public, monkeypatch):
    monkeypatch.setattr(update_page, "_deploying", lambda: True)
    assert not _auto_line(update_page.render_page(TOKEN))


def test_author_has_no_auto_line(author):
    assert not _auto_line(update_page.render_page(TOKEN))


def test_install_runs_section(public):
    assert not _runs_box(update_page.render_page(TOKEN))                            # 기록이 없으면 절이 없다
    _done_at(1, "r7", "r8", "2026-12-20T18:02:00+09:00")
    _done_at(2, "r8", "r9", "2026-12-24T03:10:00+09:00", state="failed", step=2, by="auto",
             why="OSError: [Errno 28] No space left on device")
    _done_at(3, "r9", "r10", "2026-12-27T13:20:00+09:00", state="failed", step=1, by="auto", cause="lock",
             why="다른 배포가 돌고 있다")
    _done_at(4, "r10", "r13", "2027-01-01T03:05:00+09:00", by="auto", issues=24)
    html = update_page.render_page(TOKEN)
    rows = [[c for c in r.split("|") if c.strip()] for r in _runs_rows(html)]
    assert rows == [
        [_local("2027-01-01T03:05:00+09:00"), "r10 → r13", "저절로", "끝남", "이슈 24건"],
        [_local("2026-12-27T13:20:00+09:00"), "r9 → r10", "저절로", "물러남", "다른 배포가 돌고 있었다"],
        [_local("2026-12-24T03:10:00+09:00"), "r8 → r9", "저절로", "실패", "설치 단계에서 멈췄다 · 디스크가 가득 찼다 — 자리를 비운다"],
        [_local("2026-12-20T18:02:00+09:00"), "r7 → r8", "직접", "끝남"]]
    # 버전 표와 「업데이트 기준」 아래, 업데이트 기록 위
    assert html.index('<table class="up-vt">') < html.index("업데이트 기준</h2>") < html.index("설치 기록</h2>") \
        < html.index("업데이트 기록 <span")


def test_install_runs_escape_the_reason_and_show_on_author_too(author):
    rec = _rec(state="failed", step=3, why="bad <script> here")
    html = update_page.render_page(TOKEN)
    box = _runs_box(html).group(0)
    assert "다시 켜기 단계에서 멈췄다 · bad &lt;script&gt; here" in box and "<script>" not in box
    assert rec["from"] in box and "직접" in box
    assert html.index("설치 기록</h2>") < html.index("업데이트 기록 <span")
