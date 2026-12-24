"""링크 처리기(`bin/console-app-open`)의 `--domain` 과 설치기(`bin/install-console-app`)의 도메인 인자(이슈 #20149 판 2).

`--domain` 이 없는 처리기는 `tests/test_pwa.py` 「xdg 핸들러」가 잰다. 여기는 계획의 표 한 칸씩, 재는 시한(0.5초), 그리고 설치기를
가짜 홈에서 끝까지 돌린 결과다. 설치기 시험은 `sudo`·`xdg-mime` 을 가짜로 바꿔 이 머신의 설정에 닿지 않는다."""
import http.server
import importlib.machinery
import importlib.util
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.request

import pytest

import notify
import teamapi
import tracker
from server import app as server_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HANDLER = os.path.join(ROOT, "bin", "console-app-open")
INSTALLER = os.path.join(ROOT, "bin", "install-console-app")
ORIGIN = "https://192.0.2.8:8097"
LEGACY = "http://" + ORIGIN[len("https://"):]
TEAM = "https://team.example/watchdog"
DOMAIN = TEAM + "/c/alice"
DIRECT_ID, DOMAIN_ID = "a" * 32, "b" * 32
TICKET = "/~" + "0123456789abcdef" * 2


def _load():
    loader = importlib.machinery.SourceFileLoader("console_app_open_domain", HANDLER)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("console_app_open_domain", loader))
    loader.exec_module(mod)
    return mod


def _shortcut(apps, app_id, base, profile):
    """Chrome 이 앱을 깔며 만드는 바로가기 파일 — 주소는 「바로가기」 동작의 Exec 줄에만 있다."""
    arg = f'"--profile-directory={profile}"' if " " in profile else f"--profile-directory={profile}"
    chrome = f"/opt/google/chrome/google-chrome {arg} --app-id={app_id}"
    os.makedirs(apps, exist_ok=True)
    with open(os.path.join(apps, f"chrome-{app_id}-{profile.replace(' ', '_')}.desktop"), "w", encoding="utf-8") as f:
        f.write(f"[Desktop Entry]\nName=관제소\nExec={chrome}\nActions=--;\n\n[Desktop Action --]\nName=작업\n"
                f"Exec={chrome} --app-launch-url-for-shortcuts-menu-item={base}/issues\n")


def _direct(url, profile="Default"):
    return ["google-chrome", f"--profile-directory={profile}", f"--app-id={DIRECT_ID}",
            f"--app-launch-url-for-shortcuts-menu-item={url}"]


def _domain(url, profile="Profile 1"):
    return ["google-chrome", f"--profile-directory={profile}", f"--app-id={DOMAIN_ID}",
            f"--app-launch-url-for-shortcuts-menu-item={url}"]


def _tab(url):
    return ["google-chrome", url]


class Run:
    """처리기 `main` 을 가짜 바로가기와 가짜 「닿나」로 부른다. `probes` 는 실제로 잰 차례다."""

    def __init__(self, monkeypatch, tmp_path):
        self.h, self.mp, self.apps, self.probes, self.ran = _load(), monkeypatch, str(tmp_path / "apps"), [], []
        find = self.h.find_app
        monkeypatch.setattr(self.h, "find_app", lambda origin, other=None: find(origin, self.apps, other))
        monkeypatch.setattr(self.h.os, "execvp", lambda f, argv: self.ran.append(argv))

    def install(self, direct=True, domain=True):
        shutil.rmtree(self.apps, ignore_errors=True)
        if direct:
            _shortcut(self.apps, DIRECT_ID, ORIGIN, "Default")
        if domain:
            _shortcut(self.apps, DOMAIN_ID, DOMAIN, "Profile 1")

    def net(self, domain, direct, relay=None, lan="", lan_ok=False):
        """`relay` 는 콘솔의 한 비트 답(이슈 #20162) — None 은 답 없음(옛 콘솔·안 닿음). 함께 도는 묻기라 차례를 안 가지므로
        `probes` 가 아니라 `asked` 에 센다. `lan` 은 콘솔이 함께 주는 사내 화면 뿌리이고 `lan_ok` 는 그 주소가 닿나다
        (이슈 #20219 판 3) — 사내 재기는 도메인 다음 차례라 `probes` 에 `"lan"` 으로 센다."""
        def probe(name, up):
            return lambda _base: self.probes.append(name) or up
        self.asked = []
        self.mp.setattr(self.h, "domain_up", probe("domain", domain))
        self.mp.setattr(self.h, "direct_up", probe("direct", direct))
        self.mp.setattr(self.h, "lan_up", probe("lan", lan_ok))
        self.mp.setattr(self.h, "relay_reply",
                        lambda base: self.asked.append(base) or (None if relay is None else {"up": relay, "lan": lan}))

    def __call__(self, url, *args):
        self.ran.clear()
        self.probes.clear()
        self.h.main(["console-app-open", "--origin", ORIGIN, *(args or ("--domain", DOMAIN)), url])
        assert len(self.ran) == 1
        return self.ran[0]


@pytest.fixture
def run(monkeypatch, tmp_path):
    r = Run(monkeypatch, tmp_path)
    r.install()
    return r


UP, FALLBACK, BOTH_DOWN = (True, True), (False, True), (False, False)
TAIL = "/issues/7?tab=log&q=a%20b#c-3"


# ── 계획의 표 ─────────────────────────────────────────────

@pytest.mark.parametrize("net, with_app, without_app", [
    (UP, _domain(DOMAIN + TAIL), _direct(ORIGIN + TAIL)),
    (FALLBACK, _direct(ORIGIN + TAIL), _direct(ORIGIN + TAIL)),
    (BOTH_DOWN, _domain(DOMAIN + TAIL), _direct(ORIGIN + TAIL)),
])
def test_direct_screen_link(run, net, with_app, without_app):
    """경로와 질의와 조각이 그대로 가고, 옛 http 링크도 같다. 도메인 앱이 없으면 갈 곳이 하나라 재지 않는다."""
    run.net(*net)
    assert run(ORIGIN + TAIL) == with_app
    assert run.probes == (["domain"] if net[0] else ["domain", "direct"])
    assert run(LEGACY + TAIL) == with_app
    run.install(domain=False)
    assert run(ORIGIN + TAIL) == without_app and run.probes == []


@pytest.mark.parametrize("net", [UP, FALLBACK, BOTH_DOWN])
@pytest.mark.parametrize("path", ["/o/i20149-addr", "/o/remote-view/edge/go", "/o/x?line=3", "/show/k3y/", "/show/k3y/a/b.html#x",
                                  "/show/"])
def test_editor_and_preview_links_stay_direct(run, net, path):
    run.net(*net)
    assert run(ORIGIN + path) == _direct(ORIGIN + path) and run.probes == []


@pytest.mark.parametrize("path", ["/o", "/o/", "/o?q=x", "/o/?q=x", "/show", "/show?q=x", "/offsite/192.0.2.1:9/", "/ops", "/showcase/"])
def test_pickers_and_neighbour_names_are_screens(run, path):
    """이름 없는 `/o`·`/o/` 는 고르는 화면이고 `/show` 는 목록 화면이다(`console.py` 의 두 라우트)."""
    run.net(*UP)
    assert run(ORIGIN + path) == _domain(DOMAIN + path)


@pytest.mark.parametrize("net, with_app, without_app", [
    (UP, _domain(DOMAIN + TAIL), _tab(DOMAIN + TAIL)),
    (FALLBACK, _direct(ORIGIN + TAIL), _direct(ORIGIN + TAIL)),
    (BOTH_DOWN, _domain(DOMAIN + TAIL), _tab(DOMAIN + TAIL)),
])
def test_my_domain_link(run, net, with_app, without_app):
    run.net(*net)
    assert run(DOMAIN + TAIL) == with_app
    run.install(domain=False)
    assert run(DOMAIN + TAIL) == without_app
    assert run.probes == (["domain"] if net[0] else ["domain", "direct"])


@pytest.mark.parametrize("net", [UP, FALLBACK, BOTH_DOWN])
@pytest.mark.parametrize("url", [
    TEAM + "/c/bob/issues", TEAM + "/c/alice2/issues", TEAM + "/c/alice-x", TEAM + "/", TEAM + "/projects", TEAM + "/c/", TEAM + "/c/alic/",
    "https://team.example/c/alice/", "https://team.example.evil/watchdog/c/alice/", "https://x@team.example/watchdog/c/alice/",
    "https://team.example/WATCHDOG/c/alice/", DOMAIN + "/../bob/", DOMAIN + "/%2E%2e/bob/", DOMAIN + "@evil/", "https://example.com/?u=" + DOMAIN + "/",
    ORIGIN + "1/x", "https://192.0.2.8:8098/", "https://example.com/x#" + ORIGIN + "/",
])
def test_other_links_are_untouched_and_not_probed(run, net, url):
    run.net(*net)
    assert run(url) == _tab(url) and run.probes == []


def test_other_links_match_the_handler_without_a_domain(run):
    """남의 주소와 http 는 `--domain` 이 있든 없든 argv 가 같다 — http 탭은 지금처럼 직접 앱의 프로필이다."""
    run.net(*UP)
    for url in ("http://example.com/x", "https://example.com/x", "mailto:a@b.c", "", TEAM + "/c/bob/", "http://team.example/watchdog/c/bob/",
                ORIGIN + "/o/x", LEGACY + "/show/k/"):
        with_domain = run(url)
        run.ran.clear()
        run.h.main(["console-app-open", "--origin", ORIGIN, url])
        assert run.ran == [with_domain], url
        assert run.probes == []
    assert run("http://example.com/x") == ["google-chrome", "--profile-directory=Default", "http://example.com/x"]


def test_without_domain_the_domain_app_is_ignored(run):
    """`--domain` 을 안 건 머신은 도메인 앱이 깔려 있어도 전과 같다 — 재지도 않는다."""
    run.net(*UP)
    for url, want in ((ORIGIN + TAIL, _direct(ORIGIN + TAIL)), (DOMAIN + TAIL, _tab(DOMAIN + TAIL)), (ORIGIN, _direct(ORIGIN))):
        run.ran.clear()
        assert run.h.main(["console-app-open", "--origin", ORIGIN + "/", url]) is None
        assert run.ran == [want] and run.probes == []


# ── 주소의 경계 ───────────────────────────────────────────

def test_roots_get_the_trailing_slash_of_the_app_scope(run):
    """앱의 범위는 `…/c/alice/` 다 — 끝 `/` 없는 주소로 앱을 띄우면 범위 밖이다."""
    run.net(*UP)
    for url, tail in ((ORIGIN, "/"), (ORIGIN + "/", "/"), (LEGACY, "/"), (DOMAIN, "/"), (DOMAIN + "?x=1", "/?x=1"), (DOMAIN + "#a", "/#a")):
        assert run(url) == _domain(DOMAIN + tail), url


def test_domain_is_compared_without_case_and_scheme(run):
    """팀 서버는 아이디의 대문자를 소문자로 308 한다. 설정에 대문자로 적힌 주소도 같은 주소다."""
    run.net(*UP)
    for url in ("https://Team.Example/watchdog/c/Alice/A", "http://team.example/watchdog/c/alice/A", "HTTPS://TEAM.EXAMPLE/watchdog/c/ALICE/A"):
        assert run(url) == _domain(DOMAIN + "/A"), url
    for arg in (DOMAIN + "/", "https://Team.example/watchdog/c/Alice"):
        assert run(ORIGIN + "/A", "--domain", arg) == _domain(DOMAIN + "/A"), arg


def test_dot_segments_do_not_leave_the_address(run):
    """`.`·`..` 마디는 Chrome 이 접는다 — 도메인 아래로 옮기면 남의 주소가 될 수 있어 옮기지 않는다. 질의 안의 것은 글자다."""
    run.net(*UP)
    for path in ("/../bob/", "/a/%2e%2E/b", "/a/..", "/a\\..\\b"):
        assert run(ORIGIN + path) == _direct(ORIGIN + path), path
    assert run(ORIGIN + "/code?p=a/../b") == _domain(DOMAIN + "/code?p=a/../b")
    assert run(ORIGIN + "/a..b/.x/") == _domain(DOMAIN + "/a..b/.x/")


def test_share_ticket_is_dropped_when_falling_back_to_direct(run):
    """공유 열쇠 마디는 팀 서버가 떼는 것이라 직접 주소에 실으면 404 다."""
    run.net(*FALLBACK)
    assert run(DOMAIN + TICKET + "/show/k3y/a.html?x=1") == _direct(ORIGIN + "/show/k3y/a.html?x=1")
    assert run(DOMAIN + TICKET) == _direct(ORIGIN + "/")
    assert run(DOMAIN + "/~note/x") == _direct(ORIGIN + "/~note/x")
    run.net(*UP)
    assert run(DOMAIN + TICKET + "/show/k3y/") == _domain(DOMAIN + TICKET + "/show/k3y/")


def test_each_app_is_found_by_its_own_address(tmp_path):
    find, apps = _load().find_app, str(tmp_path)
    origin, domain = "https://h.example", "https://h.example/watchdog/c/alice"
    _shortcut(apps, DOMAIN_ID, domain, "Profile 1")
    assert find(domain, apps) == (DOMAIN_ID, "Profile 1")
    assert find(origin, apps, domain) == (None, None)            # 같은 호스트라 직접 주소가 도메인 주소의 앞부분이다
    _shortcut(apps, "c" * 32, origin, "Default")
    assert find(origin, apps, domain) == ("c" * 32, "Default")
    assert find(domain, apps) == (DOMAIN_ID, "Profile 1")
    assert find(domain + "2", apps) == (None, None)


def test_fallback_without_the_direct_app_opens_a_tab(run):
    run.install(direct=False)
    run.net(*FALLBACK)
    assert run(ORIGIN + "/a") == _tab(ORIGIN + "/a") == run(DOMAIN + "/a")


# ── 무엇이 틀려도 링크는 열린다 ───────────────────────────

@pytest.mark.parametrize("name", ["find_app", "domain_up", "direct_up", "domain_path", "screen_path", "route", "canon_domain"])
def test_any_failure_opens_the_original_address(run, name):
    """고친 주소가 아니라 받은 글자 그대로다 — 그래서 고쳐지는 옛 http 주소로 잰다."""
    run.net(*BOTH_DOWN)

    def boom(*_a, **_k):
        raise KeyError(name)
    run.mp.setattr(run.h, name, boom)
    assert run(LEGACY + "/issues/7") == _tab(LEGACY + "/issues/7")


def test_a_malformed_domain_is_ignored(run, capsys):
    """틀린 값 하나로 관제소 링크가 앱을 잃지 않는다 — `--domain` 이 없는 것과 같다."""
    run.net(*UP)
    for bad in ("", "x", "http://team.example/c/alice", TEAM, TEAM + "/c/", DOMAIN + "?x", DOMAIN + " y"):
        assert run(ORIGIN + "/a", "--domain", bad) == _direct(ORIGIN + "/a"), bad
        assert run.probes == [] and "도메인 주소의 꼴이 아니라" in capsys.readouterr().err


def test_closed_stderr_does_not_stop_the_link(run):
    run.net(*FALLBACK)
    run.mp.setattr(run.h.sys, "stderr", None)
    assert run(ORIGIN + "/a") == _direct(ORIGIN + "/a")


def test_reasons_are_one_line_each(run, capsys):
    def err(url):
        run(url)
        return capsys.readouterr().err.splitlines()
    run.net(*UP)
    assert err(ORIGIN + "/a") == []
    run.net(*FALLBACK)
    assert err(ORIGIN + "/a") == [f"console-app-open: {DOMAIN} 이 0.5초 안에 안 닿아 직접 주소로 연다"]
    run.net(*BOTH_DOWN)
    assert err(ORIGIN + "/a") == [f"console-app-open: {DOMAIN} 도 {ORIGIN} 도 0.5초 안에 안 닿아 도메인으로 연다"]
    run.install(domain=False)
    assert err(ORIGIN + "/a") == [f"console-app-open: {DOMAIN} 앱 바로가기가 없어 직접 주소로 연다"]


# ── 콘솔의 한 비트(이슈 #20162) — 도메인으로 열기가 꺼졌거나 중계가 끊긴 콘솔 ──

@pytest.mark.parametrize("domain_net", [UP, FALLBACK, BOTH_DOWN])
def test_console_not_linked_opens_direct(run, domain_net):
    """콘솔이 「아니다」라고 답하면 팀 서버가 닿든 말든 직접 앱이다 — 도메인 앱은 「연결 없음」 글 한 장이다. 콘솔이 답했으니
    이미 닿은 것이라 포트를 다시 재지 않는다. 내 도메인 링크도 직접 주소로 바꿔 열고 공유 열쇠 마디는 뗀다."""
    run.net(*domain_net, relay=False)
    assert run(ORIGIN + TAIL) == _direct(ORIGIN + TAIL) and run.probes == ["domain"] and run.asked == [ORIGIN]
    assert run(DOMAIN + TICKET + TAIL) == _direct(ORIGIN + TAIL)
    assert run(LEGACY + TAIL) == _direct(ORIGIN + TAIL)
    run.install(domain=False)
    assert run(DOMAIN + TAIL) == _direct(ORIGIN + TAIL)


def test_console_linked_keeps_the_domain(run):
    """콘솔이 「이어졌다」고 답하면 지금처럼 도메인이 닿을 때 도메인 앱이다. 도메인이 이 기기에서 안 닿으면 콘솔에는 닿은
    것이라 포트를 재지 않고 직접 앱이다."""
    run.net(True, False, relay=True)
    assert run(ORIGIN + TAIL) == _domain(DOMAIN + TAIL)
    run.net(False, False, relay=True)
    assert run(ORIGIN + TAIL) == _direct(ORIGIN + TAIL) and run.probes == ["domain"]


@pytest.mark.parametrize("net, want", [(UP, _domain(DOMAIN + TAIL)), (FALLBACK, _direct(ORIGIN + TAIL)),
                                       (BOTH_DOWN, _domain(DOMAIN + TAIL))])
def test_no_answer_from_the_console_is_the_old_judgement(run, net, want):
    """답 없음(안 닿음·이 경로가 없는 옛 콘솔)은 묻기 전 판정 그대로다 — 배포 전 콘솔과 사내 망 밖의 기기."""
    run.net(*net, relay=None)
    assert run(ORIGIN + TAIL) == want and run.asked == [ORIGIN]


@pytest.mark.parametrize("url", ["https://example.com/x", ORIGIN + "/o/x", ORIGIN + "/show/k/", TEAM + "/c/bob/"])
def test_links_that_are_not_judged_do_not_ask_the_console(run, url):
    run.net(*UP, relay=False)
    run(url)
    assert run.asked == []
    run.install(domain=False)
    run(ORIGIN + "/issues")
    assert run.asked == []          # 도메인 앱이 없으면 갈 곳이 하나다


def test_console_reason_is_one_line(run, capsys):
    run.net(*UP, relay=False)
    run(ORIGIN + "/a")
    assert capsys.readouterr().err.splitlines() == [
        f"console-app-open: {ORIGIN} 이 「도메인으로 열기」가 꺼졌거나 중계가 끊겼다고 답해 직접 주소로 연다"]


def test_the_two_questions_run_together(run, monkeypatch):
    """팀 서버 재기와 콘솔 묻기가 함께 돈다 — 둘이 각각 상한 가까이 걸려도 합이 상한 하나 남짓이다."""
    h = run.h
    monkeypatch.setattr(h, "domain_up", lambda _d: time.sleep(0.45) or False)
    monkeypatch.setattr(h, "relay_reply", lambda _o: time.sleep(0.45) or {"up": False, "lan": ""})
    got, sec = _took(lambda: run(ORIGIN + "/a"))
    assert got == _direct(ORIGIN + "/a") and sec < 0.85, sec


def test_a_reachable_domain_waits_only_briefly_for_the_console(run, monkeypatch):
    """도메인이 닿는데 콘솔은 안 닿는 곳(사내 망 밖) — 콘솔 답을 상한까지 기다리지 않고 도메인 앱이다. 콘솔이 곧 답하면 그 답을 쓴다."""
    h = run.h
    monkeypatch.setattr(h, "domain_up", lambda _d: True)
    monkeypatch.setattr(h, "relay_reply", lambda _o: time.sleep(0.45) or {"up": False, "lan": ""})
    got, sec = _took(lambda: run(ORIGIN + "/a"))
    assert got == _domain(DOMAIN + "/a") and sec < 0.35, sec
    monkeypatch.setattr(h, "relay_reply", lambda _o: time.sleep(0.02) or {"up": False, "lan": ""})
    assert run(ORIGIN + "/a") == _direct(ORIGIN + "/a")


# ── 사내 주소(이슈 #20219 판 3) — 도메인이 안 닿으면 팀 서버의 사내 주소 탭, 그것도 안 되면 직접 ──

LAN = "https://192.0.2.7/watchdog/c/" + DOMAIN.rsplit("/c/", 1)[1]


def _lan_tab(url, profile="Profile 1"):
    """사내 주소는 앱 범위(도메인 출처) 밖이라 탭이다 — 도메인 앱의 프로필로 열어 선택창을 안 거친다."""
    return ["google-chrome", f"--profile-directory={profile}", url]


def test_domain_up_never_asks_lan(run):
    run.net(True, True, relay=True, lan=LAN, lan_ok=True)
    assert run(ORIGIN + TAIL) == _domain(DOMAIN + TAIL) and run.probes == ["domain"]
    assert run(DOMAIN + TAIL) == _domain(DOMAIN + TAIL) and "lan" not in run.probes


def test_domain_down_lan_up_opens_lan_tab(run):
    """경로와 질의와 조각이 그대로 사내 주소 아래로 간다. 도메인 앱이 없으면 프로필 없는 탭이다."""
    run.net(False, True, relay=True, lan=LAN, lan_ok=True)
    assert run(ORIGIN + TAIL) == _lan_tab(LAN + TAIL) and run.probes == ["domain", "lan"]
    assert run(DOMAIN + TAIL) == _lan_tab(LAN + TAIL)
    assert run(LEGACY + TAIL) == _lan_tab(LAN + TAIL)
    run.install(domain=False)
    assert run(DOMAIN + TAIL) == _tab(LAN + TAIL)
    assert run(ORIGIN + TAIL) == _direct(ORIGIN + TAIL) and run.probes == []     # 갈 곳이 하나다 — 재지 않는다


def test_domain_and_lan_down_opens_direct(run):
    run.net(False, True, relay=True, lan=LAN, lan_ok=False)
    assert run(ORIGIN + TAIL) == _direct(ORIGIN + TAIL) and run.probes == ["domain", "lan"]
    assert run(DOMAIN + TICKET + TAIL) == _direct(ORIGIN + TAIL)


@pytest.mark.parametrize("domain_net", [FALLBACK, BOTH_DOWN])
def test_no_lan_in_reply_behaves_as_before(run, domain_net):
    run.net(*domain_net, relay=True, lan="", lan_ok=True)
    assert run(ORIGIN + TAIL) == _direct(ORIGIN + TAIL) and run.probes == ["domain"]
    run.net(*domain_net, relay=None, lan=LAN, lan_ok=True)        # 답 없는 콘솔 — 사내 주소도 모른다
    assert run(ORIGIN + TAIL) == (_direct(ORIGIN + TAIL) if domain_net[1] else _domain(DOMAIN + TAIL))
    assert "lan" not in run.probes


@pytest.mark.parametrize("domain_net", [UP, FALLBACK, BOTH_DOWN])
def test_relay_false_skips_lan(run, domain_net):
    run.net(*domain_net, relay=False, lan=LAN, lan_ok=True)
    assert run(ORIGIN + TAIL) == _direct(ORIGIN + TAIL) and run.probes == ["domain"]


@pytest.mark.parametrize("lan", ["https://192.0.2.7/watchdog/c/mallory", "https://192.0.2.7/watchdog/c/alice2",
                                 "https://192.0.2.7/watchdog/c/ali"])
def test_lan_of_another_owner_is_not_used(run, lan):
    """콘솔 답의 사내 주소가 남의 화면이면 쓰지 않고 지금처럼 고른다 — 재지도 않는다."""
    run.net(False, True, relay=True, lan=lan, lan_ok=True)
    assert run(ORIGIN + TAIL) == _direct(ORIGIN + TAIL) and run.probes == ["domain"]


def test_lan_owner_is_compared_without_case(run):
    lan = "https://192.0.2.7/watchdog/c/ALICE"
    run.net(False, True, relay=True, lan=lan, lan_ok=True)
    assert run(ORIGIN + TAIL) == _lan_tab(lan + TAIL)


def test_lan_reason_is_one_line(run, capsys):
    run.net(False, True, relay=True, lan=LAN, lan_ok=True)
    run(ORIGIN + "/a")
    assert capsys.readouterr().err.splitlines() == [f"console-app-open: {DOMAIN} 이 안 닿아 사내 주소 탭으로 연다"]


def test_route_puts_the_profile_only_on_console_tabs(run):
    """사내 주소 탭(그 주소 범위 안, 앱 id 없음)에는 프로필을 박는다. 관제소가 아닌 https 는 #732 그대로 프로필이 없다."""
    h = run.h
    assert h.route(LAN + "/a", LAN, None, "Profile 1") == _lan_tab(LAN + "/a")
    assert h.route(LAN, LAN, None, "Profile 1") == _lan_tab(LAN)
    assert h.route("https://example.com/x", LAN, None, "Profile 1") == _tab("https://example.com/x")
    assert h.route(LAN + "2/a", LAN, None, "Profile 1") == _tab(LAN + "2/a")
    assert h.route(LAN + "/a", LAN, None, None) == _tab(LAN + "/a")


def test_usage(run, capsys):
    h = run.h
    for argv in ([], ["--origin", ORIGIN], ["--domain", DOMAIN, "u"], ["--origin", ORIGIN, "--domain", "u"],
                 ["--origin", ORIGIN, "--domian", DOMAIN, "u"], ["--domain", DOMAIN, "--origin", ORIGIN, "u"]):
        assert h.main(["console-app-open", *argv]) == 2, argv
        assert "사용법" in capsys.readouterr().err
    assert run.ran == []


# ── 닿나 재기 — 진짜 서버 ─────────────────────────────────

HEALTH = json.dumps({"ok": True, "server": server_app.SERVER_NAME, "seq": None}).encode()


class Team:
    """TLS 로 답하는 가짜 팀 서버. `mode` 는 요청마다 본다."""

    def __init__(self, pki, mode="ok"):
        self.mode, self.paths, self.stop, self.relay = mode, [], threading.Event(), None
        me = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_a):
                pass

            def do_GET(self):
                me.paths.append(self.path)
                if self.path == "/relay/up" and me.relay is not None:     # 콘솔 노릇(이슈 #20162) — 값 그대로 JSON 으로
                    body = me.relay if isinstance(me.relay, bytes) else json.dumps({"up": me.relay}).encode()
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if me.mode == "hang":
                    me.stop.wait(30)
                    return
                code, body = {"502": (502, HEALTH), "other": (200, b'{"ok": true}'), "html": (200, b"<html>login</html>"),
                              "list": (200, b"[1]"), "204": (204, b"")}.get(me.mode, (200, HEALTH))
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                if me.mode == "drip":
                    for i in range(len(body)):
                        if me.stop.wait(0.2):
                            return
                        self.wfile.write(body[i:i + 1])
                        self.wfile.flush()
                    return
                self.wfile.write(body)

        class S(http.server.ThreadingHTTPServer):
            def handle_error(self, *_a):      # 시한이 지나 끊은 연결은 흔한 일이다
                pass
        self.srv = S(("127.0.0.1", 0), H)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(pki["cert"], pki["key"])
        self.srv.socket = ctx.wrap_socket(self.srv.socket, server_side=True)
        self.port = self.srv.server_address[1]
        self.domain = f"https://localhost:{self.port}/watchdog/c/alice"
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def close(self):
        self.stop.set()
        self.srv.shutdown()
        self.srv.server_close()


@pytest.fixture
def team(tls_pki, monkeypatch):
    monkeypatch.setenv("SSL_CERT_FILE", tls_pki["ca"])
    for k in ("http_proxy", "https_proxy", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(urllib.request, "_opener", None)      # 앞 시험이 만든 것은 그때의 인증서 목록을 쥐고 있다
    t = Team(tls_pki)
    yield t
    t.close()


def test_health_must_be_the_team_server(team, monkeypatch):
    """시한은 넉넉히 둔다 — 여기서 재는 것은 답을 가르는 눈이지 빠르기가 아니다."""
    h = _load()
    monkeypatch.setattr(h, "PROBE_SEC", 20)
    assert h.SERVER_NAME == server_app.SERVER_NAME
    assert h.domain_up(team.domain) is True
    assert team.paths == ["/watchdog/api/v1/health"]
    assert h.domain_up(f"https://localhost:{team.port}/c/x/c/alice") is True        # 마지막 `/c/` 앞까지가 팀 서버다
    assert team.paths[-1] == "/c/x/api/v1/health"
    for team.mode in ("502", "other", "html", "list", "204"):
        assert h.domain_up(team.domain) is False, team.mode


def test_untrusted_certificate_is_not_reachable(team, monkeypatch):
    h = _load()
    monkeypatch.setattr(h, "PROBE_SEC", 20)
    monkeypatch.setenv("SSL_CERT_FILE", os.devnull)           # 이 서버의 CA 를 모르는 머신
    assert h.domain_up(team.domain) is False


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _took(fn):
    t = time.monotonic()
    got = fn()
    return got, time.monotonic() - t


def test_half_a_second_is_the_whole_budget(team, monkeypatch):
    """받기만 하고 답이 없는 서버(TLS 앞뒤 둘 다), 0.2초마다 한 글자씩 흘리는 서버(끝까지 11초 남짓 — 동작마다 거는 소켓 시한에는
    안 걸린다), 풀리지 않는 이름. 위쪽 한계는 부하가 큰 날을 보아 넉넉히 둔다."""
    h = _load()
    assert h.PROBE_SEC == 0.5
    for team.mode in ("hang", "drip"):
        got, sec = _took(lambda: h.domain_up(team.domain))
        assert got is False and 0.4 < sec < 3, (team.mode, sec)
    with socket.socket() as mute:
        mute.bind(("127.0.0.1", 0))
        mute.listen(5)
        got, sec = _took(lambda: h.domain_up(f"https://localhost:{mute.getsockname()[1]}/c/alice"))
        assert got is False and 0.4 < sec < 3, sec
    slow = threading.Event()
    monkeypatch.setattr(socket, "getaddrinfo", lambda *_a, **_k: slow.wait(20) and [])
    try:
        for fn in (lambda: h.domain_up("https://slow.example/c/alice"), lambda: h.direct_up("https://slow.example:8097")):
            got, sec = _took(fn)
            assert got is False and 0.4 < sec < 3, sec
    finally:
        slow.set()


@pytest.mark.parametrize("answer, want", [
    (True, {"up": True, "lan": ""}), (False, {"up": False, "lan": ""}), (b'{"up": "yes"}', None), (b"<html>login</html>", None),
    (b"[1]", None), (None, None),
    (b'{"up": true, "rung": "lan", "lan": "https://192.0.2.7/watchdog/c/alice/"}', {"up": True, "lan": "https://192.0.2.7/watchdog/c/alice"}),
    (b'{"up": true, "rung": "domain", "lan": ""}', {"up": True, "lan": ""}),
    (b'{"up": false, "rung": "direct", "lan": 5}', {"up": False, "lan": ""}),
])
def test_relay_reply_reads_up_and_lan(team, answer, want, monkeypatch):
    """콘솔의 답은 `up` 이 참·거짓일 때만 믿는다. 꼴이 틀리거나 그 경로가 없으면(가짜 서버는 health 를 낸다 — `up` 없는 JSON) 답
    없음이다. 인증서는 확인하지 않고 프록시도 타지 않는다 — 콘솔 인증서의 뿌리를 이 기기가 믿는다는 보장이 없다."""
    h = _load()
    monkeypatch.setattr(h, "PROBE_SEC", 20)
    monkeypatch.delenv("SSL_CERT_FILE")
    for k in ("no_proxy", "NO_PROXY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("https_proxy", f"http://127.0.0.1:{_free_port()}")
    team.relay = answer
    assert h.relay_reply(f"https://127.0.0.1:{team.port}") == want
    assert team.paths[-1] == "/relay/up"


def test_old_console_reply_shape_still_reads_up(team, monkeypatch):
    """`rung`·`lan` 이 없는 옛 콘솔의 답 — `up` 은 그대로 읽고 사내 주소는 모른다."""
    h = _load()
    monkeypatch.setattr(h, "PROBE_SEC", 20)
    monkeypatch.delenv("SSL_CERT_FILE")
    team.relay = b'{"up": true}'
    assert h.relay_reply(f"https://127.0.0.1:{team.port}") == {"up": True, "lan": ""}


@pytest.mark.parametrize("lan", ["javascript:x", "http://192.0.2.7/w/c/a", "https://192.0.2.7/w/c/a?x=1", "https://192.0.2.7/w",
                                 "https://u@192.0.2.7/w/c/a", "https://192.0.2.7/w/c/a/../b", "",
                                 "https://evil.example/watchdog/c/alice", "https://8.8.8.8/watchdog/c/alice",
                                 "https://8.8.8.8:8443/watchdog/c/alice", "https://team.internal/watchdog/c/alice",
                                 "https://127.1/watchdog/c/alice"])
def test_lan_from_console_must_match_domain_owner(team, monkeypatch, lan):
    """`relay_reply` 는 사내 주소의 꼴(도메인 주소와 같은 꼴)만 본다 — 꼴 밖이면 빈 글이다. 주인 아이디 대조는 `domain_route` 몫이라
    남의 아이디는 여기서 그대로 지나고(`test_lan_of_another_owner_is_not_used` 가 막는다), 처리기 전체로는 쓰이지 않는다."""
    h = _load()
    monkeypatch.setattr(h, "PROBE_SEC", 20)
    monkeypatch.delenv("SSL_CERT_FILE")
    origin = f"https://127.0.0.1:{team.port}"
    team.relay = json.dumps({"up": True, "rung": "lan", "lan": lan}).encode()
    assert h.relay_reply(origin) == {"up": True, "lan": ""}
    team.relay = json.dumps({"up": True, "rung": "lan", "lan": "https://192.0.2.7/watchdog/c/mallory"}).encode()
    assert h.relay_reply(origin) == {"up": True, "lan": "https://192.0.2.7/watchdog/c/mallory"}


@pytest.mark.parametrize("lan", ["https://192.0.2.7/watchdog/c/alice", "https://198.51.100.9:8443/w/c/alice",
                                 "https://127.0.0.1/c/alice"])
def test_lan_host_must_be_a_private_ip(team, monkeypatch, lan):
    """사내 주소는 같은 팀 서버를 회사 망 IP 로 여는 주소다 — 호스트가 사설 IP 글자일 때만 받는다. 공인 CA 는 사설 IP 에
    인증서를 내주지 않아, 직접 주소 길에서 바꿔치기한 호스트는 Chrome 이 믿는 인증서를 못 낸다(이름·공인 IP 는 낼 수 있다)."""
    import ipaddress
    from urllib.parse import urlsplit
    assert ipaddress.ip_address(urlsplit(lan).hostname).is_private     # 시험 IP 대역도 파이썬은 사설로 본다
    h = _load()
    monkeypatch.setattr(h, "PROBE_SEC", 20)
    monkeypatch.delenv("SSL_CERT_FILE")
    team.relay = json.dumps({"up": True, "rung": "lan", "lan": lan + "/"}).encode()
    assert h.relay_reply(f"https://127.0.0.1:{team.port}") == {"up": True, "lan": lan}


def test_relay_reply_is_bounded_and_none_when_unreachable(team, monkeypatch):
    h = _load()
    assert h.relay_reply(f"https://127.0.0.1:{_free_port()}") is None
    monkeypatch.setattr(h, "PROBE_SEC", 20)
    team.mode, team.relay = "502", None        # 그 경로가 없는 콘솔의 오류 답(HTTPError 길)
    assert h.relay_reply(f"https://127.0.0.1:{team.port}") is None
    monkeypatch.setattr(h, "PROBE_SEC", 0.5)
    team.mode = "hang"
    got, sec = _took(lambda: h.relay_reply(f"https://127.0.0.1:{team.port}"))
    assert got is None and 0.4 < sec < 3, sec


def test_lan_up_checks_server_name_without_cert(team, monkeypatch):
    """사내 주소의 팀 서버 — 잣대는 `domain_up` 과 같고(health 200, 관제소 팀 서버의 이름) 인증서는 확인하지 않는다. 사내 CA 는
    Chrome 저장소에만 들어가 이 기기 파이썬이 믿는다는 보장이 없다. 프록시도 안 탄다."""
    h = _load()
    monkeypatch.setattr(h, "PROBE_SEC", 20)
    monkeypatch.delenv("SSL_CERT_FILE")
    for k in ("no_proxy", "NO_PROXY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("https_proxy", f"http://127.0.0.1:{_free_port()}")
    lan = f"https://127.0.0.1:{team.port}/watchdog/c/alice"
    assert h.lan_up(lan) is True and team.paths == ["/watchdog/api/v1/health"]
    for team.mode in ("502", "other", "html", "list", "204"):
        assert h.lan_up(lan) is False, team.mode
    assert h.lan_up(f"https://127.0.0.1:{_free_port()}/c/a") is False
    monkeypatch.setattr(h, "PROBE_SEC", 0.5)
    for team.mode in ("hang", "drip"):
        got, sec = _took(lambda: h.lan_up(lan))
        assert got is False and 0.4 < sec < 3, (team.mode, sec)


def test_direct_is_judged_by_the_port(monkeypatch):
    h = _load()
    monkeypatch.setattr(h, "PROBE_SEC", 20)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen(5)
        assert h.direct_up(f"https://127.0.0.1:{s.getsockname()[1]}") is True
    assert h.direct_up(f"https://127.0.0.1:{_free_port()}") is False
    seen = []
    monkeypatch.setattr(socket, "create_connection", lambda addr, timeout: seen.append(addr) or socket.socket())
    assert h.direct_up("https://h") and h.direct_up("http://h") and h.direct_up("https://[fd00::1]:8097")
    assert seen == [("h", 443), ("h", 80), ("fd00::1", 8097)]


# ── 파일째 — 가짜 홈과 가짜 Chrome ────────────────────────

def _stub(path, body):
    with open(path, "w", encoding="utf-8") as f:
        f.write(body)
    os.chmod(path, 0o755)


def _argv_chrome(d):
    _stub(os.path.join(d, "google-chrome"), f"#!{sys.executable}\nimport json, sys\nprint(json.dumps(['google-chrome'] + sys.argv[1:]))\n")


def _open(home, bin_dir, argv, **env):
    r = subprocess.run(argv, capture_output=True, text=True, timeout=60,
                       env=dict(os.environ, HOME=str(home), PATH=f"{bin_dir}:{os.environ['PATH']}", **env))
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout), r.stderr


def test_script_end_to_end(team, tmp_path):
    """파일 그대로(답을 기다리는 뒤쪽 둘만 시한을 늘린다). 팀 서버가 502 면 직접 앱, 직접도 안 닿으면 도메인 앱, 안 걸리는 링크는 그대로다."""
    home, stubs = tmp_path / "home", tmp_path / "stubs"
    stubs.mkdir()
    _argv_chrome(str(stubs))
    with socket.socket() as direct:
        direct.bind(("127.0.0.1", 0))
        direct.listen(5)
        origin = f"https://127.0.0.1:{direct.getsockname()[1]}"
        apps = str(home / ".local/share/applications")
        _shortcut(apps, DIRECT_ID, origin, "Default")
        _shortcut(apps, DOMAIN_ID, team.domain, "Profile 1")
        cmd = [HANDLER, "--origin", origin, "--domain", team.domain]
        for team.mode in ("502", "hang"):
            argv, err = _open(home, stubs, cmd + [origin + "/a?b#c"])
            assert argv == _direct(origin + "/a?b#c") and "직접 주소로 연다" in err
        n = len(team.paths)
        assert _open(home, stubs, cmd + ["https://example.com/x"]) == (_tab("https://example.com/x"), "")
        assert _open(home, stubs, cmd + [origin + "/o/x"]) == (_direct(origin + "/o/x"), "")
        assert len(team.paths) == n
    argv, err = _open(home, stubs, cmd + [origin + "/a"])
    assert argv == _domain(team.domain + "/a") and "도메인으로 연다" in err
    # 답이 와야 갈리는 쪽은 부하로 시한(닿나 0.5초, 콘솔 답 0.15초)을 넘길 수 있어 시한만 늘려 같은 파일을 부른다(이슈 #20696)
    patient = [sys.executable, "-B", "-c",
               "import importlib.machinery as m, importlib.util as u, sys\n"
               "l = m.SourceFileLoader('h', sys.argv[1]); h = u.module_from_spec(u.spec_from_loader('h', l)); l.exec_module(h)\n"
               "h.PROBE_SEC = h.SECOND_GRACE = 20; h.main(sys.argv[1:])\n"]
    team.mode = "ok"
    assert _open(home, stubs, [*patient, *cmd, origin + "/a"]) == (_domain(team.domain + "/a"), "")
    # 같은 가짜 서버가 콘솔 노릇을 한다 — 팀 서버가 닿아도 콘솔이 「아니다」라고 답하면 직접 앱이다(이슈 #20162)
    team.relay = False
    console = f"https://127.0.0.1:{team.port}"
    _shortcut(apps, DIRECT_ID, console, "Default")
    argv, err = _open(home, stubs, [*patient, HANDLER, "--origin", console, "--domain", team.domain, console + "/issues/1"])
    assert argv == _direct(console + "/issues/1") and "중계가 끊겼다고 답해 직접 주소로 연다" in err


def test_network_modules_are_loaded_only_for_console_links():
    """이 머신의 모든 웹 링크가 지나는 파일이다 — 네트워크 모듈은 잴 때만 싣는다."""
    code = ("import importlib.machinery as m, importlib.util as u, sys\n"
            "l = m.SourceFileLoader('h', sys.argv[1]); h = u.module_from_spec(u.spec_from_loader('h', l)); l.exec_module(h)\n"
            "h.os.execvp = lambda *a: None\n"
            "h.main(sys.argv[1:])\n"
            "print([n for n in ('socket', 'ssl', 'urllib.request', 'urllib.parse', 'json') if n in sys.modules])\n")
    for url in ("https://example.com/x", "http://example.com/", TEAM + "/c/bob/", ORIGIN + "/o/x"):
        r = subprocess.run([sys.executable, "-S", "-B", "-c", code, HANDLER, "--origin", ORIGIN, "--domain", DOMAIN, url],
                           capture_output=True, text=True, timeout=60, env=dict(os.environ, HOME="/nonexistent"))
        assert r.stdout.strip() == "[]", (url, r.stdout, r.stderr)


# ── 설정에서 읽기 ─────────────────────────────────────────

def test_domain_base_follows_the_setting(monkeypatch):
    """알림의 링크와 같은 잣대다 — 「도메인으로 열기」가 켜져 있고 주소가 설 때만."""
    team = [TEAM]
    monkeypatch.setattr(teamapi, "url", lambda: team[0])
    conn = tracker.connect()
    try:
        def base(**kv):
            for k, v in kv.items():
                tracker.setting_set(conn, "relay." + k, v)
            return notify.domain_base()
        assert notify.domain_base() == ""
        assert base(enabled="1", owner_login="Alice") == DOMAIN
        assert base(enabled="0") == ""
        assert base(enabled="1") == DOMAIN
        assert base(enabled="1", owner_login="") == ""
        team[0] = ""
        assert base(owner_login="Alice") == ""
    finally:
        conn.close()


# ── 설치기 — 가짜 홈에서 끝까지 ───────────────────────────

SUDO = """#!/usr/bin/env bash
# 정책 자리를 가짜 자리로 돌리고 부른 것을 적는다. 정책 파일 밖의 것을 시키면 실패한다.
echo "$*" >> "$SANDBOX/sudo.log"
args=()
for a in "$@"; do args+=("${a/#\\/etc\\/opt\\/chrome/$SANDBOX/etc-chrome}"); done
case "$1" in
    cat) [ -f "${args[-1]}" ] || exit 0 ;;
    mkdir|install|rm) ;;
    *) exit 99 ;;
esac
case "${args[-1]}" in "$SANDBOX"/etc-chrome/*) exec "${args[@]}" ;; *) exit 98 ;; esac
"""
XDG_MIME = """#!/usr/bin/env bash
f="$SANDBOX/mime-${@: -1}"; f="${f//x-scheme-handler\\//}"
case "$1" in
    query) cat "$f" 2>/dev/null || echo firefox.desktop ;;
    default) echo "$2" > "$f" ;;
esac
"""


class Box:
    """설치기를 돌릴 가짜 머신 — 홈, 가짜 명령, 이 머신 것이 아닌 설정 DB 와 site.toml."""

    def __init__(self, d, root=ROOT):
        self.d, self.root, self.home, self.stubs = d, root, d / "home", d / "stubs"
        self.home.mkdir()
        self.stubs.mkdir()
        for name, body in (("sudo", SUDO), ("xdg-mime", XDG_MIME), ("update-desktop-database", "#!/bin/sh\n")):
            _stub(str(self.stubs / name), body)
        _argv_chrome(str(self.stubs))
        self.desktop = self.home / ".local/share/applications/console-app-open.desktop"
        self.bin = self.home / ".local/bin/console-app-open"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("WATCHDOG_")}
        self.env.update(HOME=str(self.home), SANDBOX=str(d), PATH=f"{self.stubs}:{os.environ['PATH']}",
                        PYTHONDONTWRITEBYTECODE="1", WATCHDOG_SITE=str(d / "site.toml"), WATCHDOG_TRACKER_DB=str(d / "tracker.db"))

    def settings(self, team=TEAM, **kv):
        (self.d / "site.toml").write_text(f'[console]\nurl = "{ORIGIN}"\n[team]\nurl = "{team}"\n', encoding="utf-8")
        conn = tracker.connect(str(self.d / "tracker.db"))
        try:
            for k, v in kv.items():
                tracker.setting_set(conn, "relay." + k, v)
        finally:
            conn.close()

    def __call__(self, *args, answer="y\ny\n", **env):
        """`y` 가 둘인 것은 진짜 정책 파일이 있는 머신에서 「덮어쓸까」를 한 번 더 묻기 때문이다."""
        return subprocess.run(["bash", os.path.join(self.root, "bin", "install-console-app"), *args], input=answer,
                              capture_output=True, text=True, timeout=120, cwd=str(self.d), env=dict(self.env, **env))

    def exec_line(self):
        return [x for x in self.desktop.read_text(encoding="utf-8").splitlines() if x.startswith("Exec=")]

    def untouched(self):
        return not (self.d / "sudo.log").exists() and not self.desktop.exists() and not self.bin.exists()


@pytest.fixture
def box(tmp_path):
    return Box(tmp_path)


ON = {"enabled": "1", "owner_login": "Alice"}


def test_install_reads_the_domain_from_this_consoles_settings(box):
    box.settings(**ON)
    before = sorted(os.listdir(box.home))
    r = box()
    assert r.returncode == 0, r.stderr
    assert box.exec_line() == [f"Exec={box.bin} --origin {ORIGIN} --domain {DOMAIN} %u"]
    asked = r.stdout[:r.stdout.index("계속할까?")]
    assert ORIGIN in asked and f"도메인 앱으로 연다:\n  {DOMAIN}\n" in asked
    assert f"Chrome 에서 {DOMAIN}/ 을 열어 로그인하고" in r.stdout and "다시 돌린다" in r.stdout and "사외" not in r.stdout
    # 정책은 직접 주소만 깐다
    policy = json.loads((box.d / "etc-chrome/policies/managed/console-app.json").read_text(encoding="utf-8"))
    assert [a["url"] for a in policy["WebAppInstallForceList"]] == [ORIGIN + "/"]
    # 설정은 읽기만 한다 — 홈에 생긴 것은 설치본뿐이다
    assert sorted(set(os.listdir(box.home)) - set(before)) == [".local"]
    assert (box.d / "mime-http").read_text() == (box.d / "mime-https").read_text() == "console-app-open.desktop\n"
    # 깔린 그대로 부른다(도메인 앱이 아직 없으니 직접 앱)
    _shortcut(str(box.desktop.parent), DIRECT_ID, ORIGIN, "Default")
    cmd = box.exec_line()[0][len("Exec="):].split()
    assert _open(box.home, box.stubs, cmd[:-1] + [ORIGIN + "/issues"])[0] == _direct(ORIGIN + "/issues")


@pytest.mark.parametrize("over", [{"enabled": "0"}, {"owner_login": ""}, {"team": ""}])
def test_install_without_the_setting_is_the_direct_app(box, over):
    box.settings(**{**ON, **over})
    r = box()
    assert r.returncode == 0, r.stderr
    assert box.exec_line() == [f"Exec={box.bin} --origin {ORIGIN} %u"]
    assert "직접 앱으로 연다." in r.stdout[:r.stdout.index("계속할까?")] and "도메인 앱을 깐다" not in r.stdout


def test_domain_args_override_the_setting(box):
    box.settings(**ON)
    assert box("--no-domain").returncode == 0
    assert box.exec_line() == [f"Exec={box.bin} --origin {ORIGIN} %u"]
    r = box()                                                    # 직접 앱에서 도메인 앱으로 바뀌는 재설치도 묻기 전에 말한다
    assert "지금은 직접 앱으로 열고 있다 — 이번에 바뀐다" in r.stdout[:r.stdout.index("계속할까?")]
    assert box.exec_line() == [f"Exec={box.bin} --origin {ORIGIN} --domain {DOMAIN} %u"]
    assert f"지금은 {DOMAIN} 앱으로 열고 있다" in box("--no-domain").stdout   # 거꾸로 도메인에서 직접으로도 말한다
    r = box("--domain", "https://other.example/c/bob/")
    assert r.returncode == 0 and box.exec_line() == [f"Exec={box.bin} --origin {ORIGIN} --domain https://other.example/c/bob %u"]
    r = box()                                                    # 걸려 있던 것이 바뀌면 묻기 전에 말한다
    assert "지금은 https://other.example/c/bob 앱으로 열고 있다" in r.stdout[:r.stdout.index("계속할까?")]
    assert "지금은" not in box().stdout
    r = box("--remove")
    assert r.returncode == 0 and not box.desktop.exists() and not box.bin.exists()
    assert (box.d / "mime-http").read_text() == (box.d / "mime-https").read_text() == "firefox.desktop\n"


def test_saying_no_changes_nothing(box):
    box.settings(**ON)
    r = box(answer="n\n")
    assert r.returncode == 0 and "그만둔다" in r.stdout and box.untouched()


@pytest.mark.parametrize("args", [("--remve",), ("--domain",), ("--domain=" + DOMAIN,), (DOMAIN,), ("",), ("--no-domain", "--remove"),
                                  ("--remove", "--no-domain"), ("--domain", DOMAIN, "--remove"), ("--no-domain", "--domain", DOMAIN)])
def test_unknown_args_go_to_usage(box, args):
    box.settings(**ON)
    r = box(*args)
    assert r.returncode == 2 and "사용법" in r.stderr and box.untouched()


BAD = ["", "/", "--no-domain", "http://team.example/c/alice", "https:///c/alice", "team.example/c/alice", TEAM, TEAM + "/c", TEAM + "/c/",
       DOMAIN + "//", DOMAIN + "/issues", DOMAIN + "?x=1", DOMAIN + "#x", DOMAIN + " --x", DOMAIN + "\n", DOMAIN + "\nExec=x", DOMAIN + "%u",
       DOMAIN + '"', DOMAIN + "'", DOMAIN + "\\", "https://u@team.example/c/alice", "https://team.example/a b/c/alice",
       "https://team.example/$(id)/c/alice", "https://team.example/~x/c/alice", "https://team.example/../c/alice", TEAM + "/c/앨리스",
       TEAM + "/c/-a", TEAM + "/c/" + "a" * 40]


@pytest.mark.parametrize("bad", BAD)
def test_malformed_domain_is_refused_before_anything(box, bad):
    """이 값은 .desktop 의 Exec 줄에 들어간다."""
    box.settings(**ON)
    r = box("--domain", bad)
    assert r.returncode == 1 and "도메인 주소의 꼴이 아니다" in r.stderr and r.stdout == "" and box.untouched()


def test_handler_and_installer_agree_on_the_shape():
    """설치기가 받은 주소를 처리기가 버리면 조용히 직접 앱으로만 열린다."""
    h = _load()
    good = [DOMAIN, "https://h/c/a", "https://h:8443/a/b-c/d_e.f/c/Al-1", "https://192.0.2.1/watchdog/c/" + "a" * 39]
    assert all(h.canon_domain(g) for g in good)
    src = open(INSTALLER, encoding="utf-8").read()
    fn = src[src.index("DOMAIN_RE='"):src.index("\n}\n", src.index("domain_ok() {")) + 3]
    for url in good:
        assert subprocess.run(["bash", "-c", fn + 'domain_ok "$1"', "x", url]).returncode == 0, url


def test_a_bad_domain_in_the_settings_is_said_and_dropped(box):
    box.settings(**ON, team="http://127.0.0.1:9")
    r = box()
    assert r.returncode == 0 and "안 쓴다: http://127.0.0.1:9/c/alice" in r.stderr
    assert box.exec_line() == [f"Exec={box.bin} --origin {ORIGIN} %u"]


@pytest.fixture
def laptop(tmp_path):
    """`docs/install-app.md` 「노트북에서 깔기」의 뼈대 — 콘솔 없는 머신에 세 파일만 복사했다."""
    root = tmp_path / "copied"
    (root / "bin").mkdir(parents=True)
    shutil.copy(os.path.join(ROOT, "config.py"), root / "config.py")
    for p in (HANDLER, INSTALLER):
        shutil.copy(p, root / "bin")
    return Box(tmp_path, root=str(root))


def test_three_file_copy_installs_with_and_without_domain(laptop):
    r = laptop(WATCHDOG_OPS=ORIGIN)
    assert r.returncode == 0, r.stderr
    assert r.stderr == "" and laptop.exec_line() == [f"Exec={laptop.bin} --origin {ORIGIN} %u"]
    r = laptop("--domain", DOMAIN + "/", WATCHDOG_OPS=ORIGIN + "/")
    assert r.returncode == 0 and r.stderr == ""
    assert laptop.exec_line() == [f"Exec={laptop.bin} --origin {ORIGIN} --domain {DOMAIN} %u"]
    assert open(laptop.bin, encoding="utf-8").read() == open(HANDLER, encoding="utf-8").read()


def test_three_file_copy_without_an_address_says_what_to_give(laptop):
    """config 는 옆에 `sitecfg.py` 가 있어야 실린다 — 세 파일만으로는 주소를 못 읽는다."""
    r = laptop("--domain", DOMAIN)
    assert r.returncode == 1 and "WATCHDOG_OPS=https://" in r.stderr and laptop.untouched()
