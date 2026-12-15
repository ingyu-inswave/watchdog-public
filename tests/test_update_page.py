"""업데이트 화면 `/update`(이슈 #20310 작업 나) — `update_page` 와 `POST /update/check`.

갈래마다의 머리 상태 한 줄·버전 표·업데이트 기록(시안 #20253 판 4 판단 1~57·69~80): (A) 배포 전 있음·최신·자동 배포 중, (B) 새 버전·확인 못 함
(최신 발행 줄에만 「확인 못 함」, 판단 42)·기록 없는 발행(판단 28)·팀 막힘, 버전 모름. 「명령 복사」는 판단 8(들어올 것이 있고 업데이트가
돌지 않는다)일 때만. 화면을 열면 저장값이 10분 안이면 망에 닿지 않고, 「업데이트 확인」은 (B)에서만 `check_now` 를 부른다.
읽기 재료는 `updateinfo` 를 갈아 끼워 정하고, 망·git 에 닿는 자리는 넘어지게 둔다. 상태 폴더·배포 자리는 임시 자리다.

「지금 업데이트」(이슈 #20311): 단추는 판단 8 자리이고 실행 전 검사가 빈 글일 때만 선다(검사는 `box["why"]` 로 갈아 끼운다). 진행·실패·
성공 꼬리는 임시 상태 폴더에 진짜 실행 기록(`updaterun.new_run`·`update`)을 써서 잰다. 확인 창 = hard op 확인 폼(판단 59)."""
import json
import re
import urllib.parse

import time

import pytest

import config
import console
import deploymark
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
    assert "도는 세션은 끊기지 않는다" in c and "<summary>명령 보기</summary>" in c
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
